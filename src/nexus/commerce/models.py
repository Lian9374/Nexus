"""P5.2 Commerce Platform v1.0 & Saga Orchestration Data Models."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class OperationType(StrEnum):
    REFUND = "REFUND"
    ORDER_CANCEL = "ORDER_CANCEL"
    INVENTORY_RESERVE = "INVENTORY_RESERVE"
    INVENTORY_RELEASE = "INVENTORY_RELEASE"
    INVENTORY_ALLOCATE = "INVENTORY_ALLOCATE"
    EXCHANGE_CREATE = "EXCHANGE_CREATE"
    EXCHANGE_FINALIZE = "EXCHANGE_FINALIZE"
    FULFILLMENT_CREATE = "FULFILLMENT_CREATE"
    FULFILLMENT_CANCEL = "FULFILLMENT_CANCEL"
    ADDRESS_UPDATE = "ADDRESS_UPDATE"


class SagaStatus(StrEnum):
    CREATED = "CREATED"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    AUTHORIZED = "AUTHORIZED"
    RUNNING = "RUNNING"
    WAITING_FOR_RECONCILIATION = "WAITING_FOR_RECONCILIATION"
    WAITING_RETRY = "WAITING_RETRY"
    COMPENSATING = "COMPENSATING"
    COMPENSATED = "COMPENSATED"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class StepStatus(StrEnum):
    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    CONFIRMED = "CONFIRMED"
    UNKNOWN = "UNKNOWN"
    FAILED = "FAILED"
    COMPENSATING = "COMPENSATING"
    COMPENSATED = "COMPENSATED"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


class InventoryReservationStatus(StrEnum):
    RESERVED = "RESERVED"
    ALLOCATED = "ALLOCATED"
    RELEASED = "RELEASED"
    EXPIRED = "EXPIRED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


class FulfillmentStatus(StrEnum):
    CREATED = "CREATED"
    READY_TO_SHIP = "READY_TO_SHIP"
    SHIPPING = "SHIPPING"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True, slots=True)
class ProviderCapability:
    provider_id: str
    supports_idempotency: bool = True
    supports_lookup_by_reference: bool = True
    supports_conditional_update: bool = True
    cancellable_statuses: tuple[str, ...] = ("CREATED", "READY_TO_SHIP")
    address_updatable_statuses: tuple[str, ...] = ("CREATED", "READY_TO_SHIP")


@dataclass(frozen=True, slots=True)
class BusinessOperationDefinition:
    operation_type: OperationType
    operation_version: str
    effect_classification: str  # READ_ONLY | LOCAL_WRITE | EXTERNAL_WRITE | MONEY_WRITE
    compensation_operation: OperationType | None = None
    requires_authorization: bool = True
    supports_reconciliation: bool = True


@dataclass(frozen=True, slots=True)
class CompositeBusinessProposal:
    proposal_id: str
    tenant_id: str
    case_id: str
    saga_type: str
    order_id: str
    proposed_actions: tuple[str, ...]
    input_payload: dict[str, Any]
    estimated_refund_minor: int
    policy_version: str
    proposal_fingerprint: str
    expires_at: datetime
    status: str = "PENDING_APPROVAL"
    approval_reference: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self, *, mask_pii: bool = True) -> dict[str, Any]:
        payload = dict(self.input_payload)
        if mask_pii and "new_address" in payload:
            payload["new_address"] = redact_address(str(payload["new_address"]))
        return {
            "proposal_id": self.proposal_id,
            "tenant_id": self.tenant_id,
            "case_id": self.case_id,
            "saga_type": self.saga_type,
            "order_id": self.order_id,
            "proposed_actions": list(self.proposed_actions),
            "input_payload": payload,
            "estimated_refund_minor": self.estimated_refund_minor,
            "policy_version": self.policy_version,
            "proposal_fingerprint": self.proposal_fingerprint,
            "expires_at": self.expires_at.isoformat(),
            "status": self.status,
            "approval_reference": self.approval_reference,
        }


@dataclass(frozen=True, slots=True)
class SagaStepDefinition:
    step_key: str
    operation_type: OperationType
    depends_on: tuple[str, ...] = ()
    compensation_operation: OperationType | None = None
    forward_recoverable: bool = True


@dataclass(frozen=True, slots=True)
class SagaDefinition:
    saga_type: str
    definition_version: str
    steps: tuple[SagaStepDefinition, ...]


@dataclass(frozen=True, slots=True)
class SagaStepInstance:
    step_id: str
    saga_id: str
    step_key: str
    operation_type: OperationType
    canonical_business_identity: str
    intent_id: str
    effect_id: str
    step_status: StepStatus
    output_data: dict[str, Any] = field(default_factory=dict)
    compensation_reference: str = ""
    attempt_count: int = 0
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "saga_id": self.saga_id,
            "step_key": self.step_key,
            "operation_type": self.operation_type.value,
            "canonical_business_identity": self.canonical_business_identity,
            "intent_id": self.intent_id,
            "effect_id": self.effect_id,
            "step_status": self.step_status.value,
            "output_data": dict(self.output_data),
            "compensation_reference": self.compensation_reference,
            "attempt_count": self.attempt_count,
            "version": self.version,
        }


@dataclass(frozen=True, slots=True)
class SagaInstance:
    saga_id: str
    saga_type: str
    definition_version: str
    business_identity: str
    proposal_id: str
    approval_reference: str
    tenant_id: str
    case_id: str
    order_id: str
    execution_status: SagaStatus
    owner_id: str = ""
    ownership_epoch: int = 0
    version: int = 1
    steps: tuple[SagaStepInstance, ...] = ()
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "saga_id": self.saga_id,
            "saga_type": self.saga_type,
            "definition_version": self.definition_version,
            "business_identity": self.business_identity,
            "proposal_id": self.proposal_id,
            "approval_reference": self.approval_reference,
            "tenant_id": self.tenant_id,
            "case_id": self.case_id,
            "order_id": self.order_id,
            "execution_status": self.execution_status.value,
            "owner_id": self.owner_id,
            "ownership_epoch": self.ownership_epoch,
            "version": self.version,
            "steps": [s.to_dict() for s in self.steps],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class CommerceMetrics:
    sagas_created: int = 0
    sagas_completed: int = 0
    sagas_compensated: int = 0
    sagas_manual_review: int = 0
    forward_recoveries: int = 0
    backward_compensations: int = 0
    cas_conflicts: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "sagas_created": self.sagas_created,
            "sagas_completed": self.sagas_completed,
            "sagas_compensated": self.sagas_compensated,
            "sagas_manual_review": self.sagas_manual_review,
            "forward_recoveries": self.forward_recoveries,
            "backward_compensations": self.backward_compensations,
            "cas_conflicts": self.cas_conflicts,
        }


def redact_address(raw: str) -> str:
    """Redact PII from street addresses for traces, logs, and non-privileged API responses."""
    cleaned = raw.strip()
    if len(cleaned) <= 6:
        return "***"
    return cleaned[:4] + "****" + cleaned[-2:]
