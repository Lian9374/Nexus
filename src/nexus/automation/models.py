"""Automation Engine data models: definitions, grants, triggers, jobs, results, notifications."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class AutomationStatus(StrEnum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    ENABLED = "ENABLED"
    PAUSED = "PAUSED"
    DISABLED = "DISABLED"
    INVALID = "INVALID"
    ARCHIVED = "ARCHIVED"


class TriggerType(StrEnum):
    MANUAL = "MANUAL"
    SCHEDULE = "SCHEDULE"
    EVENT = "EVENT"
    CONDITION = "CONDITION"


class OverlapPolicy(StrEnum):
    SKIP = "SKIP"
    QUEUE_ONE = "QUEUE_ONE"
    ALLOW_CONCURRENT = "ALLOW_CONCURRENT"
    CANCEL_PREVIOUS = "CANCEL_PREVIOUS"


class MisfirePolicy(StrEnum):
    SKIP = "SKIP"
    FIRE_ONCE = "FIRE_ONCE"
    BOUNDED_CATCH_UP = "BOUNDED_CATCH_UP"


class AutomationAuthMode(StrEnum):
    READ_ONLY = "READ_ONLY"
    PROPOSAL_ONLY = "PROPOSAL_ONLY"
    AUTHORIZED_EXECUTION = "AUTHORIZED_EXECUTION"


class AutomationJobStatus(StrEnum):
    PENDING = "PENDING"
    QUEUED = "QUEUED"
    CLAIMED = "CLAIMED"
    RUNNING = "RUNNING"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    WAITING_FOR_DEPENDENCY = "WAITING_FOR_DEPENDENCY"
    WAITING_RETRY = "WAITING_RETRY"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


ACTIVE_JOB_STATUSES = frozenset(
    {
        AutomationJobStatus.PENDING,
        AutomationJobStatus.QUEUED,
        AutomationJobStatus.CLAIMED,
        AutomationJobStatus.RUNNING,
        AutomationJobStatus.WAITING_FOR_APPROVAL,
        AutomationJobStatus.WAITING_FOR_DEPENDENCY,
        AutomationJobStatus.WAITING_RETRY,
    }
)


@dataclass(frozen=True, slots=True)
class TriggerConfig:
    trigger_type: TriggerType
    cron: str = ""
    interval_seconds: int = 0
    run_at_utc: str = ""
    timezone: str = "UTC"
    event_type: str = ""
    event_source: str = "commerce-outbox"
    condition_type: str = ""
    condition_threshold: int = 0
    check_interval_seconds: int = 300
    cooldown_seconds: int = 600


@dataclass(frozen=True, slots=True)
class AutomationBudgetPolicy:
    max_cases: int = 20
    max_model_calls: int = 16
    max_tool_calls: int = 40
    max_total_tokens: int = 40_000
    daily_max_jobs: int = 50
    daily_max_tokens: int = 200_000


@dataclass(frozen=True, slots=True)
class AutomationDefinition:
    automation_id: str
    name: str
    version: str
    description: str
    owner: str
    tenant_id: str
    agent_reference: str
    trigger: TriggerConfig
    objective: str
    input_references: dict[str, Any] = field(default_factory=dict)
    skills: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    auth_mode: AutomationAuthMode = AutomationAuthMode.READ_ONLY
    overlap_policy: OverlapPolicy = OverlapPolicy.SKIP
    misfire_policy: MisfirePolicy = MisfirePolicy.SKIP
    timeout_seconds: float = 120.0
    max_attempts: int = 2
    budget: AutomationBudgetPolicy = field(default_factory=AutomationBudgetPolicy)
    status: AutomationStatus = AutomationStatus.DISABLED
    content_digest: str = ""

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "automation_id": self.automation_id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "owner": self.owner,
            "tenant_id": self.tenant_id,
            "agent_reference": self.agent_reference,
            "trigger_type": self.trigger.trigger_type.value,
            "auth_mode": self.auth_mode.value,
            "overlap_policy": self.overlap_policy.value,
            "misfire_policy": self.misfire_policy.value,
            "status": self.status.value,
            "content_digest": self.content_digest,
        }


@dataclass(frozen=True, slots=True)
class AutomationGrant:
    grant_id: str
    automation_id: str
    definition_digest: str
    granted_by: str
    tenant_id: str
    allowed_agent: str
    auth_mode: AutomationAuthMode
    allowed_operation_types: tuple[str, ...] = ()
    amount_limit_minor: int = 0
    cumulative_amount_limit_minor: int = 0
    valid_from: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    status: str = "ACTIVE"


@dataclass(frozen=True, slots=True)
class TriggerOccurrence:
    occurrence_id: str
    automation_id: str
    automation_version: str
    trigger_type: TriggerType
    trigger_source_id: str
    scheduled_at: str
    observed_at: str
    deduplication_key: str
    input_reference: dict[str, Any] = field(default_factory=dict)
    correlation_id: str = ""
    causation_id: str = ""
    trigger_depth: int = 0
    status: str = "RECORDED"


@dataclass(frozen=True, slots=True)
class AutomationJob:
    job_id: str
    automation_id: str
    automation_version: str
    trigger_occurrence_id: str
    tenant_id: str
    actor_reference: str
    agent_reference: str
    case_reference: str
    input_reference: dict[str, Any]
    status: AutomationJobStatus
    priority: int = 100
    attempt_count: int = 0
    max_attempts: int = 2
    next_execution_at: str = ""
    deadline: str = ""
    owner_id: str = ""
    ownership_epoch: int = 0
    lease_until: str = ""
    root_run_id: str = ""
    result_reference: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "automation_id": self.automation_id,
            "automation_version": self.automation_version,
            "trigger_occurrence_id": self.trigger_occurrence_id,
            "tenant_id": self.tenant_id,
            "actor_reference": self.actor_reference,
            "agent_reference": self.agent_reference,
            "case_reference": self.case_reference,
            "input_reference": dict(self.input_reference),
            "status": self.status.value,
            "priority": self.priority,
            "attempt_count": self.attempt_count,
            "max_attempts": self.max_attempts,
            "owner_id": self.owner_id,
            "ownership_epoch": self.ownership_epoch,
            "lease_until": self.lease_until,
            "root_run_id": self.root_run_id,
            "result_reference": self.result_reference,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True, slots=True)
class AutomationResult:
    job_id: str
    automation_id: str
    run_references: tuple[str, ...]
    processed_cases: int = 0
    completed_cases: int = 0
    awaiting_approval_cases: int = 0
    unresolved_cases: int = 0
    failed_cases: int = 0
    evidence_references: tuple[str, ...] = ()
    transaction_references: tuple[str, ...] = ()
    token_usage: int = 0
    tool_call_count: int = 0
    duration_seconds: float = 0.0
    summary: str = ""
    completed_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "automation_id": self.automation_id,
            "run_references": list(self.run_references),
            "processed_cases": self.processed_cases,
            "completed_cases": self.completed_cases,
            "awaiting_approval_cases": self.awaiting_approval_cases,
            "unresolved_cases": self.unresolved_cases,
            "failed_cases": self.failed_cases,
            "evidence_references": list(self.evidence_references),
            "transaction_references": list(self.transaction_references),
            "token_usage": self.token_usage,
            "tool_call_count": self.tool_call_count,
            "duration_seconds": round(self.duration_seconds, 4),
            "summary": self.summary,
            "completed_at": self.completed_at,
        }


@dataclass(frozen=True, slots=True)
class NotificationRecord:
    notification_id: str
    tenant_id: str
    actor_id: str
    automation_id: str
    job_id: str
    level: str
    title: str
    body: str
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "notification_id": self.notification_id,
            "tenant_id": self.tenant_id,
            "actor_id": self.actor_id,
            "automation_id": self.automation_id,
            "job_id": self.job_id,
            "level": self.level,
            "title": self.title,
            "body": self.body,
            "created_at": self.created_at,
        }


@dataclass(slots=True)
class AutomationMetrics:
    triggers_evaluated: int = 0
    occurrences_created: int = 0
    occurrences_deduplicated: int = 0
    jobs_created: int = 0
    jobs_claimed: int = 0
    jobs_completed: int = 0
    jobs_waiting_approval: int = 0
    jobs_failed: int = 0
    jobs_cancelled: int = 0
    fencing_rejections: int = 0
    auth_rejections: int = 0
    budget_rejections: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "triggers_evaluated": self.triggers_evaluated,
            "occurrences_created": self.occurrences_created,
            "occurrences_deduplicated": self.occurrences_deduplicated,
            "jobs_created": self.jobs_created,
            "jobs_claimed": self.jobs_claimed,
            "jobs_completed": self.jobs_completed,
            "jobs_waiting_approval": self.jobs_waiting_approval,
            "jobs_failed": self.jobs_failed,
            "jobs_cancelled": self.jobs_cancelled,
            "fencing_rejections": self.fencing_rejections,
            "auth_rejections": self.auth_rejections,
            "budget_rejections": self.budget_rejections,
        }
