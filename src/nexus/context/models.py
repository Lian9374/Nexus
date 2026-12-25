"""Context data models, priority hierarchy, contributor protocol, and structured summaries."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from nexus.core.messages import Message
from nexus.core.wire import JsonObject


class ContextSourceType(StrEnum):
    SYSTEM_INSTRUCTIONS = "SYSTEM_INSTRUCTIONS"
    DEVELOPER_INSTRUCTIONS = "DEVELOPER_INSTRUCTIONS"
    USER_MESSAGE = "USER_MESSAGE"
    ASSISTANT_MESSAGE = "ASSISTANT_MESSAGE"
    TOOL_CALL = "TOOL_CALL"
    TOOL_RESULT = "TOOL_RESULT"
    SESSION_SUMMARY = "SESSION_SUMMARY"
    WORKING_MEMORY = "WORKING_MEMORY"
    RETRIEVED_MEMORY = "RETRIEVED_MEMORY"
    BUSINESS_EVIDENCE = "BUSINESS_EVIDENCE"
    TRANSACTION_STATE = "TRANSACTION_STATE"
    ARTIFACT_REFERENCE = "ARTIFACT_REFERENCE"


class ContextPriority(StrEnum):
    P0 = "P0"  # System constraints, permissions, critical transaction state
    P1 = "P1"  # Current user request, active tasks, pending tool calls
    P2 = "P2"  # Task-relevant evidence & recent complete history
    P3 = "P3"  # Relevant long-term memory & experience
    P4 = "P4"  # Low-relevance older history & compactable content


class TrustLevel(StrEnum):
    SYSTEM = "SYSTEM"
    TRUSTED_BACKEND = "TRUSTED_BACKEND"
    USER = "USER"
    UNTRUSTED_DATA = "UNTRUSTED_DATA"


class ContextRetention(StrEnum):
    PINNED = "PINNED"
    COMPACTABLE = "COMPACTABLE"
    EPHEMERAL = "EPHEMERAL"


@dataclass(frozen=True, slots=True)
class ContextItem:
    item_id: str
    source_type: ContextSourceType
    source_reference: str
    content: str
    role: str
    priority: ContextPriority
    trust_level: TrustLevel
    retention_policy: ContextRetention
    estimated_tokens: int
    actual_tokens: int | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    metadata: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ContextContribution:
    contributor_id: str
    items: tuple[ContextItem, ...] = ()
    metadata: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ContextRequest:
    tenant: str
    actor: str
    agent_id: str
    session_id: str
    run_id: str
    query_text: str
    facts: JsonObject | None = None


class ContextContributor(Protocol):
    """Extensible protocol for Skills, Hooks, MCP, Plugins, Subagents, and Knowledge."""

    def collect(self, request: ContextRequest) -> ContextContribution: ...


@dataclass(frozen=True, slots=True)
class SessionSummary:
    summary_id: str
    session_id: str
    source_message_start: int
    source_message_end: int
    summary_version: int
    user_goals: tuple[str, ...] = ()
    completed_tasks: tuple[str, ...] = ()
    active_tasks: tuple[str, ...] = ()
    decisions: tuple[str, ...] = ()
    open_questions: tuple[str, ...] = ()
    evidence_references: tuple[str, ...] = ()
    artifact_references: tuple[str, ...] = ()
    pending_tool_references: tuple[str, ...] = ()
    transaction_references: tuple[str, ...] = ()
    generated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    summarizer_model: str = "deterministic-compactor-v1"
    verification_status: str = "VERIFIED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary_id": self.summary_id,
            "session_id": self.session_id,
            "source_message_start": self.source_message_start,
            "source_message_end": self.source_message_end,
            "summary_version": self.summary_version,
            "user_goals": list(self.user_goals),
            "completed_tasks": list(self.completed_tasks),
            "active_tasks": list(self.active_tasks),
            "decisions": list(self.decisions),
            "open_questions": list(self.open_questions),
            "evidence_references": list(self.evidence_references),
            "artifact_references": list(self.artifact_references),
            "pending_tool_references": list(self.pending_tool_references),
            "transaction_references": list(self.transaction_references),
            "generated_at": self.generated_at,
            "summarizer_model": self.summarizer_model,
            "verification_status": self.verification_status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionSummary":
        return cls(
            summary_id=str(data["summary_id"]),
            session_id=str(data["session_id"]),
            source_message_start=int(data["source_message_start"]),
            source_message_end=int(data["source_message_end"]),
            summary_version=int(data["summary_version"]),
            user_goals=tuple(str(x) for x in data.get("user_goals", ())),
            completed_tasks=tuple(str(x) for x in data.get("completed_tasks", ())),
            active_tasks=tuple(str(x) for x in data.get("active_tasks", ())),
            decisions=tuple(str(x) for x in data.get("decisions", ())),
            open_questions=tuple(str(x) for x in data.get("open_questions", ())),
            evidence_references=tuple(str(x) for x in data.get("evidence_references", ())),
            artifact_references=tuple(str(x) for x in data.get("artifact_references", ())),
            pending_tool_references=tuple(str(x) for x in data.get("pending_tool_references", ())),
            transaction_references=tuple(str(x) for x in data.get("transaction_references", ())),
            generated_at=str(data.get("generated_at", datetime.now(UTC).isoformat())),
            summarizer_model=str(data.get("summarizer_model", "deterministic-compactor-v1")),
            verification_status=str(data.get("verification_status", "VERIFIED")),
        )


class CompactionLevel(StrEnum):
    SNIP = "SNIP"
    MICRO = "MICRO"
    AUTO = "AUTO"
    REACTIVE = "REACTIVE"


@dataclass(frozen=True, slots=True)
class StagedContextCollapse:
    """Pre-folded historical span projection waiting to be drained before expensive Auto compaction."""

    collapse_id: str
    session_id: str
    covered_run_ids: tuple[str, ...]
    summary: SessionSummary
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass(frozen=True, slots=True)
class CompactionResult:
    compacted: bool
    trigger: str
    estimated_before: int
    estimated_after: int
    compaction_model_tokens: int
    protected_state_count: int
    summary: SessionSummary | None
    messages: tuple[Message, ...]
    error: str | None = None
    level: str = CompactionLevel.AUTO.value
    drained_collapse_id: str | None = None
