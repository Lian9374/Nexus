"""Durable SQLite WAL Persistence for Automations, Grants, Triggers, Jobs, Leases, and Reports."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import (
    ACTIVE_JOB_STATUSES,
    AutomationAuthMode,
    AutomationBudgetPolicy,
    AutomationDefinition,
    AutomationGrant,
    AutomationJob,
    AutomationJobStatus,
    AutomationResult,
    AutomationStatus,
    MisfirePolicy,
    NotificationRecord,
    OverlapPolicy,
    TriggerConfig,
    TriggerOccurrence,
    TriggerType,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


class AutomationStore:
    """Thread/process-safe SQLite WAL store supporting atomic job claims, leases, and fencing."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=10.0, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA temp_store=MEMORY")
        self.db.execute("PRAGMA cache_size=-16000")
        self.db.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _init_schema(self) -> None:
        with self.transaction():
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS automations (
                    automation_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    content_digest TEXT NOT NULL,
                    definition_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_grants (
                    grant_id TEXT PRIMARY KEY,
                    automation_id TEXT NOT NULL,
                    definition_digest TEXT NOT NULL,
                    granted_by TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    allowed_agent TEXT NOT NULL,
                    auth_mode TEXT NOT NULL,
                    allowed_ops_json TEXT NOT NULL,
                    amount_limit_minor INTEGER NOT NULL,
                    cumulative_limit_minor INTEGER NOT NULL,
                    valid_from TEXT NOT NULL,
                    expires_at TEXT,
                    revoked_at TEXT,
                    status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trigger_occurrences (
                    occurrence_id TEXT PRIMARY KEY,
                    automation_id TEXT NOT NULL,
                    automation_version TEXT NOT NULL,
                    trigger_type TEXT NOT NULL,
                    trigger_source_id TEXT NOT NULL,
                    scheduled_at TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    deduplication_key TEXT NOT NULL UNIQUE,
                    input_json TEXT NOT NULL,
                    correlation_id TEXT NOT NULL,
                    causation_id TEXT NOT NULL,
                    trigger_depth INTEGER NOT NULL,
                    status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS event_inbox (
                    consumer_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    PRIMARY KEY (consumer_id, event_id)
                );
                CREATE TABLE IF NOT EXISTS automation_jobs (
                    job_id TEXT PRIMARY KEY,
                    automation_id TEXT NOT NULL,
                    automation_version TEXT NOT NULL,
                    trigger_occurrence_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    actor_reference TEXT NOT NULL,
                    agent_reference TEXT NOT NULL,
                    case_reference TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    priority INTEGER NOT NULL,
                    attempt_count INTEGER NOT NULL,
                    max_attempts INTEGER NOT NULL,
                    next_execution_at TEXT NOT NULL,
                    deadline TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    ownership_epoch INTEGER NOT NULL,
                    lease_until TEXT NOT NULL,
                    root_run_id TEXT NOT NULL,
                    result_reference TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_due ON automation_jobs(status, next_execution_at);
                CREATE TABLE IF NOT EXISTS automation_reports (
                    job_id TEXT PRIMARY KEY,
                    automation_id TEXT NOT NULL,
                    report_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS automation_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    notification_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    automation_id TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS stop_switches (
                    scope_key TEXT PRIMARY KEY,
                    stopped INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    updated_by TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS daily_budget_usage (
                    usage_key TEXT PRIMARY KEY,
                    jobs_count INTEGER NOT NULL,
                    tokens_used INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS condition_cooldowns (
                    condition_key TEXT PRIMARY KEY,
                    last_triggered_at TEXT NOT NULL
                );
                """
            )

    # --- Automations ---

    def save_automation(self, defn: AutomationDefinition) -> None:
        now = _iso(_utc_now())
        payload = {
            "automation_id": defn.automation_id,
            "name": defn.name,
            "version": defn.version,
            "description": defn.description,
            "owner": defn.owner,
            "tenant_id": defn.tenant_id,
            "agent_reference": defn.agent_reference,
            "trigger": {
                "trigger_type": defn.trigger.trigger_type.value,
                "cron": defn.trigger.cron,
                "interval_seconds": defn.trigger.interval_seconds,
                "run_at_utc": defn.trigger.run_at_utc,
                "timezone": defn.trigger.timezone,
                "event_type": defn.trigger.event_type,
                "event_source": defn.trigger.event_source,
                "condition_type": defn.trigger.condition_type,
                "condition_threshold": defn.trigger.condition_threshold,
                "check_interval_seconds": defn.trigger.check_interval_seconds,
                "cooldown_seconds": defn.trigger.cooldown_seconds,
            },
            "objective": defn.objective,
            "input_references": defn.input_references,
            "skills": list(defn.skills),
            "allowed_tools": list(defn.allowed_tools),
            "auth_mode": defn.auth_mode.value,
            "overlap_policy": defn.overlap_policy.value,
            "misfire_policy": defn.misfire_policy.value,
            "timeout_seconds": defn.timeout_seconds,
            "max_attempts": defn.max_attempts,
            "budget": {
                "max_cases": defn.budget.max_cases,
                "max_model_calls": defn.budget.max_model_calls,
                "max_tool_calls": defn.budget.max_tool_calls,
                "max_total_tokens": defn.budget.max_total_tokens,
                "daily_max_jobs": defn.budget.daily_max_jobs,
                "daily_max_tokens": defn.budget.daily_max_tokens,
            },
            "status": defn.status.value,
            "content_digest": defn.content_digest,
        }
        with self.transaction():
            self.db.execute(
                """INSERT INTO automations (
                    automation_id, tenant_id, owner, version, status, content_digest,
                    definition_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(automation_id) DO UPDATE SET
                    version=excluded.version,
                    status=excluded.status,
                    content_digest=excluded.content_digest,
                    definition_json=excluded.definition_json,
                    updated_at=excluded.updated_at""",
                (
                    defn.automation_id,
                    defn.tenant_id,
                    defn.owner,
                    defn.version,
                    defn.status.value,
                    defn.content_digest,
                    json.dumps(payload),
                    now,
                    now,
                ),
            )

    @staticmethod
    def _row_to_automation(row: sqlite3.Row) -> AutomationDefinition:
        d = json.loads(row["definition_json"])
        t = d["trigger"]
        b = d["budget"]
        return AutomationDefinition(
            automation_id=d["automation_id"],
            name=d["name"],
            version=d["version"],
            description=d["description"],
            owner=d["owner"],
            tenant_id=d["tenant_id"],
            agent_reference=d["agent_reference"],
            trigger=TriggerConfig(
                trigger_type=TriggerType(t["trigger_type"]),
                cron=t.get("cron", ""),
                interval_seconds=int(t.get("interval_seconds", 0)),
                run_at_utc=t.get("run_at_utc", ""),
                timezone=t.get("timezone", "UTC"),
                event_type=t.get("event_type", ""),
                event_source=t.get("event_source", "commerce-outbox"),
                condition_type=t.get("condition_type", ""),
                condition_threshold=int(t.get("condition_threshold", 0)),
                check_interval_seconds=int(t.get("check_interval_seconds", 300)),
                cooldown_seconds=int(t.get("cooldown_seconds", 600)),
            ),
            objective=d["objective"],
            input_references=d.get("input_references", {}),
            skills=tuple(d.get("skills", [])),
            allowed_tools=tuple(d.get("allowed_tools", [])),
            auth_mode=AutomationAuthMode(d["auth_mode"]),
            overlap_policy=OverlapPolicy(d["overlap_policy"]),
            misfire_policy=MisfirePolicy(d["misfire_policy"]),
            timeout_seconds=float(d.get("timeout_seconds", 120.0)),
            max_attempts=int(d.get("max_attempts", 2)),
            budget=AutomationBudgetPolicy(
                max_cases=int(b.get("max_cases", 20)),
                max_model_calls=int(b.get("max_model_calls", 16)),
                max_tool_calls=int(b.get("max_tool_calls", 40)),
                max_total_tokens=int(b.get("max_total_tokens", 40_000)),
                daily_max_jobs=int(b.get("daily_max_jobs", 50)),
                daily_max_tokens=int(b.get("daily_max_tokens", 200_000)),
            ),
            status=AutomationStatus(d["status"]),
            content_digest=d.get("content_digest", ""),
        )

    def get_automation(self, automation_id: str) -> AutomationDefinition | None:
        row = self.db.execute(
            "SELECT * FROM automations WHERE automation_id=?", (automation_id,)
        ).fetchone()
        return self._row_to_automation(row) if row is not None else None

    def list_automations(self, *, tenant_id: str | None = None) -> list[AutomationDefinition]:
        if tenant_id:
            rows = self.db.execute(
                "SELECT * FROM automations WHERE tenant_id=? ORDER BY automation_id",
                (tenant_id,),
            ).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM automations ORDER BY automation_id").fetchall()
        return [self._row_to_automation(r) for r in rows]

    # --- Grants ---

    def save_grant(self, grant: AutomationGrant) -> None:
        with self.transaction():
            self.db.execute(
                """INSERT INTO automation_grants (
                    grant_id, automation_id, definition_digest, granted_by, tenant_id,
                    allowed_agent, auth_mode, allowed_ops_json, amount_limit_minor,
                    cumulative_limit_minor, valid_from, expires_at, revoked_at, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(grant_id) DO UPDATE SET
                    revoked_at=excluded.revoked_at,
                    status=excluded.status""",
                (
                    grant.grant_id,
                    grant.automation_id,
                    grant.definition_digest,
                    grant.granted_by,
                    grant.tenant_id,
                    grant.allowed_agent,
                    grant.auth_mode.value,
                    json.dumps(list(grant.allowed_operation_types)),
                    grant.amount_limit_minor,
                    grant.cumulative_amount_limit_minor,
                    _iso(grant.valid_from),
                    _iso(grant.expires_at) if grant.expires_at else None,
                    _iso(grant.revoked_at) if grant.revoked_at else None,
                    grant.status,
                ),
            )

    def get_active_grant(self, automation_id: str) -> AutomationGrant | None:
        row = self.db.execute(
            """SELECT * FROM automation_grants
            WHERE automation_id=? AND status='ACTIVE'
            ORDER BY valid_from DESC LIMIT 1""",
            (automation_id,),
        ).fetchone()
        if row is None:
            return None
        return AutomationGrant(
            grant_id=row["grant_id"],
            automation_id=row["automation_id"],
            definition_digest=row["definition_digest"],
            granted_by=row["granted_by"],
            tenant_id=row["tenant_id"],
            allowed_agent=row["allowed_agent"],
            auth_mode=AutomationAuthMode(row["auth_mode"]),
            allowed_operation_types=tuple(json.loads(row["allowed_ops_json"])),
            amount_limit_minor=int(row["amount_limit_minor"]),
            cumulative_amount_limit_minor=int(row["cumulative_limit_minor"]),
            valid_from=datetime.fromisoformat(row["valid_from"]),
            expires_at=datetime.fromisoformat(row["expires_at"]) if row["expires_at"] else None,
            revoked_at=datetime.fromisoformat(row["revoked_at"]) if row["revoked_at"] else None,
            status=row["status"],
        )

    def revoke_grant(self, grant_id: str) -> bool:
        now = _iso(_utc_now())
        with self.transaction():
            cur = self.db.execute(
                "UPDATE automation_grants SET status='REVOKED', revoked_at=? WHERE grant_id=?",
                (now, grant_id),
            )
            return cur.rowcount > 0

    # --- Stop Switches ---

    def set_stop_switch(self, scope_key: str, *, stopped: bool, reason: str, updated_by: str) -> None:
        now = _iso(_utc_now())
        with self.transaction():
            self.db.execute(
                """INSERT INTO stop_switches (scope_key, stopped, reason, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(scope_key) DO UPDATE SET
                    stopped=excluded.stopped, reason=excluded.reason,
                    updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
                (scope_key, 1 if stopped else 0, reason, updated_by, now),
            )

    def is_stopped(self, *, tenant_id: str, automation_id: str) -> bool:
        rows = self.db.execute(
            "SELECT scope_key, stopped FROM stop_switches WHERE scope_key IN ('global', ?, ?)",
            (f"tenant:{tenant_id}", f"automation:{automation_id}"),
        ).fetchall()
        return any(int(r["stopped"]) == 1 for r in rows)

    # --- Trigger Occurrences & Jobs (Atomic Deduplication & Overlap Control) ---

    def record_occurrence_and_enqueue(
        self,
        occ: TriggerOccurrence,
        defn: AutomationDefinition,
        *,
        case_reference: str = "",
        priority: int = 100,
    ) -> tuple[bool, AutomationJob | None]:
        """Atomically persist TriggerOccurrence + AutomationJob with dedupe & overlap policy."""
        now_dt = _utc_now()
        now = _iso(now_dt)
        deadline = _iso(now_dt + timedelta(seconds=defn.timeout_seconds))
        active_vals = tuple(s.value for s in ACTIVE_JOB_STATUSES)
        placeholders = ",".join("?" for _ in active_vals)

        with self.transaction():
            # 1. Deduplication check via UNIQUE deduplication_key
            existing = self.db.execute(
                "SELECT occurrence_id FROM trigger_occurrences WHERE deduplication_key=?",
                (occ.deduplication_key,),
            ).fetchone()
            if existing is not None:
                return False, None

            # 2. Overlap Policy check (database-atomic!)
            active_rows = self.db.execute(
                f"SELECT job_id, status FROM automation_jobs WHERE automation_id=? AND status IN ({placeholders})",
                (defn.automation_id, *active_vals),
            ).fetchall()
            if active_rows:
                if defn.overlap_policy is OverlapPolicy.SKIP:
                    self.db.execute(
                        """INSERT INTO trigger_occurrences (
                            occurrence_id, automation_id, automation_version, trigger_type,
                            trigger_source_id, scheduled_at, observed_at, deduplication_key,
                            input_json, correlation_id, causation_id, trigger_depth, status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SKIPPED_OVERLAP')""",
                        (
                            occ.occurrence_id, occ.automation_id, occ.automation_version,
                            occ.trigger_type.value, occ.trigger_source_id, occ.scheduled_at,
                            occ.observed_at, occ.deduplication_key, json.dumps(occ.input_reference),
                            occ.correlation_id, occ.causation_id, occ.trigger_depth,
                        ),
                    )
                    return True, None
                if defn.overlap_policy is OverlapPolicy.QUEUE_ONE:
                    queued_count = sum(1 for r in active_rows if r["status"] == AutomationJobStatus.PENDING.value)
                    if queued_count >= 1:
                        return False, None
                elif defn.overlap_policy is OverlapPolicy.CANCEL_PREVIOUS:
                    for r in active_rows:
                        self.db.execute(
                            "UPDATE automation_jobs SET status=?, updated_at=? WHERE job_id=?",
                            (AutomationJobStatus.CANCELLED.value, now, r["job_id"]),
                        )

            self.db.execute(
                """INSERT INTO trigger_occurrences (
                    occurrence_id, automation_id, automation_version, trigger_type,
                    trigger_source_id, scheduled_at, observed_at, deduplication_key,
                    input_json, correlation_id, causation_id, trigger_depth, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ENQUEUED')""",
                (
                    occ.occurrence_id, occ.automation_id, occ.automation_version,
                    occ.trigger_type.value, occ.trigger_source_id, occ.scheduled_at,
                    occ.observed_at, occ.deduplication_key, json.dumps(occ.input_reference),
                    occ.correlation_id, occ.causation_id, occ.trigger_depth,
                ),
            )
            job_id = "job-" + uuid4().hex[:12]
            merged_input = {**defn.input_references, **occ.input_reference}
            self.db.execute(
                """INSERT INTO automation_jobs (
                    job_id, automation_id, automation_version, trigger_occurrence_id,
                    tenant_id, actor_reference, agent_reference, case_reference,
                    input_json, status, priority, attempt_count, max_attempts,
                    next_execution_at, deadline, owner_id, ownership_epoch, lease_until,
                    root_run_id, result_reference, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, '', 0, '', '', '', ?, ?)""",
                (
                    job_id, defn.automation_id, defn.version, occ.occurrence_id,
                    defn.tenant_id, defn.owner, defn.agent_reference, case_reference,
                    json.dumps(merged_input), AutomationJobStatus.PENDING.value,
                    priority, defn.max_attempts, now, deadline, now, now,
                ),
            )
            self.db.execute(
                "INSERT INTO automation_events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (job_id, "JOB_CREATED", json.dumps({"occurrence_id": occ.occurrence_id}), now),
            )
            row = self.db.execute("SELECT * FROM automation_jobs WHERE job_id=?", (job_id,)).fetchone()
            return True, self._row_to_job(row)

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> AutomationJob:
        return AutomationJob(
            job_id=row["job_id"],
            automation_id=row["automation_id"],
            automation_version=row["automation_version"],
            trigger_occurrence_id=row["trigger_occurrence_id"],
            tenant_id=row["tenant_id"],
            actor_reference=row["actor_reference"],
            agent_reference=row["agent_reference"],
            case_reference=row["case_reference"],
            input_reference=json.loads(row["input_json"]),
            status=AutomationJobStatus(row["status"]),
            priority=int(row["priority"]),
            attempt_count=int(row["attempt_count"]),
            max_attempts=int(row["max_attempts"]),
            next_execution_at=row["next_execution_at"],
            deadline=row["deadline"],
            owner_id=row["owner_id"],
            ownership_epoch=int(row["ownership_epoch"]),
            lease_until=row["lease_until"],
            root_run_id=row["root_run_id"],
            result_reference=row["result_reference"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def claim_next_job(self, owner_id: str, *, lease_seconds: float = 60.0) -> AutomationJob | None:
        """Atomically claim one due PENDING/WAITING_RETRY job or recover an expired lease."""
        now_dt = _utc_now()
        now = _iso(now_dt)
        lease_until = _iso(now_dt + timedelta(seconds=lease_seconds))
        with self.transaction():
            row = self.db.execute(
                """SELECT * FROM automation_jobs
                WHERE (status IN ('PENDING', 'WAITING_RETRY') AND next_execution_at <= ?)
                   OR (status IN ('CLAIMED', 'RUNNING') AND lease_until != '' AND lease_until < ?)
                ORDER BY priority DESC, next_execution_at ASC
                LIMIT 1""",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            new_epoch = int(row["ownership_epoch"]) + 1
            new_attempts = int(row["attempt_count"]) + 1
            cur = self.db.execute(
                """UPDATE automation_jobs
                SET status=?, owner_id=?, ownership_epoch=?, lease_until=?,
                    attempt_count=?, updated_at=?
                WHERE job_id=? AND ownership_epoch=?""",
                (
                    AutomationJobStatus.CLAIMED.value,
                    owner_id,
                    new_epoch,
                    lease_until,
                    new_attempts,
                    now,
                    row["job_id"],
                    int(row["ownership_epoch"]),
                ),
            )
            if cur.rowcount == 0:
                return None
            self.db.execute(
                "INSERT INTO automation_events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (row["job_id"], "JOB_CLAIMED", json.dumps({"owner_id": owner_id, "epoch": new_epoch}), now),
            )
            updated = self.db.execute(
                "SELECT * FROM automation_jobs WHERE job_id=?", (row["job_id"],)
            ).fetchone()
            return self._row_to_job(updated)

    def fenced_update_job(
        self,
        job_id: str,
        *,
        owner_id: str,
        expected_epoch: int,
        new_status: AutomationJobStatus,
        root_run_id: str | None = None,
        result_reference: str | None = None,
        event_payload: dict[str, Any] | None = None,
    ) -> bool:
        """Update job state ONLY if owner_id & ownership_epoch still match (Fencing Token!)."""
        now = _iso(_utc_now())
        with self.transaction():
            cur = self.db.execute(
                """UPDATE automation_jobs
                SET status=?,
                    root_run_id=COALESCE(?, root_run_id),
                    result_reference=COALESCE(?, result_reference),
                    updated_at=?
                WHERE job_id=? AND owner_id=? AND ownership_epoch=?""",
                (new_status.value, root_run_id, result_reference, now, job_id, owner_id, expected_epoch),
            )
            if cur.rowcount == 0:
                return False
            self.db.execute(
                "INSERT INTO automation_events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (job_id, f"JOB_{new_status.value}", json.dumps(event_payload or {}), now),
            )
            return True

    def expire_lease_for_test(self, job_id: str) -> None:
        past = _iso(_utc_now() - timedelta(seconds=60))
        with self.transaction():
            self.db.execute(
                "UPDATE automation_jobs SET lease_until=? WHERE job_id=?", (past, job_id)
            )

    def cancel_job(self, job_id: str) -> bool:
        now = _iso(_utc_now())
        with self.transaction():
            cur = self.db.execute(
                """UPDATE automation_jobs
                SET status=?, ownership_epoch=ownership_epoch+1, updated_at=?
                WHERE job_id=? AND status NOT IN ('COMPLETED', 'CANCELLED')""",
                (AutomationJobStatus.CANCELLED.value, now, job_id),
            )
            if cur.rowcount > 0:
                self.db.execute(
                    "INSERT INTO automation_events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                    (job_id, "JOB_CANCELLED", "{}", now),
                )
            return cur.rowcount > 0

    def get_job(self, job_id: str) -> AutomationJob | None:
        row = self.db.execute("SELECT * FROM automation_jobs WHERE job_id=?", (job_id,)).fetchone()
        return self._row_to_job(row) if row is not None else None

    def list_jobs(
        self, *, tenant_id: str | None = None, automation_id: str | None = None, limit: int = 50
    ) -> list[AutomationJob]:
        clauses: list[str] = []
        params: list[Any] = []
        if tenant_id:
            clauses.append("tenant_id=?")
            params.append(tenant_id)
        if automation_id:
            clauses.append("automation_id=?")
            params.append(automation_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self.db.execute(
            f"SELECT * FROM automation_jobs {where} ORDER BY created_at DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def job_events(self, job_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT seq, job_id, event_type, payload_json, created_at FROM automation_events WHERE job_id=? ORDER BY seq ASC",
            (job_id,),
        ).fetchall()
        return [
            {
                "seq": int(r["seq"]),
                "job_id": r["job_id"],
                "event_type": r["event_type"],
                "payload": json.loads(r["payload_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # --- Reports, Notifications, Inbox, Daily Budget, Cooldowns ---

    def save_report(self, report: AutomationResult) -> None:
        with self.transaction():
            self.db.execute(
                """INSERT INTO automation_reports (job_id, automation_id, report_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET report_json=excluded.report_json""",
                (report.job_id, report.automation_id, json.dumps(report.to_dict()), report.completed_at),
            )

    def get_report(self, job_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT report_json FROM automation_reports WHERE job_id=?", (job_id,)
        ).fetchone()
        return json.loads(row["report_json"]) if row is not None else None

    def save_notification(self, note: NotificationRecord) -> None:
        with self.transaction():
            self.db.execute(
                """INSERT INTO notifications (
                    notification_id, tenant_id, actor_id, automation_id, job_id,
                    level, title, body, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    note.notification_id, note.tenant_id, note.actor_id, note.automation_id,
                    note.job_id, note.level, note.title, note.body, note.created_at,
                ),
            )

    def list_notifications(self, *, tenant_id: str, actor_id: str | None = None) -> list[dict[str, Any]]:
        if actor_id:
            rows = self.db.execute(
                "SELECT * FROM notifications WHERE tenant_id=? AND actor_id=? ORDER BY created_at DESC LIMIT 50",
                (tenant_id, actor_id),
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT * FROM notifications WHERE tenant_id=? ORDER BY created_at DESC LIMIT 50",
                (tenant_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_inbox_event(self, consumer_id: str, event_id: str) -> bool:
        """Returns True if event is newly recorded, False if duplicate delivery."""
        now = _iso(_utc_now())
        with self.transaction():
            try:
                self.db.execute(
                    "INSERT INTO event_inbox (consumer_id, event_id, received_at) VALUES (?, ?, ?)",
                    (consumer_id, event_id, now),
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def consume_daily_budget(
        self, automation_id: str, *, day_utc: str, tokens: int, max_jobs: int, max_tokens: int
    ) -> bool:
        key = f"{automation_id}:{day_utc}"
        with self.transaction():
            row = self.db.execute(
                "SELECT jobs_count, tokens_used FROM daily_budget_usage WHERE usage_key=?",
                (key,),
            ).fetchone()
            cur_jobs = int(row["jobs_count"]) if row else 0
            cur_toks = int(row["tokens_used"]) if row else 0
            if cur_jobs + 1 > max_jobs or cur_toks + tokens > max_tokens:
                return False
            self.db.execute(
                """INSERT INTO daily_budget_usage (usage_key, jobs_count, tokens_used)
                VALUES (?, ?, ?)
                ON CONFLICT(usage_key) DO UPDATE SET
                    jobs_count=excluded.jobs_count, tokens_used=excluded.tokens_used""",
                (key, cur_jobs + 1, cur_toks + tokens),
            )
            return True

    def check_and_touch_cooldown(self, condition_key: str, *, cooldown_seconds: int, now: datetime) -> bool:
        """Returns True if cooldown elapsed (and updates timestamp), False if still cooling down."""
        with self.transaction():
            row = self.db.execute(
                "SELECT last_triggered_at FROM condition_cooldowns WHERE condition_key=?",
                (condition_key,),
            ).fetchone()
            if row is not None:
                last = datetime.fromisoformat(row["last_triggered_at"])
                if (now - last).total_seconds() < cooldown_seconds:
                    return False
            self.db.execute(
                """INSERT INTO condition_cooldowns (condition_key, last_triggered_at)
                VALUES (?, ?)
                ON CONFLICT(condition_key) DO UPDATE SET last_triggered_at=excluded.last_triggered_at""",
                (condition_key, _iso(now)),
            )
            return True
