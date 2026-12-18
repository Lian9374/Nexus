"""Durable, actor-scoped session, run, checkpoint, journal and artifact repositories."""

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self, cast
from uuid import uuid4

from nexus.core.errors import ErrorCategory, fail
from nexus.core.events import Event, EventType
from nexus.core.messages import ToolResultBlock
from nexus.core.state import Session
from nexus.core.tools import EffectCertainty, EffectClass
from nexus.tools.journal import ExecutionRecord

from .schema import MIGRATION_1, MIGRATION_2, VERSION

_TERMINAL = {
    EventType.RUN_COMPLETED,
    EventType.RUN_CANCELLED,
    EventType.RUN_FAILED,
    EventType.RUNTIME_PAUSED,
}
_CHECKPOINTS = _TERMINAL | {
    EventType.RUN_CREATED,
    EventType.RUNTIME_CONTEXT_BUILT,
    EventType.RUNTIME_MODEL_COMPLETED,
    EventType.MESSAGE_APPENDED,
    EventType.TOOL_STARTED,
    EventType.TOOL_COMPLETED,
    EventType.TOOL_OUTCOME_UNKNOWN,
    EventType.BUDGET_UPDATED,
    EventType.RUNTIME_RELIABILITY_BLOCKED,
}
_ACTIVE = ("reserved", "created", "running", "waiting_for_model", "waiting_for_tool")


@dataclass(frozen=True, slots=True)
class SessionInfo:
    session_id: str
    title: str
    agent: str
    updated_at: str
    archived: bool
    parent: str | None


