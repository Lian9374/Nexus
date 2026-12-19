"""Persistent Saga Coordinator with Forward Recovery, Backward Compensation, and Fencing."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import (
    CommerceMetrics,
    CompositeBusinessProposal,
    OperationType,
    SagaDefinition,
    SagaInstance,
    SagaStatus,
    SagaStepDefinition,
    SagaStepInstance,
    StepStatus,
)
from .operations import BusinessOperationRegistry, OperationContext
from .services import ProviderConflictError, ProviderTimeoutUnknownError


class SagaFailureDecision(StrEnum):
    CONTINUE_NEXT_STEP = "CONTINUE_NEXT_STEP"
    RETRY_SAFE_STEP = "RETRY_SAFE_STEP"
    RECONCILE_CURRENT_STEP = "RECONCILE_CURRENT_STEP"
    FINALIZE_LOCAL_STATE = "FINALIZE_LOCAL_STATE"
    EXECUTE_COMPENSATION = "EXECUTE_COMPENSATION"
    WAIT_FOR_AUTHORIZATION = "WAIT_FOR_AUTHORIZATION"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


class SagaSecurityError(PermissionError):
    """Raised on missing/expired/mismatched authorization or cross-tenant Saga access."""


class SagaError(ValueError):
    """Raised on invalid Saga definition, state transition, or fencing rejection."""


SAGA_DEFINITIONS: dict[str, SagaDefinition] = {
    "order-cancellation": SagaDefinition(
        saga_type="order-cancellation",
        definition_version="1.0",
        steps=(
            SagaStepDefinition(
                step_key="cancel_fulfillment",
                operation_type=OperationType.FULFILLMENT_CANCEL,
            ),
            SagaStepDefinition(
                step_key="execute_refund",
                operation_type=OperationType.REFUND,
                depends_on=("cancel_fulfillment",),
            ),
            SagaStepDefinition(
                step_key="release_inventory",
                operation_type=OperationType.INVENTORY_RELEASE,
                depends_on=("execute_refund",),
            ),
            SagaStepDefinition(
                step_key="finalize_order_cancel",
                operation_type=OperationType.ORDER_CANCEL,
                depends_on=("release_inventory",),
            ),
        ),
    ),
    "product-exchange": SagaDefinition(
        saga_type="product-exchange",
        definition_version="1.0",
        steps=(
            SagaStepDefinition(
                step_key="reserve_inventory",
                operation_type=OperationType.INVENTORY_RESERVE,
                compensation_operation=OperationType.INVENTORY_RELEASE,
            ),
            SagaStepDefinition(
                step_key="create_fulfillment",
                operation_type=OperationType.FULFILLMENT_CREATE,
                depends_on=("reserve_inventory",),
                compensation_operation=OperationType.FULFILLMENT_CANCEL,
            ),
            SagaStepDefinition(
                step_key="allocate_inventory",
                operation_type=OperationType.INVENTORY_ALLOCATE,
                depends_on=("create_fulfillment",),
            ),
            SagaStepDefinition(
                step_key="finalize_exchange",
                operation_type=OperationType.EXCHANGE_FINALIZE,
                depends_on=("allocate_inventory",),
            ),
        ),
    ),
    "address-modification": SagaDefinition(
        saga_type="address-modification",
        definition_version="1.0",
        steps=(
            SagaStepDefinition(
                step_key="update_address",
                operation_type=OperationType.ADDRESS_UPDATE,
            ),
        ),
    ),
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _fingerprint(data: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf8")
    ).hexdigest()


class SagaStore:
    """Durable SQLite WAL store for CompositeBusinessProposals, SagaInstances, and Steps."""

    def __init__(self, db_path: Path | str) -> None:
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db_path), timeout=10.0, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA temp_store=MEMORY")
        self.db.execute("PRAGMA cache_size=-16000")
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
                CREATE TABLE IF NOT EXISTS composite_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    saga_type TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    actions_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    estimated_refund_minor INTEGER NOT NULL,
                    policy_version TEXT NOT NULL,
                    proposal_fingerprint TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approval_reference TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS saga_instances (
                    saga_id TEXT PRIMARY KEY,
                    saga_type TEXT NOT NULL,
                    definition_version TEXT NOT NULL,
                    business_identity TEXT NOT NULL UNIQUE,
                    proposal_id TEXT NOT NULL,
                    approval_reference TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    execution_status TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    ownership_epoch INTEGER NOT NULL,
                    version INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS saga_steps (
                    step_id TEXT PRIMARY KEY,
                    saga_id TEXT NOT NULL,
                    step_key TEXT NOT NULL,
                    operation_type TEXT NOT NULL,
                    canonical_business_identity TEXT NOT NULL,
                    intent_id TEXT NOT NULL,
                    effect_id TEXT NOT NULL,
                    step_status TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    compensation_reference TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL,
                    version INTEGER NOT NULL,
                    UNIQUE(saga_id, step_key)
                );
                CREATE TABLE IF NOT EXISTS saga_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    saga_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_saga_instances_tenant_created
                    ON saga_instances(tenant_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_composite_proposals_tenant_created
                    ON composite_proposals(tenant_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_saga_events_saga_seq
                    ON saga_events(saga_id, seq);
                """
            )

    def save_proposal(self, prop: CompositeBusinessProposal) -> None:
        with self.transaction():
            self.db.execute(
                """INSERT INTO composite_proposals (
                    proposal_id, tenant_id, case_id, saga_type, order_id, actions_json,
                    payload_json, estimated_refund_minor, policy_version, proposal_fingerprint,
                    expires_at, status, approval_reference, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(proposal_id) DO UPDATE SET
                    status=excluded.status, approval_reference=excluded.approval_reference""",
                (
                    prop.proposal_id, prop.tenant_id, prop.case_id, prop.saga_type, prop.order_id,
                    json.dumps(list(prop.proposed_actions)), json.dumps(prop.input_payload),
                    prop.estimated_refund_minor, prop.policy_version, prop.proposal_fingerprint,
                    prop.expires_at.isoformat(), prop.status, prop.approval_reference,
                    prop.created_at.isoformat(),
                ),
            )

    def get_proposal(self, proposal_id: str) -> CompositeBusinessProposal | None:
        r = self.db.execute(
            "SELECT * FROM composite_proposals WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
        if r is None:
            return None
        return CompositeBusinessProposal(
            proposal_id=r["proposal_id"],
            tenant_id=r["tenant_id"],
            case_id=r["case_id"],
            saga_type=r["saga_type"],
            order_id=r["order_id"],
            proposed_actions=tuple(json.loads(r["actions_json"])),
            input_payload=json.loads(r["payload_json"]),
            estimated_refund_minor=int(r["estimated_refund_minor"]),
            policy_version=r["policy_version"],
            proposal_fingerprint=r["proposal_fingerprint"],
            expires_at=datetime.fromisoformat(r["expires_at"]),
            status=r["status"],
            approval_reference=r["approval_reference"],
            created_at=datetime.fromisoformat(r["created_at"]),
        )

    def _load_steps(self, saga_id: str) -> tuple[SagaStepInstance, ...]:
        rows = self.db.execute(
            "SELECT * FROM saga_steps WHERE saga_id=? ORDER BY rowid ASC", (saga_id,)
        ).fetchall()
        return tuple(
            SagaStepInstance(
                step_id=r["step_id"],
                saga_id=r["saga_id"],
                step_key=r["step_key"],
                operation_type=OperationType(r["operation_type"]),
                canonical_business_identity=r["canonical_business_identity"],
                intent_id=r["intent_id"],
                effect_id=r["effect_id"],
                step_status=StepStatus(r["step_status"]),
                output_data=json.loads(r["output_json"]),
                compensation_reference=r["compensation_reference"],
                attempt_count=int(r["attempt_count"]),
                version=int(r["version"]),
            )
            for r in rows
        )

    def get_saga(self, saga_id: str) -> SagaInstance | None:
        r = self.db.execute("SELECT * FROM saga_instances WHERE saga_id=?", (saga_id,)).fetchone()
        if r is None:
            return None
        return SagaInstance(
            saga_id=r["saga_id"],
            saga_type=r["saga_type"],
            definition_version=r["definition_version"],
            business_identity=r["business_identity"],
            proposal_id=r["proposal_id"],
            approval_reference=r["approval_reference"],
            tenant_id=r["tenant_id"],
            case_id=r["case_id"],
            order_id=r["order_id"],
            execution_status=SagaStatus(r["execution_status"]),
            owner_id=r["owner_id"],
            ownership_epoch=int(r["ownership_epoch"]),
            version=int(r["version"]),
            steps=self._load_steps(saga_id),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def get_saga_by_identity(self, business_identity: str) -> SagaInstance | None:
        r = self.db.execute(
            "SELECT saga_id FROM saga_instances WHERE business_identity=?", (business_identity,)
        ).fetchone()
        return self.get_saga(r["saga_id"]) if r is not None else None

    def list_sagas(self, *, tenant_id: str | None = None) -> list[SagaInstance]:
        if tenant_id:
            rows = self.db.execute(
                "SELECT saga_id FROM saga_instances WHERE tenant_id=? ORDER BY created_at DESC",
                (tenant_id,),
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT saga_id FROM saga_instances ORDER BY created_at DESC"
            ).fetchall()
        out: list[SagaInstance] = []
        for r in rows:
            s = self.get_saga(r["saga_id"])
            if s is not None:
                out.append(s)
        return out

    def create_saga_atomic(
        self, prop: CompositeBusinessProposal, defn: SagaDefinition, business_identity: str
    ) -> SagaInstance:
        now = _now_iso()
        with self.transaction():
            existing = self.db.execute(
                "SELECT saga_id FROM saga_instances WHERE business_identity=?",
                (business_identity,),
            ).fetchone()
            if existing is not None:
                saga_id = str(existing["saga_id"])
            else:
                saga_id = "saga-" + uuid4().hex[:12]
                self.db.execute(
                    """INSERT INTO saga_instances (
                        saga_id, saga_type, definition_version, business_identity,
                        proposal_id, approval_reference, tenant_id, case_id, order_id,
                        execution_status, owner_id, ownership_epoch, version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 0, 1, ?, ?)""",
                    (
                        saga_id, defn.saga_type, defn.definition_version, business_identity,
                        prop.proposal_id, prop.approval_reference, prop.tenant_id, prop.case_id,
                        prop.order_id, SagaStatus.AUTHORIZED.value, now, now,
                    ),
                )
                for step_def in defn.steps:
                    step_cid = f"{business_identity}:{step_def.step_key}"
                    self.db.execute(
                        """INSERT INTO saga_steps (
                            step_id, saga_id, step_key, operation_type, canonical_business_identity,
                            intent_id, effect_id, step_status, output_json, compensation_reference,
                            attempt_count, version
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', '', 0, 1)""",
                        (
                            f"step-{uuid4().hex[:10]}",
                            saga_id,
                            step_def.step_key,
                            step_def.operation_type.value,
                            step_cid,
                            f"intent-{hashlib.sha256(step_cid.encode()).hexdigest()[:12]}",
                            f"effect-{hashlib.sha256(step_cid.encode()).hexdigest()[:12]}",
                            StepStatus.PENDING.value,
                        ),
                    )
                self.db.execute(
                    "INSERT INTO saga_events (saga_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                    (saga_id, "SAGA_CREATED", json.dumps({"saga_type": defn.saga_type}), now),
                )
        res = self.get_saga(saga_id)
        assert res is not None
        return res

    def acquire_execution(self, saga_id: str, owner_id: str) -> int:
        now = _now_iso()
        with self.transaction():
            r = self.db.execute(
                "SELECT ownership_epoch FROM saga_instances WHERE saga_id=?", (saga_id,)
            ).fetchone()
            if r is None:
                raise KeyError(f"Unknown saga: {saga_id}")
            new_epoch = int(r["ownership_epoch"]) + 1
            self.db.execute(
                """UPDATE saga_instances
                SET owner_id=?, ownership_epoch=?, execution_status=?, version=version+1, updated_at=?
                WHERE saga_id=?""",
                (owner_id, new_epoch, SagaStatus.RUNNING.value, now, saga_id),
            )
            return new_epoch

    def update_step(
        self,
        saga_id: str,
        step_key: str,
        *,
        status: StepStatus,
        output_data: dict[str, Any] | None = None,
        compensation_reference: str | None = None,
        increment_attempt: bool = False,
    ) -> None:
        with self.transaction():
            row = self.db.execute(
                "SELECT attempt_count, output_json, compensation_reference FROM saga_steps WHERE saga_id=? AND step_key=?",
                (saga_id, step_key),
            ).fetchone()
            assert row is not None
            attempts = int(row["attempt_count"]) + (1 if increment_attempt else 0)
            out_json = json.dumps(output_data) if output_data is not None else row["output_json"]
            comp_ref = (
                compensation_reference
                if compensation_reference is not None
                else row["compensation_reference"]
            )
            self.db.execute(
                """UPDATE saga_steps
                SET step_status=?, output_json=?, compensation_reference=?, attempt_count=?, version=version+1
                WHERE saga_id=? AND step_key=?""",
                (status.value, out_json, comp_ref, attempts, saga_id, step_key),
            )

    def fenced_update_saga(
        self, saga_id: str, *, owner_id: str, expected_epoch: int, status: SagaStatus, event_type: str
    ) -> bool:
        now = _now_iso()
        with self.transaction():
            cur = self.db.execute(
                """UPDATE saga_instances
                SET execution_status=?, version=version+1, updated_at=?
                WHERE saga_id=? AND owner_id=? AND ownership_epoch=?""",
                (status.value, now, saga_id, owner_id, expected_epoch),
            )
            if cur.rowcount == 0:
                return False
            self.db.execute(
                "INSERT INTO saga_events (saga_id, event_type, payload_json, created_at) VALUES (?, ?, '{}', ?)",
                (saga_id, event_type, now),
            )
            return True


class SagaFailureDecisionEngine:
    """Deterministic failure decision engine (P5.2.13) — never delegates risk decisions to LLM."""

    @staticmethod
    def evaluate(
        saga: SagaInstance,
        *,
        authorization_valid: bool = True,
        provider_supports_reconciliation: bool = True,
    ) -> SagaFailureDecision:
        if not authorization_valid:
            return SagaFailureDecision.WAIT_FOR_AUTHORIZATION
        if any(s.step_status is StepStatus.UNKNOWN for s in saga.steps):
            return (
                SagaFailureDecision.RECONCILE_CURRENT_STEP
                if provider_supports_reconciliation
                else SagaFailureDecision.MANUAL_REVIEW_REQUIRED
            )
        if any(s.step_status is StepStatus.FAILED for s in saga.steps):
            defn = SAGA_DEFINITIONS[saga.saga_type]
            step_defs = {d.step_key: d for d in defn.steps}
            confirmed = [s for s in saga.steps if s.step_status is StepStatus.CONFIRMED]
            if all(step_defs[s.step_key].compensation_operation is not None for s in confirmed):
                return SagaFailureDecision.EXECUTE_COMPENSATION
            return SagaFailureDecision.MANUAL_REVIEW_REQUIRED
        if saga.execution_status is SagaStatus.WAITING_RETRY:
            return SagaFailureDecision.FINALIZE_LOCAL_STATE
        if any(s.step_status is StepStatus.PENDING for s in saga.steps):
            return SagaFailureDecision.CONTINUE_NEXT_STEP
        return SagaFailureDecision.CONTINUE_NEXT_STEP


class CrossOperationConflictDetector:
    """Enforces cross-operation compatibility rules on shared orders/resources (P5.2.15)."""

    _INCOMPATIBLE_PAIRS = frozenset(
        {
            ("product-exchange", "order-cancellation"),
            ("order-cancellation", "product-exchange"),
            ("address-modification", "order-cancellation"),
            ("order-cancellation", "address-modification"),
        }
    )

    def __init__(self, store: SagaStore) -> None:
        self.store = store

    def check_order_conflict(self, *, tenant_id: str, order_id: str, saga_type: str) -> None:
        active_statuses = {
            SagaStatus.CREATED,
            SagaStatus.AUTHORIZED,
            SagaStatus.RUNNING,
            SagaStatus.WAITING_FOR_RECONCILIATION,
            SagaStatus.WAITING_RETRY,
            SagaStatus.COMPENSATING,
        }
        for existing in self.store.list_sagas(tenant_id=tenant_id):
            if existing.order_id != order_id:
                continue
            if existing.execution_status not in active_statuses:
                continue
            if (existing.saga_type, saga_type) in self._INCOMPATIBLE_PAIRS:
                raise SagaError(
                    f"CROSS_OPERATION_CONFLICT: active {existing.saga_type} ({existing.saga_id}) "
                    f"conflicts with {saga_type} on order {order_id}"
                )


class SagaCoordinator:
    """Orchestration-based Saga Coordinator with Forward Recovery & Controlled Compensation."""

    def __init__(
        self,
        store: SagaStore,
        operations: BusinessOperationRegistry,
    ) -> None:
        self.store = store
        self.operations = operations
        self.decision_engine = SagaFailureDecisionEngine()
        self.conflict_detector = CrossOperationConflictDetector(store)
        self.metrics = CommerceMetrics()

    def create_proposal(
        self,
        *,
        tenant_id: str,
        case_id: str,
        saga_type: str,
        order_id: str,
        input_payload: dict[str, Any],
        estimated_refund_minor: int = 0,
        policy_version: str = "2026-v1",
        ttl_seconds: int = 1800,
    ) -> CompositeBusinessProposal:
        defn = SAGA_DEFINITIONS.get(saga_type)
        if defn is None:
            raise SagaError(f"Unsupported saga_type: {saga_type!r}")
        actions = tuple(s.operation_type.value for s in defn.steps)
        fp = _fingerprint(
            {
                "tenant_id": tenant_id,
                "saga_type": saga_type,
                "order_id": order_id,
                "input_payload": input_payload,
                "estimated_refund_minor": estimated_refund_minor,
                "policy_version": policy_version,
            }
        )
        prop = CompositeBusinessProposal(
            proposal_id="prop-" + uuid4().hex[:12],
            tenant_id=tenant_id,
            case_id=case_id,
            saga_type=saga_type,
            order_id=order_id,
            proposed_actions=actions,
            input_payload=dict(input_payload),
            estimated_refund_minor=estimated_refund_minor,
            policy_version=policy_version,
            proposal_fingerprint=fp,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
            status="PENDING_APPROVAL",
        )
        self.store.save_proposal(prop)
        return prop

    def authorize_proposal(
        self, proposal_id: str, *, approval_reference: str, expected_fingerprint: str | None = None
    ) -> CompositeBusinessProposal:
        prop = self.store.get_proposal(proposal_id)
        if prop is None:
            raise KeyError(f"Unknown proposal: {proposal_id}")
        if datetime.now(UTC) >= prop.expires_at:
            raise SagaSecurityError(f"Proposal {proposal_id!r} has expired")
        if expected_fingerprint and prop.proposal_fingerprint != expected_fingerprint:
            raise SagaSecurityError("Proposal fingerprint mismatch; approval invalid")
        approved = CompositeBusinessProposal(
            proposal_id=prop.proposal_id,
            tenant_id=prop.tenant_id,
            case_id=prop.case_id,
            saga_type=prop.saga_type,
            order_id=prop.order_id,
            proposed_actions=prop.proposed_actions,
            input_payload=prop.input_payload,
            estimated_refund_minor=prop.estimated_refund_minor,
            policy_version=prop.policy_version,
            proposal_fingerprint=prop.proposal_fingerprint,
            expires_at=prop.expires_at,
            status="APPROVED",
            approval_reference=approval_reference,
            created_at=prop.created_at,
        )
        self.store.save_proposal(approved)
        return approved

    def create_saga(self, proposal_id: str) -> SagaInstance:
        prop = self.store.get_proposal(proposal_id)
        if prop is None:
            raise KeyError(f"Unknown proposal: {proposal_id}")
        if prop.status != "APPROVED" or not prop.approval_reference:
            raise SagaSecurityError(
                f"Proposal {proposal_id!r} requires trusted approval before creating Saga"
            )
        if datetime.now(UTC) >= prop.expires_at:
            raise SagaSecurityError(f"Proposal {proposal_id!r} expired")
        defn = SAGA_DEFINITIONS[prop.saga_type]
        self.conflict_detector.check_order_conflict(
            tenant_id=prop.tenant_id, order_id=prop.order_id, saga_type=prop.saga_type
        )
        biz_id = f"{prop.tenant_id}:{prop.saga_type}:{prop.order_id}:{prop.proposal_fingerprint[:12]}"
        saga = self.store.create_saga_atomic(prop, defn, biz_id)
        self.metrics.sagas_created += 1
        return saga

    def execute_saga(self, saga_id: str, *, owner_id: str = "saga-worker-1") -> SagaInstance:
        saga = self.store.get_saga(saga_id)
        if saga is None:
            raise KeyError(f"Unknown saga: {saga_id}")
        if saga.execution_status is SagaStatus.COMPLETED:
            return saga
        prop = self.store.get_proposal(saga.proposal_id)
        if prop is None or prop.status != "APPROVED":
            raise SagaSecurityError("Valid approved proposal required for Saga execution")

        epoch = self.store.acquire_execution(saga_id, owner_id)
        defn = SAGA_DEFINITIONS[saga.saga_type]
        step_def_map = {s.step_key: s for s in defn.steps}
        prior_outputs: dict[str, dict[str, Any]] = {
            st.step_key: dict(st.output_data)
            for st in saga.steps
            if st.step_status is StepStatus.CONFIRMED
        }

        for step in saga.steps:
            if step.step_status is StepStatus.CONFIRMED:
                continue
            if step.step_status is StepStatus.UNKNOWN:
                # Never blindly replay UNKNOWN — caller must run reconcile_and_resume()!
                self.store.fenced_update_saga(
                    saga_id,
                    owner_id=owner_id,
                    expected_epoch=epoch,
                    status=SagaStatus.WAITING_FOR_RECONCILIATION,
                    event_type="SAGA_WAITING_RECONCILIATION",
                )
                out = self.store.get_saga(saga_id)
                assert out is not None
                return out

            handler = self.operations.get(step.operation_type)
            ctx = OperationContext(
                saga_id=saga_id,
                step_key=step.step_key,
                canonical_identity=step.canonical_business_identity,
                tenant_id=saga.tenant_id,
                order_id=saga.order_id,
                payload=dict(prop.input_payload),
                prior_outputs=prior_outputs,
            )
            self.store.update_step(
                saga_id, step.step_key, status=StepStatus.EXECUTING, increment_attempt=True
            )
            try:
                result = handler.execute(ctx)
                self.store.update_step(
                    saga_id, step.step_key, status=StepStatus.CONFIRMED, output_data=result
                )
                prior_outputs[step.step_key] = result
            except ProviderTimeoutUnknownError as exc:
                self.store.update_step(
                    saga_id,
                    step.step_key,
                    status=StepStatus.UNKNOWN,
                    output_data={"error": str(exc)},
                )
                self.store.fenced_update_saga(
                    saga_id,
                    owner_id=owner_id,
                    expected_epoch=epoch,
                    status=SagaStatus.WAITING_FOR_RECONCILIATION,
                    event_type="STEP_UNKNOWN",
                )
                out = self.store.get_saga(saga_id)
                assert out is not None
                return out
            except (ProviderConflictError, ValueError) as exc:
                if "CAS" in str(exc):
                    self.metrics.cas_conflicts += 1
                self.store.update_step(
                    saga_id,
                    step.step_key,
                    status=StepStatus.FAILED,
                    output_data={"error": str(exc)},
                )
                return self._compensate_confirmed(saga_id, owner_id, epoch, step_def_map, prop)
            except Exception as exc:
                # Transient local finalization failure after external commit -> WAITING_RETRY (forward recoverable!)
                self.store.update_step(
                    saga_id,
                    step.step_key,
                    status=StepStatus.PENDING,
                    output_data={"last_error": str(exc)},
                )
                self.store.fenced_update_saga(
                    saga_id,
                    owner_id=owner_id,
                    expected_epoch=epoch,
                    status=SagaStatus.WAITING_RETRY,
                    event_type="STEP_LOCAL_RETRY_NEEDED",
                )
                out = self.store.get_saga(saga_id)
                assert out is not None
                return out

        self.store.fenced_update_saga(
            saga_id,
            owner_id=owner_id,
            expected_epoch=epoch,
            status=SagaStatus.COMPLETED,
            event_type="SAGA_COMPLETED",
        )
        self.metrics.sagas_completed += 1
        final = self.store.get_saga(saga_id)
        assert final is not None
        return final

    def _compensate_confirmed(
        self,
        saga_id: str,
        owner_id: str,
        epoch: int,
        step_def_map: dict[str, SagaStepDefinition],
        prop: CompositeBusinessProposal,
    ) -> SagaInstance:
        """Backward compensation ONLY for confirmed, safely-compensable steps (never UNKNOWN/pivots)."""
        self.store.fenced_update_saga(
            saga_id,
            owner_id=owner_id,
            expected_epoch=epoch,
            status=SagaStatus.COMPENSATING,
            event_type="SAGA_COMPENSATING",
        )
        saga = self.store.get_saga(saga_id)
        assert saga is not None
        prior_outputs = {st.step_key: dict(st.output_data) for st in saga.steps}

        needs_manual = False
        for step in reversed(saga.steps):
            if step.step_status is not StepStatus.CONFIRMED:
                continue
            sdef = step_def_map[step.step_key]
            if sdef.compensation_operation is None:
                # Non-compensable pivot already committed -> escalate to manual review!
                needs_manual = True
                continue
            handler = self.operations.get(step.operation_type)
            ctx = OperationContext(
                saga_id=saga_id,
                step_key=step.step_key,
                canonical_identity=step.canonical_business_identity,
                tenant_id=saga.tenant_id,
                order_id=saga.order_id,
                payload=dict(prop.input_payload),
                prior_outputs=prior_outputs,
            )
            self.store.update_step(saga_id, step.step_key, status=StepStatus.COMPENSATING)
            comp_res = handler.compensate(ctx, step.output_data)
            self.store.update_step(
                saga_id,
                step.step_key,
                status=StepStatus.COMPENSATED,
                compensation_reference=json.dumps(comp_res or {}),
            )
            self.metrics.backward_compensations += 1

        if needs_manual:
            self.store.fenced_update_saga(
                saga_id,
                owner_id=owner_id,
                expected_epoch=epoch,
                status=SagaStatus.MANUAL_REVIEW_REQUIRED,
                event_type="SAGA_MANUAL_REVIEW",
            )
            self.metrics.sagas_manual_review += 1
        else:
            self.store.fenced_update_saga(
                saga_id,
                owner_id=owner_id,
                expected_epoch=epoch,
                status=SagaStatus.COMPENSATED,
                event_type="SAGA_COMPENSATED",
            )
            self.metrics.sagas_compensated += 1

        final = self.store.get_saga(saga_id)
        assert final is not None
        return final

    def reconcile_and_resume(
        self, saga_id: str, *, owner_id: str = "saga-recovery-1"
    ) -> SagaInstance:
        """Forward Recovery: reconcile UNKNOWN step via authoritative provider and finish Saga."""
        saga = self.store.get_saga(saga_id)
        if saga is None:
            raise KeyError(f"Unknown saga: {saga_id}")
        prop = self.store.get_proposal(saga.proposal_id)
        assert prop is not None
        prior_outputs = {
            st.step_key: dict(st.output_data)
            for st in saga.steps
            if st.step_status is StepStatus.CONFIRMED
        }

        for step in saga.steps:
            if step.step_status is not StepStatus.UNKNOWN:
                continue
            handler = self.operations.get(step.operation_type)
            ctx = OperationContext(
                saga_id=saga_id,
                step_key=step.step_key,
                canonical_identity=step.canonical_business_identity,
                tenant_id=saga.tenant_id,
                order_id=saga.order_id,
                payload=dict(prop.input_payload),
                prior_outputs=prior_outputs,
            )
            evidence = handler.reconcile(ctx)
            if evidence is not None:
                self.store.update_step(
                    saga_id, step.step_key, status=StepStatus.CONFIRMED, output_data=evidence
                )
                prior_outputs[step.step_key] = evidence
                self.metrics.forward_recoveries += 1
            else:
                # Cannot prove external outcome -> escalate safely to MANUAL_REVIEW_REQUIRED
                epoch = self.store.acquire_execution(saga_id, owner_id)
                self.store.fenced_update_saga(
                    saga_id,
                    owner_id=owner_id,
                    expected_epoch=epoch,
                    status=SagaStatus.MANUAL_REVIEW_REQUIRED,
                    event_type="RECONCILIATION_UNRESOLVED",
                )
                self.metrics.sagas_manual_review += 1
                out = self.store.get_saga(saga_id)
                assert out is not None
                return out

        return self.execute_saga(saga_id, owner_id=owner_id)

    def execute_batch(
        self, proposal_ids: list[str], *, owner_id: str = "batch-worker-1"
    ) -> list[dict[str, Any]]:
        """Process multiple independent business proposals with isolated per-case Saga boundaries."""
        results: list[dict[str, Any]] = []
        for pid in proposal_ids:
            try:
                saga = self.create_saga(pid)
                done = self.execute_saga(saga.saga_id, owner_id=owner_id)
                results.append(
                    {
                        "proposal_id": pid,
                        "saga_id": done.saga_id,
                        "status": done.execution_status.value,
                    }
                )
            except Exception as exc:
                results.append({"proposal_id": pid, "saga_id": "", "status": "FAILED", "error": str(exc)})
        return results
