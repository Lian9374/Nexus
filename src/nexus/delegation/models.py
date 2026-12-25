"""Subagent Delegation, Structured Messages, Task Results, Aggregation, and Metrics."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ContextInheritanceMode(StrEnum):
    """How a subagent receives context from its parent (logical branch, not OS fork)."""

    ISOLATED = "ISOLATED"
    FORK_PREFIX = "FORK_PREFIX"


class SubagentExecutionMode(StrEnum):
    """Runtime execution / orchestration topology."""

    IN_PROCESS = "IN_PROCESS"
    COORDINATOR = "COORDINATOR"
    SPLIT_PANE = "SPLIT_PANE"


class VerificationVerdict(StrEnum):
    """Independent VerificationAgent verdict driving Coordinator delivery vs bounded rework."""

    PASS = "PASS"
    PARTIAL = "PARTIAL"
    FAIL = "FAIL"


class DelegatedTaskState(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_FOR_TOOL = "WAITING_FOR_TOOL"
    WAITING_FOR_INPUT = "WAITING_FOR_INPUT"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


class AgentMessageType(StrEnum):
    TASK_ASSIGNMENT = "TASK_ASSIGNMENT"
    TASK_RESULT = "TASK_RESULT"
    TASK_ERROR = "TASK_ERROR"
    PROGRESS_UPDATE = "PROGRESS_UPDATE"
    CLARIFICATION_REQUEST = "CLARIFICATION_REQUEST"
    CANCEL_REQUEST = "CANCEL_REQUEST"


@dataclass(frozen=True, slots=True)
class DelegationRequest:
    task_id: str
    parent_run_id: str
    root_run_id: str
    target_agent: str
    objective: str
    tenant_id: str
    actor_id: str
    input_references: dict[str, Any] = field(default_factory=dict)
    expected_output_schema: str = "structured-findings"
    dependency_task_ids: tuple[str, ...] = ()
    requested_capabilities: tuple[str, ...] = ()
    requested_tokens: int = 8_000
    requested_model_calls: int = 4
    requested_tool_calls: int = 8
    deadline_seconds: float = 25.0
    depth: int = 1
    case_id: str | None = None
    intent_ref: str | None = None
    context_mode: ContextInheritanceMode = ContextInheritanceMode.ISOLATED
    execution_mode: SubagentExecutionMode = SubagentExecutionMode.IN_PROCESS
    fork_prefix_messages: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class AgentMessage:
    message_id: str
    root_run_id: str
    sender_agent_id: str
    recipient_agent_id: str
    task_id: str
    message_type: AgentMessageType
    payload: dict[str, Any] = field(default_factory=dict)
    evidence_references: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    delivery_status: str = "DELIVERED"


@dataclass(frozen=True, slots=True)
class SubagentResult:
    task_id: str
    agent_id: str
    agent_version: str
    run_id: str
    outcome: DelegatedTaskState
    structured_output: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    evidence_references: tuple[str, ...] = ()
    unresolved_questions: tuple[str, ...] = ()
    uncertainty: bool = False
    errors: tuple[str, ...] = ()
    token_usage: int = 0
    tool_call_count: int = 0
    duration_seconds: float = 0.0
    started_at: float = 0.0
    finished_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "agent_id": self.agent_id,
            "agent_version": self.agent_version,
            "run_id": self.run_id,
            "outcome": self.outcome.value,
            "structured_output": dict(self.structured_output),
            "summary": self.summary,
            "evidence_references": list(self.evidence_references),
            "unresolved_questions": list(self.unresolved_questions),
            "uncertainty": self.uncertainty,
            "errors": list(self.errors),
            "token_usage": self.token_usage,
            "tool_call_count": self.tool_call_count,
            "duration_seconds": round(self.duration_seconds, 4),
        }


@dataclass(frozen=True, slots=True)
class AggregatedReport:
    root_run_id: str
    results: tuple[SubagentResult, ...]
    evidence_references: tuple[str, ...]
    conflicts: tuple[str, ...]
    unresolved_questions: tuple[str, ...]
    has_unknown_effects: bool
    reviewer_notes: str = ""
    summary: str = ""


@dataclass(slots=True)
class DelegationMetrics:
    agent_delegation_total: int = 0
    subagent_execution_total: int = 0
    active_subagent_count: int = 0
    delegation_rejected_total: int = 0
    subagent_failure_total: int = 0
    shared_budget_exhausted_total: int = 0
    context_isolation_denied_total: int = 0
    task_cancellation_total: int = 0
    result_conflict_total: int = 0
    multi_agent_total_tokens: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "agent_delegation_total": self.agent_delegation_total,
            "subagent_execution_total": self.subagent_execution_total,
            "active_subagent_count": self.active_subagent_count,
            "delegation_rejected_total": self.delegation_rejected_total,
            "subagent_failure_total": self.subagent_failure_total,
            "shared_budget_exhausted_total": self.shared_budget_exhausted_total,
            "context_isolation_denied_total": self.context_isolation_denied_total,
            "task_cancellation_total": self.task_cancellation_total,
            "result_conflict_total": self.result_conflict_total,
            "multi_agent_total_tokens": self.multi_agent_total_tokens,
        }
