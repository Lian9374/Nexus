"""Automation Registry, Authorization Validator, Scheduler, and Fenced Agent Worker."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from nexus.agents import AgentRegistry
from nexus.core.budget import BudgetLimit
from nexus.core.messages import TextBlock
from nexus.core.tools import EffectClass
from nexus.core.wire import RunContext
from nexus.delegation import SubagentRuntimeFactory
from nexus.hooks import HookDispatcher
from nexus.mcp import TransactionAwareMCPBridge
from nexus.model.gateway import ModelGateway
from nexus.runtime.policy import Outcome, RunRequest, TrustedActor
from nexus.skills import SkillLoadError, parse_safe_yaml
from nexus.tools.registry import ToolRegistry

from .models import (
    AutomationAuthMode,
    AutomationBudgetPolicy,
    AutomationDefinition,
    AutomationGrant,
    AutomationJob,
    AutomationJobStatus,
    AutomationMetrics,
    AutomationResult,
    AutomationStatus,
    MisfirePolicy,
    NotificationRecord,
    OverlapPolicy,
    TriggerConfig,
    TriggerOccurrence,
    TriggerType,
)
from .store import AutomationStore
from .triggers import (
    ConditionTriggerEvaluator,
    EventTriggerEvaluator,
    ScheduleTriggerEvaluator,
)


class AutomationError(ValueError):
    """Raised on invalid automation definitions or lifecycle transitions."""


class AutomationSecurityError(PermissionError):
    """Raised on missing/expired/revoked AutomationGrant or unauthorized operation."""


def compute_definition_digest(defn: AutomationDefinition) -> str:
    payload = {
        "automation_id": defn.automation_id,
        "version": defn.version,
        "agent_reference": defn.agent_reference,
        "trigger": {
            "type": defn.trigger.trigger_type.value,
            "cron": defn.trigger.cron,
            "interval_seconds": defn.trigger.interval_seconds,
            "event_type": defn.trigger.event_type,
            "condition_type": defn.trigger.condition_type,
        },
        "auth_mode": defn.auth_mode.value,
        "allowed_tools": list(defn.allowed_tools),
        "skills": list(defn.skills),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf8")
    ).hexdigest()


class AutomationLoader:
    """Safely loads YAML automation templates (always starting DISABLED by default)."""

    def load_file(
        self, path: Path, *, owner: str = "system-operator", tenant_id: str = "tenant-commerce"
    ) -> AutomationDefinition:
        raw_bytes = path.read_bytes()
        try:
            data = parse_safe_yaml(raw_bytes.decode("utf8"))
        except SkillLoadError as exc:
            raise AutomationError(f"Invalid automation YAML {path}: {exc}") from exc

        aid = str(data.get("id", "")).strip()
        if not aid:
            raise AutomationError(f"Missing automation id in {path}")
        trig_raw = data.get("trigger", {})
        if not isinstance(trig_raw, dict):
            trig_raw = {}
        t_type = TriggerType(str(trig_raw.get("type", "MANUAL")).upper())
        cond_raw = trig_raw.get("condition", {})
        if not isinstance(cond_raw, dict):
            cond_raw = {}

        trigger = TriggerConfig(
            trigger_type=t_type,
            cron=str(trig_raw.get("cron", "")),
            interval_seconds=int(trig_raw.get("interval_seconds", 0)),
            run_at_utc=str(trig_raw.get("run_at_utc", "")),
            timezone=str(trig_raw.get("timezone", "UTC")),
            event_type=str(trig_raw.get("event_type", "")),
            event_source=str(trig_raw.get("event_source", "commerce-outbox")),
            condition_type=str(cond_raw.get("type", trig_raw.get("condition_type", ""))),
            condition_threshold=int(
                cond_raw.get("threshold_seconds", trig_raw.get("condition_threshold", 0))
            ),
            check_interval_seconds=int(trig_raw.get("check_interval_seconds", 300)),
            cooldown_seconds=int(trig_raw.get("cooldown_seconds", 600)),
        )

        task_raw = data.get("task", {})
        if not isinstance(task_raw, dict):
            task_raw = {}
        auth_raw = data.get("authorization", {})
        if not isinstance(auth_raw, dict):
            auth_raw = {}
        exec_raw = data.get("execution", {})
        if not isinstance(exec_raw, dict):
            exec_raw = {}
        budget_raw = data.get("budget", {})
        if not isinstance(budget_raw, dict):
            budget_raw = {}

        defn = AutomationDefinition(
            automation_id=aid,
            name=str(data.get("name", aid)),
            version=str(data.get("version", "1.0.0")),
            description=str(data.get("description", "")),
            owner=str(data.get("owner", owner)),
            tenant_id=str(data.get("tenant_id", tenant_id)),
            agent_reference=str(data.get("agent", "commerce-supervisor")),
            trigger=trigger,
            objective=str(task_raw.get("objective", data.get("description", ""))),
            skills=tuple(str(s) for s in data.get("skills", [])),
            allowed_tools=tuple(str(t) for t in data.get("allowed_tools", [])),
            auth_mode=AutomationAuthMode(str(auth_raw.get("mode", "READ_ONLY")).upper()),
            overlap_policy=OverlapPolicy(str(exec_raw.get("overlap_policy", "SKIP")).upper()),
            misfire_policy=MisfirePolicy(str(exec_raw.get("misfire_policy", "SKIP")).upper()),
            timeout_seconds=float(exec_raw.get("timeout_seconds", 120.0)),
            max_attempts=int(exec_raw.get("max_attempts", 2)),
            budget=AutomationBudgetPolicy(
                max_cases=int(budget_raw.get("max_cases", 20)),
                max_model_calls=int(budget_raw.get("max_model_calls", 16)),
                max_tool_calls=int(budget_raw.get("max_tool_calls", 40)),
                max_total_tokens=int(budget_raw.get("max_total_tokens", 40_000)),
                daily_max_jobs=int(budget_raw.get("daily_max_jobs", 50)),
                daily_max_tokens=int(budget_raw.get("daily_max_tokens", 200_000)),
            ),
            # Security invariant: newly loaded automations ALWAYS start DISABLED until granted & enabled
            status=AutomationStatus.DISABLED,
        )
        return replace(defn, content_digest=compute_definition_digest(defn))


class AutomationRegistry:
    """Manages persistent AutomationDefinitions and AutomationGrants."""

    def __init__(self, store: AutomationStore) -> None:
        self.store = store
        self.loader = AutomationLoader()

    def create(self, defn: AutomationDefinition) -> AutomationDefinition:
        digest = compute_definition_digest(defn)
        stored = replace(defn, status=AutomationStatus.DISABLED, content_digest=digest)
        self.store.save_automation(stored)
        return stored

    def load_directory(
        self, root: Path, *, owner: str = "system-operator", tenant_id: str = "tenant-commerce"
    ) -> list[AutomationDefinition]:
        if not root.is_dir():
            return []
        loaded: list[AutomationDefinition] = []
        for child in sorted(root.glob("*.yaml")):
            defn = self.loader.load_file(child, owner=owner, tenant_id=tenant_id)
            loaded.append(self.create(defn))
        return loaded

    def grant(
        self,
        automation_id: str,
        *,
        granted_by: str,
        auth_mode: AutomationAuthMode | None = None,
        amount_limit_minor: int = 0,
        cumulative_amount_limit_minor: int = 0,
        expires_at: datetime | None = None,
    ) -> AutomationGrant:
        defn = self.store.get_automation(automation_id)
        if defn is None:
            raise KeyError(f"Unknown automation: {automation_id}")
        grant = AutomationGrant(
            grant_id="grant-" + uuid4().hex[:12],
            automation_id=defn.automation_id,
            definition_digest=defn.content_digest,
            granted_by=granted_by,
            tenant_id=defn.tenant_id,
            allowed_agent=defn.agent_reference,
            auth_mode=auth_mode or defn.auth_mode,
            amount_limit_minor=amount_limit_minor,
            cumulative_amount_limit_minor=cumulative_amount_limit_minor,
            expires_at=expires_at,
            status="ACTIVE",
        )
        self.store.save_grant(grant)
        return grant

    def validate_grant(
        self, defn: AutomationDefinition, *, now_utc: datetime | None = None
    ) -> AutomationGrant:
        now = now_utc or datetime.now(UTC)
        grant = self.store.get_active_grant(defn.automation_id)
        if grant is None or grant.status != "ACTIVE" or grant.revoked_at is not None:
            raise AutomationSecurityError(
                f"Automation {defn.automation_id!r} has no active AutomationGrant"
            )
        if grant.definition_digest != defn.content_digest:
            raise AutomationSecurityError(
                f"Automation {defn.automation_id!r} definition changed since grant; re-approval required"
            )
        if grant.expires_at is not None and now >= grant.expires_at:
            raise AutomationSecurityError(
                f"AutomationGrant {grant.grant_id!r} has expired"
            )
        if grant.tenant_id != defn.tenant_id:
            raise AutomationSecurityError("Cross-tenant AutomationGrant rejected")
        return grant

    def enable(self, automation_id: str) -> AutomationDefinition:
        defn = self.store.get_automation(automation_id)
        if defn is None:
            raise KeyError(f"Unknown automation: {automation_id}")
        self.validate_grant(defn)
        updated = replace(defn, status=AutomationStatus.ENABLED)
        self.store.save_automation(updated)
        return updated

    def pause(self, automation_id: str) -> AutomationDefinition:
        defn = self.store.get_automation(automation_id)
        if defn is None:
            raise KeyError(f"Unknown automation: {automation_id}")
        updated = replace(defn, status=AutomationStatus.PAUSED)
        self.store.save_automation(updated)
        return updated

    def disable(self, automation_id: str) -> AutomationDefinition:
        defn = self.store.get_automation(automation_id)
        if defn is None:
            raise KeyError(f"Unknown automation: {automation_id}")
        updated = replace(defn, status=AutomationStatus.DISABLED)
        self.store.save_automation(updated)
        return updated

    def update(self, updated_defn: AutomationDefinition) -> AutomationDefinition:
        """Update definition; digest changes invalidate prior grant if scope/mode changed."""
        new_digest = compute_definition_digest(updated_defn)
        # Keep disabled until re-validated & re-enabled if digest changed
        existing = self.store.get_automation(updated_defn.automation_id)
        next_status = updated_defn.status
        if existing is not None and existing.content_digest != new_digest:
            next_status = AutomationStatus.DISABLED
        stored = replace(updated_defn, content_digest=new_digest, status=next_status)
        self.store.save_automation(stored)
        return stored

    def get(self, automation_id: str) -> AutomationDefinition | None:
        return self.store.get_automation(automation_id)

    def list(self, *, tenant_id: str | None = None) -> list[AutomationDefinition]:
        return self.store.list_automations(tenant_id=tenant_id)


class AutomationScheduler:
    """Evaluates Schedule, Event, Condition, and Manual triggers into durable AutomationJobs."""

    def __init__(self, store: AutomationStore, registry: AutomationRegistry) -> None:
        self.store = store
        self.registry = registry
        self.schedule_eval = ScheduleTriggerEvaluator()
        self.event_eval = EventTriggerEvaluator(store)
        self.condition_eval = ConditionTriggerEvaluator(store)
        self.metrics = AutomationMetrics()

    def poll_schedules(
        self, *, now_utc: datetime | None = None, last_checked_utc: datetime | None = None
    ) -> list[AutomationJob]:
        now = now_utc or datetime.now(UTC)
        created: list[AutomationJob] = []
        for defn in self.registry.list():
            if defn.status is not AutomationStatus.ENABLED:
                continue
            if self.store.is_stopped(tenant_id=defn.tenant_id, automation_id=defn.automation_id):
                continue
            if defn.trigger.trigger_type is not TriggerType.SCHEDULE:
                continue
            self.metrics.triggers_evaluated += 1
            occs = self.schedule_eval.evaluate(
                defn, now_utc=now, last_checked_utc=last_checked_utc
            )
            for occ in occs:
                ok, job = self.store.record_occurrence_and_enqueue(occ, defn)
                if not ok:
                    self.metrics.occurrences_deduplicated += 1
                else:
                    self.metrics.occurrences_created += 1
                    if job is not None:
                        self.metrics.jobs_created += 1
                        created.append(job)
        return created

    def poll_conditions(self, *, now_utc: datetime | None = None) -> list[AutomationJob]:
        now = now_utc or datetime.now(UTC)
        created: list[AutomationJob] = []
        for defn in self.registry.list():
            if defn.status is not AutomationStatus.ENABLED:
                continue
            if self.store.is_stopped(tenant_id=defn.tenant_id, automation_id=defn.automation_id):
                continue
            if defn.trigger.trigger_type is not TriggerType.CONDITION:
                continue
            self.metrics.triggers_evaluated += 1
            occ = self.condition_eval.evaluate(defn, now_utc=now)
            if occ is None:
                continue
            ok, job = self.store.record_occurrence_and_enqueue(occ, defn)
            if ok and job is not None:
                self.metrics.occurrences_created += 1
                self.metrics.jobs_created += 1
                created.append(job)
        return created

    def handle_business_event(
        self,
        *,
        event_id: str,
        event_type: str,
        event_source: str,
        tenant_id: str,
        payload: dict[str, Any],
        correlation_id: str = "",
        causation_id: str = "",
        trigger_depth: int = 0,
    ) -> list[AutomationJob]:
        created: list[AutomationJob] = []
        for defn in self.registry.list(tenant_id=tenant_id):
            if defn.status is not AutomationStatus.ENABLED:
                continue
            if self.store.is_stopped(tenant_id=defn.tenant_id, automation_id=defn.automation_id):
                continue
            if defn.trigger.trigger_type is not TriggerType.EVENT:
                continue
            self.metrics.triggers_evaluated += 1
            occ = self.event_eval.evaluate(
                defn,
                event_id=event_id,
                event_type=event_type,
                event_source=event_source,
                tenant_id=tenant_id,
                payload=payload,
                correlation_id=correlation_id,
                causation_id=causation_id,
                trigger_depth=trigger_depth,
            )
            if occ is None:
                self.metrics.occurrences_deduplicated += 1
                continue
            ok, job = self.store.record_occurrence_and_enqueue(
                occ, defn, case_reference=str(payload.get("case_id", ""))
            )
            if ok and job is not None:
                self.metrics.occurrences_created += 1
                self.metrics.jobs_created += 1
                created.append(job)
        return created

    def trigger_manual(
        self,
        automation_id: str,
        *,
        idempotency_key: str,
        input_reference: dict[str, Any] | None = None,
    ) -> AutomationJob | None:
        defn = self.registry.get(automation_id)
        if defn is None:
            raise KeyError(f"Unknown automation: {automation_id}")
        if self.store.is_stopped(tenant_id=defn.tenant_id, automation_id=defn.automation_id):
            raise AutomationSecurityError(f"Automation {automation_id!r} is stopped by Stop Switch")
        self.registry.validate_grant(defn)
        now_iso = datetime.now(UTC).isoformat()
        occ = TriggerOccurrence(
            occurrence_id="occ-" + uuid4().hex[:12],
            automation_id=defn.automation_id,
            automation_version=defn.version,
            trigger_type=TriggerType.MANUAL,
            trigger_source_id="manual-api",
            scheduled_at=now_iso,
            observed_at=now_iso,
            deduplication_key=f"manual:{defn.automation_id}:{idempotency_key}",
            input_reference=dict(input_reference or {}),
        )
        ok, job = self.store.record_occurrence_and_enqueue(occ, defn)
        if ok and job is not None:
            self.metrics.occurrences_created += 1
            self.metrics.jobs_created += 1
            return job
        self.metrics.occurrences_deduplicated += 1
        return None


class AutomationWorker:
    """Background worker claiming AutomationJobs with Lease+Fencing and running AgentRuntime."""

    def __init__(
        self,
        *,
        worker_id: str,
        store: AutomationStore,
        registry: AutomationRegistry,
        agent_registry: AgentRegistry,
        gateway: ModelGateway,
        tool_registry: ToolRegistry,
        hook_dispatcher: HookDispatcher | None = None,
        transaction_bridge: TransactionAwareMCPBridge | None = None,
        allowed_domains: frozenset[str] = frozenset({"commerce", "transaction", "general"}),
    ) -> None:
        self.worker_id = worker_id
        self.store = store
        self.registry = registry
        self.agent_registry = agent_registry
        self.runtime_factory = SubagentRuntimeFactory(
            gateway=gateway, tool_registry=tool_registry, hook_dispatcher=hook_dispatcher
        )
        self.transaction_bridge = transaction_bridge
        self.allowed_domains = allowed_domains
        self.metrics = AutomationMetrics()

    async def process_one(self, *, lease_seconds: float = 60.0) -> AutomationJob | None:
        """Claim and execute a single due AutomationJob with full auth, budget, and fencing checks."""
        job = self.store.claim_next_job(self.worker_id, lease_seconds=lease_seconds)
        if job is None:
            return None
        self.metrics.jobs_claimed += 1
        start = perf_counter()

        defn = self.registry.get(job.automation_id)
        if defn is None:
            self.store.fenced_update_job(
                job.job_id,
                owner_id=self.worker_id,
                expected_epoch=job.ownership_epoch,
                new_status=AutomationJobStatus.FAILED,
                event_payload={"error": "AUTOMATION_NOT_FOUND"},
            )
            return self.store.get_job(job.job_id)

        # 1. Stop Switch & Pause check
        if (
            defn.status is AutomationStatus.PAUSED
            or defn.status is AutomationStatus.DISABLED
            or self.store.is_stopped(tenant_id=defn.tenant_id, automation_id=defn.automation_id)
        ):
            self.store.fenced_update_job(
                job.job_id,
                owner_id=self.worker_id,
                expected_epoch=job.ownership_epoch,
                new_status=AutomationJobStatus.CANCELLED,
                event_payload={"reason": "AUTOMATION_STOPPED_OR_PAUSED"},
            )
            self.metrics.jobs_cancelled += 1
            return self.store.get_job(job.job_id)

        # 2. Validate AutomationGrant (expiry, revocation, digest)
        try:
            grant = self.registry.validate_grant(defn)
        except AutomationSecurityError as exc:
            self.metrics.auth_rejections += 1
            self.store.fenced_update_job(
                job.job_id,
                owner_id=self.worker_id,
                expected_epoch=job.ownership_epoch,
                new_status=AutomationJobStatus.FAILED,
                event_payload={"error": str(exc)},
            )
            return self.store.get_job(job.job_id)

        # 3. Check daily automation budget
        day_utc = datetime.now(UTC).strftime("%Y-%m-%d")
        if not self.store.consume_daily_budget(
            defn.automation_id,
            day_utc=day_utc,
            tokens=min(2000, defn.budget.max_total_tokens),
            max_jobs=defn.budget.daily_max_jobs,
            max_tokens=defn.budget.daily_max_tokens,
        ):
            self.metrics.budget_rejections += 1
            self.store.fenced_update_job(
                job.job_id,
                owner_id=self.worker_id,
                expected_epoch=job.ownership_epoch,
                new_status=AutomationJobStatus.FAILED,
                event_payload={"error": "DAILY_BUDGET_EXHAUSTED"},
            )
            return self.store.get_job(job.job_id)

        # 4. Crash Recovery Guard: if this is a retry/takeover (attempt_count > 1) and there is
        # an unresolved UNKNOWN transaction effect in the shared ledger, DO NOT blindly replay!
        if (
            job.attempt_count > 1
            and self.transaction_bridge is not None
            and self.transaction_bridge.has_unresolved_effects()
        ):
            self.store.fenced_update_job(
                job.job_id,
                owner_id=self.worker_id,
                expected_epoch=job.ownership_epoch,
                new_status=AutomationJobStatus.MANUAL_REVIEW_REQUIRED,
                event_payload={
                    "reason": "CRASH_RECOVERY_UNKNOWN_EFFECT_PRESERVED",
                    "attempt_count": job.attempt_count,
                },
            )
            return self.store.get_job(job.job_id)

        # Transition CLAIMED -> RUNNING with fencing check
        if not self.store.fenced_update_job(
            job.job_id,
            owner_id=self.worker_id,
            expected_epoch=job.ownership_epoch,
            new_status=AutomationJobStatus.RUNNING,
        ):
            self.metrics.fencing_rejections += 1
            return self.store.get_job(job.job_id)

        # 5. Execute real Nexus AgentRuntime (reusing existing AgentLoop)
        agent_def = self.agent_registry.get(defn.agent_reference)
        if agent_def is None:
            self.store.fenced_update_job(
                job.job_id,
                owner_id=self.worker_id,
                expected_epoch=job.ownership_epoch,
                new_status=AutomationJobStatus.FAILED,
                event_payload={"error": f"AGENT_NOT_FOUND:{defn.agent_reference}"},
            )
            return self.store.get_job(job.job_id)

        effective_tools = (
            frozenset(defn.allowed_tools) & frozenset(agent_def.allowed_tools)
            if defn.allowed_tools
            else frozenset(agent_def.allowed_tools)
        )
        effective_effects = (
            frozenset({EffectClass.READ_ONLY})
            if grant.auth_mode is AutomationAuthMode.READ_ONLY
            else frozenset({EffectClass.READ_ONLY, EffectClass.WRITE})
        )

        from nexus.delegation import DelegationRequest

        run_id = f"autorun-{job.job_id}-{uuid4().hex[:6]}"
        session_id = f"autosess-{job.job_id}"
        req_stub = DelegationRequest(
            task_id=job.job_id,
            parent_run_id=run_id,
            root_run_id=run_id,
            target_agent=agent_def.agent_id,
            objective=defn.objective,
            tenant_id=job.tenant_id,
            actor_id=job.actor_reference,
            deadline_seconds=defn.timeout_seconds,
        )
        runtime, _ = self.runtime_factory.create(
            agent_def,
            req_stub,
            effective_tools=effective_tools,
            max_model_rounds=min(defn.budget.max_model_calls, agent_def.budget.max_model_rounds),
            max_tool_calls=min(defn.budget.max_tool_calls, agent_def.budget.max_tool_calls),
        )
        trusted_actor = TrustedActor(
            job.actor_reference,
            job.tenant_id,
            effective_tools,
            domains=self.allowed_domains,
            effects=effective_effects,
        )
        user_input = (
            f"Automation [{defn.automation_id}@{defn.version}] Mode={grant.auth_mode.value}\n"
            f"Objective: {defn.objective}\n"
            f"Input: {json.dumps(job.input_reference, ensure_ascii=False, sort_keys=True)}"
        )
        run_req = RunRequest(
            context=RunContext(session_id=session_id, run_id=run_id),
            agent_id=agent_def.agent_id,
            user_input=user_input,
            actor=trusted_actor,
            budget_override=BudgetLimit(
                model_rounds=min(defn.budget.max_model_calls, agent_def.budget.max_model_rounds),
                tool_calls=min(defn.budget.max_tool_calls, agent_def.budget.max_tool_calls),
                automatic_seconds=defn.timeout_seconds,
            ),
            trusted_intent_ref=str(job.input_reference.get("intent_id", "")) or None,
        )
        run_result = await runtime.run(run_req)
        elapsed = perf_counter() - start
        final_text = ""
        if run_result.final_message is not None:
            final_text = " ".join(
                b.text for b in run_result.final_message.blocks if isinstance(b, TextBlock)
            )

        # Determine final job status based on Auth Mode + Run Outcome
        if run_result.outcome is Outcome.EXTERNAL_OUTCOME_UNKNOWN or run_result.unresolved:
            final_status = AutomationJobStatus.MANUAL_REVIEW_REQUIRED
        elif grant.auth_mode is AutomationAuthMode.PROPOSAL_ONLY and run_result.outcome in {
            Outcome.VERIFIED,
            Outcome.UNVERIFIED,
        }:
            final_status = AutomationJobStatus.WAITING_FOR_APPROVAL
            self.metrics.jobs_waiting_approval += 1
        elif run_result.outcome in {Outcome.VERIFIED, Outcome.UNVERIFIED}:
            final_status = AutomationJobStatus.COMPLETED
            self.metrics.jobs_completed += 1
        else:
            final_status = AutomationJobStatus.FAILED
            self.metrics.jobs_failed += 1

        # Fenced final update (stale worker with old epoch CANNOT overwrite!)
        updated_ok = self.store.fenced_update_job(
            job.job_id,
            owner_id=self.worker_id,
            expected_epoch=job.ownership_epoch,
            new_status=final_status,
            root_run_id=run_id,
            result_reference=f"report:{job.job_id}",
            event_payload={"outcome": run_result.outcome.value, "tool_calls": run_result.tool_calls},
        )
        if not updated_ok:
            self.metrics.fencing_rejections += 1
            return self.store.get_job(job.job_id)

        # Persist structured report & notification
        report = AutomationResult(
            job_id=job.job_id,
            automation_id=defn.automation_id,
            run_references=(run_id,),
            processed_cases=1,
            completed_cases=1 if final_status is AutomationJobStatus.COMPLETED else 0,
            awaiting_approval_cases=1 if final_status is AutomationJobStatus.WAITING_FOR_APPROVAL else 0,
            unresolved_cases=1 if final_status is AutomationJobStatus.MANUAL_REVIEW_REQUIRED else 0,
            failed_cases=1 if final_status is AutomationJobStatus.FAILED else 0,
            evidence_references=tuple(run_result.completion.evidence_refs),
            token_usage=run_result.estimated_tokens,
            tool_call_count=run_result.tool_calls,
            duration_seconds=elapsed,
            summary=final_text,
        )
        self.store.save_report(report)
        self.store.save_notification(
            NotificationRecord(
                notification_id="notif-" + uuid4().hex[:10],
                tenant_id=job.tenant_id,
                actor_id=job.actor_reference,
                automation_id=defn.automation_id,
                job_id=job.job_id,
                level="WARNING"
                if final_status
                in {AutomationJobStatus.WAITING_FOR_APPROVAL, AutomationJobStatus.MANUAL_REVIEW_REQUIRED}
                else "INFO",
                title=f"Automation {defn.name}: {final_status.value}",
                body=final_text[:400],
            )
        )
        return self.store.get_job(job.job_id)
