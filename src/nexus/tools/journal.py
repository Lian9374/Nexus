"""Content-free lifecycle records. The in-memory journal is process-local."""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from nexus.core.tools import EffectCertainty


@dataclass(frozen=True, slots=True)
class ExecutionRecord:
    execution_id: str
    call_id: str
    run_id: str
    session_id: str
    tool: str
    version: str | None
    actor: str
    tenant: str
    argument_fingerprint: str
    effect: str | None
    state: str
    certainty: EffectCertainty
    attempted: bool
    attempt: int
    timestamp: str
    code: str | None
    trace_id: str | None
    span_id: str | None
    intent_ref: str | None
    model_request_id: str | None
    snapshot_ref: str | None
    queue_seconds: float
    elapsed_seconds: float
    result_bytes: int = 0
    truncated: bool = False
    result_ref: str | None = None
    retry_hint: str | None = None

    @property
    def effect_state(self) -> str:
        if not self.attempted:
            return "not_attempted"
        return {
            EffectCertainty.NONE: "no_effect_confirmed",
            EffectCertainty.CONFIRMED: "effect_confirmed",
            EffectCertainty.UNKNOWN: "unknown",
        }[self.certainty]


class Journal(Protocol):
    def append(self, record: ExecutionRecord) -> None: ...


class MemoryJournal:
    def __init__(self, capacity: int = 100_000) -> None:
        if capacity < 1:
            raise ValueError("Journal capacity must be positive")
        self.capacity = capacity
        self._records: list[ExecutionRecord] = []

    def append(self, record: ExecutionRecord) -> None:
        if len(self._records) >= self.capacity:
            raise OSError("Execution journal is full")
        self._records.append(record)

    def records(self, run_id: str | None = None) -> tuple[ExecutionRecord, ...]:
        return tuple(r for r in self._records if run_id is None or r.run_id == run_id)

    def export(self, path: Path) -> None:
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            for row in self._records:
                stream.write(json.dumps({**asdict(row), "effect_state": row.effect_state}) + "\n")


def timestamp() -> str:
    return datetime.now(UTC).isoformat()