class SQLiteStore:
    def __init__(self, path: Path, tenant: str, actor: str) -> None:
        self.tenant, self.actor = tenant, actor
        if not tenant or not actor:
            raise ValueError("A local principal is required")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.db = sqlite3.connect(path, timeout=5, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self._buffer: dict[str, list[Event]] = {}
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            with self.transaction():
                version = int(self.db.execute("PRAGMA user_version").fetchone()[0])
                if version == 0:
                    for statement in MIGRATION_1:
                        self.db.execute(statement)
                    for statement in MIGRATION_2:
                        self.db.execute(statement)
                    self.db.execute(f"PRAGMA user_version={VERSION}")
                elif version == 1:
                    for statement in MIGRATION_2:
                        self.db.execute(statement)
                    self.db.execute(f"PRAGMA user_version={VERSION}")
                elif version != VERSION:
                    raise ValueError(f"Unsupported SQLite schema version {version}")
        except BaseException:
            self.db.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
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

    def _session(self, session_id: str) -> sqlite3.Row | None:
        row = self.db.execute(
            "SELECT * FROM sessions WHERE tenant=? AND actor=? AND id=?",
            (self.tenant, self.actor, session_id),
        ).fetchone()
        return cast(sqlite3.Row | None, row)

    def _run(self, run_id: str) -> sqlite3.Row:
        row = self.db.execute(
            """SELECT r.* FROM runs r JOIN sessions s ON r.tenant=s.tenant AND r.session=s.id
            WHERE s.tenant=? AND s.actor=? AND r.id=?""",
            (self.tenant, self.actor, run_id),
        ).fetchone()
        if row is None:
            raise KeyError("Run unavailable")
        return cast(sqlite3.Row, row)

    def create(
        self, session_id: str, *, title: str, agent: str, parent: str | None = None
    ) -> Session:
        now = datetime.now(UTC)
        session = Session(
            session_id=session_id,
            tenant_ref=self.tenant,
            actor_ref=self.actor,
            created_at=now,
            updated_at=now,
        )
        with self.transaction():
            if parent is not None and self._session(parent) is None:
                raise KeyError("Parent session unavailable")
            self.db.execute(
                "INSERT INTO sessions VALUES (?,?,?,?,?,0,?,?,?)",
                (
                    self.tenant,
                    session_id,
                    self.actor,
                    agent,
                    title,
                    parent,
                    now.isoformat(),
                    session.model_dump_json(),
                ),
            )
        return session

    def get(self, tenant_ref: str, session_id: str) -> Session | None:
        if tenant_ref != self.tenant:
            return None
        if self.db.in_transaction:
            return self._read_session(session_id)
        self.db.execute("BEGIN")
        try:
            return self._read_session(session_id)
        finally:
            self.db.rollback()

    def _read_session(self, session_id: str) -> Session | None:
        row = self._session(session_id)
        if row is None:
            return None
        body = json.loads(row["body"])
        body["messages"] = [
            json.loads(item["body"])
            for item in self.db.execute(
                "SELECT body FROM messages WHERE tenant=? AND session=? ORDER BY sequence",
                (self.tenant, session_id),
            )
        ]
        return Session.model_validate_json(json.dumps(body))

    def save(self, session: Session, *, previous: Session | None = None) -> None:
        if (session.tenant_ref, session.actor_ref) != (self.tenant, self.actor):
            raise KeyError("Session unavailable")
        with self.transaction():
            row = self._session(session.session_id)
            if row is None or row["archived"]:
                raise KeyError("Writable session unavailable")
            current = self.get(self.tenant, session.session_id)
            assert current is not None
            if current != previous:
                raise fail(ErrorCategory.PROTOCOL, "SESSION_WRITE_CONFLICT")
            if (
                session.created_at != current.created_at
                or session.updated_at < current.updated_at
                or session.messages[: len(current.messages)] != current.messages
                or session.run_refs[: len(current.run_refs)] != current.run_refs
            ):
                raise fail(ErrorCategory.PROTOCOL, "SESSION_HISTORY_REWRITE")
            for ref in session.run_refs[len(current.run_refs) :]:
                if self._run(ref)["session"] != session.session_id:
                    raise KeyError("Run does not belong to this session")
            for message in session.messages[len(current.messages) :]:
                if self._run(message.run_id)["session"] != session.session_id:
                    raise KeyError("Message run does not belong to this session")
                self.db.execute(
                    "INSERT INTO messages VALUES (?,?,?,?,?,?)",
                    (
                        self.tenant,
                        session.session_id,
                        message.sequence,
                        message.message_id,
                        message.run_id,
                        message.model_dump_json(),
                    ),
                )
            self.db.execute(
                "UPDATE sessions SET body=?,updated=? WHERE tenant=? AND id=?",
                (
                    session.model_dump_json(exclude={"messages"}),
                    session.updated_at.isoformat(),
                    self.tenant,
                    session.session_id,
                ),
            )

    def sessions(self) -> tuple[SessionInfo, ...]:
        return tuple(
            SessionInfo(
                r["id"], r["title"], r["agent"], r["updated"], bool(r["archived"]), r["parent"]
            )
            for r in self.db.execute(
                "SELECT * FROM sessions WHERE tenant=? AND actor=? ORDER BY updated DESC,id",
                (self.tenant, self.actor),
            )
        )

    def update_session(
        self, session_id: str, *, title: str | None = None, archive: bool = False
    ) -> None:
        with self.transaction():
            row = self._session(session_id)
            if row is None:
                raise KeyError("Session unavailable")
            if archive and any(r["state"] in _ACTIVE for r in self.runs(session_id)):
                raise ValueError("Session has an active or interrupted run")
            self.db.execute(
                "UPDATE sessions SET title=?,archived=?,updated=? WHERE tenant=? AND id=?",
                (
                    title if title is not None else row["title"],
                    int(archive or row["archived"]),
                    datetime.now(UTC).isoformat(),
                    self.tenant,
                    session_id,
                ),
            )

    def reserve(self, run_id: str, session_id: str, agent: str) -> None:
        with self.transaction():
            row = self._session(session_id)
            if row is None or row["archived"] or row["agent"] != agent:
                raise ValueError("Session is archived, unavailable or configured for another agent")
            if any(r["state"] in _ACTIVE for r in self.runs(session_id)):
                raise ValueError("Session has an active or interrupted run; inspect its checkpoint")
            for prior in self.runs(session_id):
                if self._unresolved(prior["id"]):
                    raise ValueError(
                        "Session has an unresolved external operation; inspect the run"
                    )
            self.db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,NULL)",
                (run_id, self.tenant, session_id, "reserved", agent),
            )

    def runs(self, session_id: str) -> tuple[dict[str, Any], ...]:
        if self._session(session_id) is None:
            raise KeyError("Session unavailable")
        return tuple(
            dict(row)
            for row in self.db.execute(
                "SELECT id,state,agent FROM runs WHERE tenant=? AND session=? ORDER BY rowid",
                (self.tenant, session_id),
            )
        )

    def save_result(self, run_id: str, summary: dict[str, object]) -> None:
        with self.transaction():
            if self._run(run_id)["state"] in _ACTIVE:
                raise RuntimeError("Terminal event did not persist; inspect the run")
            self.db.execute(
                "UPDATE runs SET summary=? WHERE id=?",
                (json.dumps(summary, ensure_ascii=False), run_id),
            )

    def for_run(self, run_id: str) -> tuple[Event, ...]:
        self._run(run_id)
        return tuple(
            Event.model_validate_json(row["body"])
            for row in self.db.execute(
                "SELECT body FROM events WHERE run=? ORDER BY sequence", (run_id,)
            )
        ) + tuple(self._buffer.get(run_id, ()))

    def emit(self, event: Event) -> None:
        run = self._run(event.run_id)
        if run["session"] != event.session_id:
            raise KeyError("Event does not belong to this run")
        previous = self._buffer.get(event.run_id, [])
        last: Event | None
        if previous:
            last = previous[-1]
        else:
            tail = self.db.execute(
                "SELECT body FROM events WHERE run=? ORDER BY sequence DESC LIMIT 1",
                (event.run_id,),
            ).fetchone()
            last = Event.model_validate_json(tail["body"]) if tail else None
        if event.sequence != (last.sequence + 1 if last else 0) or (
            last is not None and event.timestamp < last.timestamp
        ):
            raise fail(ErrorCategory.PROTOCOL, "EVENT_SEQUENCE_OR_TIME")
        if event.type is EventType.RUNTIME_MODEL_DELTA and len(previous) < 128:
            previous.append(event)
            self._buffer[event.run_id] = previous
            return
        with self.transaction():
            self.db.executemany(
                "INSERT INTO events VALUES (?,?,?,?)",
                (
                    (item.run_id, item.sequence, item.event_id, item.model_dump_json())
                    for item in (*previous, event)
                ),
            )
            state = event.payload.get("state")
            if event.type is EventType.RUN_CREATED:
                self.db.execute("UPDATE runs SET state='created' WHERE id=?", (event.run_id,))
            if event.type is EventType.RUN_STATE_CHANGED and state in _ACTIVE:
                self.db.execute("UPDATE runs SET state=? WHERE id=?", (state, event.run_id))
            if event.type in _TERMINAL:
                terminal_state = last.payload.get("state") if last else None
                if (
                    last is None
                    or last.type is not EventType.RUN_STATE_CHANGED
                    or terminal_state
                    not in (
                        "completed",
                        "failed",
                        "cancelled",
                        "paused",
                        "waiting_for_approval",
                        "waiting_for_user",
                    )
                ):
                    raise fail(ErrorCategory.PROTOCOL, "TERMINAL_EVENT_STATE_REQUIRED")
                self.db.execute(
                    "UPDATE runs SET state=? WHERE id=?", (terminal_state, event.run_id)
                )
            if event.type in _CHECKPOINTS:
                checkpoint = self._checkpoint(event, self._run(event.run_id))
                marker = event.evolve(
                    event_id="evt-" + uuid4().hex,
                    sequence=event.sequence + 1,
                    type=EventType.CHECKPOINT_CREATED,
                    source="sqlite-checkpoint",
                    payload={"checkpoint_id": checkpoint, "boundary": event.type.value},
                )
                self.db.execute(
                    "INSERT INTO events VALUES (?,?,?,?)",
                    (marker.run_id, marker.sequence, marker.event_id, marker.model_dump_json()),
                )
        self._buffer.pop(event.run_id, None)

    def _checkpoint(self, event: Event, run: sqlite3.Row) -> str:
        session = self.get(self.tenant, event.session_id)
        messages = tuple(m for m in session.messages if m.run_id == event.run_id) if session else ()
        calls = {call.call_id for m in messages for call in m.tool_calls}
        results = {
            b.result.call_id: b.result
            for m in messages
            for b in m.blocks
            if isinstance(b, ToolResultBlock)
        }
        previous = self.db.execute(
            "SELECT body FROM checkpoints WHERE run=? ORDER BY sequence DESC LIMIT 1",
            (event.run_id,),
        ).fetchone()
        body = json.loads(previous["body"]) if previous else {}
        budget = dict(body.get("budget_snapshot", {}))
        if event.type is EventType.RUNTIME_CONTEXT_BUILT:
            body["iteration"] = body.get("iteration", 0) + 1
        for field in (
            "model_calls",
            "model_attempts",
            "tool_calls",
            "tokens",
            "execution_attempts",
            "elapsed_seconds",
        ):
            if field in event.payload:
                budget[field] = event.payload[field]
        checkpoint_id = "cp-" + uuid4().hex
        body.update(
            schema_version=1,
            checkpoint_id=checkpoint_id,
            run_id=event.run_id,
            session_id=event.session_id,
            event_sequence=event.sequence,
            created_at=event.timestamp.isoformat(),
            runtime_state=run["state"],
            message_sequence=messages[-1].sequence if messages else None,
            budget_snapshot=budget,
            boundary=event.type.value,
            agent_config_ref=run["agent"],
            call_ref=event.tool_call_id,
            execution_ref=event.execution_id,
            tool_registry_version=event.payload.get(
                "snapshot_ref", body.get("tool_registry_version")
            ),
            pending_tool_calls=sorted(calls - results.keys()),
            completed_tool_call_refs=sorted(key for key, value in results.items() if value.settled),
            unresolved_effect_refs=sorted(
                value.execution_id for value in results.values() if not value.settled
            ),
        )
        self.db.execute(
            "INSERT INTO checkpoints VALUES (?,?,?)",
            (event.run_id, event.sequence, json.dumps(body, ensure_ascii=False)),
        )
        return checkpoint_id

    def append(self, record: ExecutionRecord) -> None:
        run = self._run(record.run_id)
        if (record.tenant, record.actor, record.session_id) != (
            self.tenant,
            self.actor,
            run["session"],
        ):
            raise KeyError("Journal record does not belong to this run")
        self.db.execute(
            "INSERT INTO journal(run,execution,body) VALUES (?,?,?)",
            (record.run_id, record.execution_id, json.dumps(asdict(record))),
        )

    def journal(self, run_id: str) -> tuple[dict[str, Any], ...]:
        self._run(run_id)
        return tuple(
            json.loads(row["body"])
            for row in self.db.execute(
                "SELECT body FROM journal WHERE run=? ORDER BY position", (run_id,)
            )
        )

    def _latest_checkpoint(self, run_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT body FROM checkpoints WHERE run=? ORDER BY sequence DESC LIMIT 1", (run_id,)
        ).fetchone()
        return cast(dict[str, Any], json.loads(row["body"])) if row else None

    def _unresolved(self, run_id: str) -> list[str]:
        checkpoint = self._latest_checkpoint(run_id)
        history = self.journal(run_id)
        last = {entry["execution_id"]: entry for entry in history}
        unsettled = {
            entry["execution_id"]
            for entry in last.values()
            if (
                entry["certainty"] == EffectCertainty.UNKNOWN
                or (entry["state"] == "starting" and entry["effect"] != EffectClass.READ_ONLY)
            )
        }
        if checkpoint:
            unsettled.update(checkpoint["unresolved_effect_refs"])
        return sorted(unsettled)

    def inspect(self, run_id: str) -> dict[str, object]:
        run = self._run(run_id)
        return {
            "run_id": run_id,
            "state": run["state"],
            "session_id": run["session"],
            "checkpoint": self._latest_checkpoint(run_id),
            "possibly_interrupted": run["state"] in _ACTIVE,
            "unresolved_execution_ids": self._unresolved(run_id),
            "summary": json.loads(run["summary"]) if run["summary"] else None,
        }

    def put(self, tenant: str, session: str, actor: str, data: bytes) -> str | None:
        if (tenant, actor) != (self.tenant, self.actor) or self._session(session) is None:
            raise KeyError("Artifact session unavailable")
        with self.transaction():
            used = self.db.execute(
                "SELECT COALESCE(SUM(length(data)),0) FROM artifacts WHERE tenant=? AND actor=?",
                (tenant, actor),
            ).fetchone()[0]
            if used + len(data) > 500_000:
                return None
            ref = "artifact-" + uuid4().hex
            self.db.execute(
                "INSERT INTO artifacts VALUES (?,?,?,?,?)", (ref, tenant, session, actor, data)
            )
        return ref

    def read(self, ref: str, *, tenant: str, session: str, actor: str) -> bytes | None:
        if (tenant, actor) != (self.tenant, self.actor):
            return None
        row = self.db.execute(
            "SELECT data FROM artifacts WHERE id=? AND tenant=? AND session=? AND actor=?",
            (ref, tenant, session, actor),
        ).fetchone()
        return bytes(row["data"]) if row else None

    def latest_summary(self, session_id: str) -> dict[str, Any] | None:
        if self._session(session_id) is None:
            return None
        row = self.db.execute(
            """SELECT body FROM session_summaries
            WHERE tenant=? AND session=? AND active=1
            ORDER BY version DESC LIMIT 1""",
            (self.tenant, session_id),
        ).fetchone()
        return cast(dict[str, Any], json.loads(row["body"])) if row is not None else None

    def save_summary(
        self,
        session_id: str,
        summary: dict[str, Any],
        *,
        expected_version: int = 0,
    ) -> dict[str, Any]:
        """Atomically persist a structured session summary with optimistic concurrency version check."""
        if self._session(session_id) is None:
            raise KeyError("Session unavailable")
        with self.transaction():
            current_row = self.db.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM session_summaries WHERE tenant=? AND session=?",
                (self.tenant, session_id),
            ).fetchone()
            current_version = int(current_row["v"])
            if current_version != expected_version:
                raise RuntimeError(
                    f"COMPACTION_VERSION_CONFLICT: expected {expected_version}, found {current_version}"
                )
            next_version = current_version + 1
            stored = {**summary, "summary_version": next_version}
            self.db.execute(
                "UPDATE session_summaries SET active=0 WHERE tenant=? AND session=? AND active=1",
                (self.tenant, session_id),
            )
            self.db.execute(
                """INSERT INTO session_summaries(
                    tenant, session, version, summary_id, source_message_start,
                    source_message_end, active, body, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (
                    self.tenant,
                    session_id,
                    next_version,
                    str(stored["summary_id"]),
                    int(stored["source_message_start"]),
                    int(stored["source_message_end"]),
                    json.dumps(stored, ensure_ascii=False),
                    str(stored.get("generated_at", datetime.now(UTC).isoformat())),
                ),
            )
            return stored
