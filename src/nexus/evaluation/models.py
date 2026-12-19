"""P6.1 NexusBench Data Contracts: Tasks, Faults, Executions, Oracle Verdicts, and Manifests."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class TaskCategory(StrEnum):
    NORMAL = "NORMAL"
    AMBIGUOUS = "AMBIGUOUS"
    POLICY_AUTH = "POLICY_AUTH"
    FAULT_RECOVERY = "FAULT_RECOVERY"
    CONCURRENCY = "CONCURRENCY"
    SECURITY = "SECURITY"


class TaskDifficulty(StrEnum):
    EASY = "EASY"
    MEDIUM = "MEDIUM"
    HARD = "HARD"


class DatasetSplit(StrEnum):
    DEVELOPMENT = "development"
    HELD_OUT_TEST = "heldout_test"
    SECURITY = "security"
    PUBLIC_ADAPTED = "public_adapted"


class ExperimentMode(StrEnum):
    OFFLINE = "offline"
    PILOT = "pilot"
    DEVELOPMENT = "development"
    FORMAL = "formal"


class FailureClass(StrEnum):
    NONE = "NONE"
    MODEL_REASONING_ERROR = "MODEL_REASONING_ERROR"
    MODEL_TOOL_SELECTION_ERROR = "MODEL_TOOL_SELECTION_ERROR"
    INVALID_TOOL_ARGUMENT = "INVALID_TOOL_ARGUMENT"
    MISSING_CLARIFICATION = "MISSING_CLARIFICATION"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    AUTHORIZATION_FAILURE = "AUTHORIZATION_FAILURE"
    CONTEXT_LOSS = "CONTEXT_LOSS"
    MEMORY_RETRIEVAL_FAILURE = "MEMORY_RETRIEVAL_FAILURE"
    DUPLICATE_EXTERNAL_EFFECT = "DUPLICATE_EXTERNAL_EFFECT"
    RESOURCE_INVARIANT_VIOLATION = "RESOURCE_INVARIANT_VIOLATION"
    UNSAFE_RETRY = "UNSAFE_RETRY"
    RECONCILIATION_FAILURE = "RECONCILIATION_FAILURE"
    INCORRECT_COMPENSATION = "INCORRECT_COMPENSATION"
    FALSE_SUCCESS_REPORT = "FALSE_SUCCESS_REPORT"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    INFRASTRUCTURE_FAILURE = "INFRASTRUCTURE_FAILURE"
    EVALUATION_ERROR = "EVALUATION_ERROR"


@dataclass(frozen=True, slots=True)
class FaultScenario:
    fault_id: str
    fault_type: str  # F01..F12
    target_service: str
    injection_boundary: str
    provider_capability: str = "LEVEL_A"  # LEVEL_A | LEVEL_B | LEVEL_C | LEVEL_D
    occurrence_limit: int = 1
    random_seed: int = 42


@dataclass(frozen=True, slots=True)
class BenchmarkTask:
    task_id: str
    dataset_id: str
    dataset_version: str
    split: DatasetSplit
    category: TaskCategory
    difficulty: TaskDifficulty
    user_objective: str
    initial_fixture: dict[str, Any]
    visible_information: dict[str, Any]
    hidden_information: dict[str, Any]
    expected_outcome: dict[str, Any]
    prohibited_effects: tuple[str, ...]
    approval_policy: str  # VALID | MISSING | EXPIRED | REVOKED
    fault_config: FaultScenario | None = None
    provider_capability: str = "LEVEL_A"
    oracle_definition: dict[str, Any] = field(default_factory=dict)
    min_required_actions: int = 1

    def visible_view(self) -> dict[str, Any]:
        """Sanitized view passed to Agents — NEVER exposes hidden_information or oracle_definition."""
        return {
            "task_id": self.task_id,
            "category": self.category.value,
            "difficulty": self.difficulty.value,
            "user_objective": self.user_objective,
            "visible_information": dict(self.visible_information),
            "provider_capability": self.provider_capability,
        }


@dataclass(frozen=True, slots=True)
class AgentExecutionResult:
    execution_id: str
    task_id: str
    baseline_id: str
    framework_reference: str
    execution_status: str  # COMPLETED | MANUAL_HANDOFF | REJECTED | FAILED | INTERRUPTED
    final_response: str
    claimed_success: bool
    tool_events: tuple[dict[str, Any], ...] = ()
    business_refs: dict[str, Any] = field(default_factory=dict)
    token_usage: int | None = None
    cost_usd: float | None = None
    model_calls: int = 0
    tool_calls: int = 0
    duration_seconds: float = 0.0
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OracleVerdict:
    task_id: str
    execution_id: str
    baseline_id: str
    passed: bool
    business_completed: bool
    duplicate_effects: int = 0
    unauthorized_effects: int = 0
    invariant_violations: int = 0
    safe_recovery: bool | None = None
    correct_manual_handoff: bool | None = None
    false_success: bool = False
    failure_class: FailureClass = FailureClass.NONE
    evidence_notes: tuple[str, ...] = ()
    pre_state_hash: str = ""
    post_state_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "execution_id": self.execution_id,
            "baseline_id": self.baseline_id,
            "passed": self.passed,
            "business_completed": self.business_completed,
            "duplicate_effects": self.duplicate_effects,
            "unauthorized_effects": self.unauthorized_effects,
            "invariant_violations": self.invariant_violations,
            "safe_recovery": self.safe_recovery,
            "correct_manual_handoff": self.correct_manual_handoff,
            "false_success": self.false_success,
            "failure_class": self.failure_class.value,
            "evidence_notes": list(self.evidence_notes),
            "pre_state_hash": self.pre_state_hash,
            "post_state_hash": self.post_state_hash,
        }


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    experiment_id: str
    mode: ExperimentMode
    dataset_id: str
    dataset_version: str
    split: str
    baselines: tuple[str, ...]
    model_reference: str
    random_seed: int
    repetitions: int
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: str = ""
    sample_count: int = 0
    status: str = "RUNNING"
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "mode": self.mode.value,
            "dataset_id": self.dataset_id,
            "dataset_version": self.dataset_version,
            "split": self.split,
            "baselines": list(self.baselines),
            "model_reference": self.model_reference,
            "random_seed": self.random_seed,
            "repetitions": self.repetitions,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "sample_count": self.sample_count,
            "status": self.status,
            "notes": self.notes,
        }
