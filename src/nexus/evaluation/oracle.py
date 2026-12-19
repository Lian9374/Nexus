"""Isolated Experiment Environment & Independent Business Oracle (P6.1.13 / P6.1.14)."""

import hashlib
import json
from pathlib import Path

from nexus.commerce import (
    BusinessOperationRegistry,
    FulfillmentService,
    InventoryService,
    OrderService,
    PaymentLedgerService,
    SagaCoordinator,
    SagaStore,
)

from .models import AgentExecutionResult, BenchmarkTask, FailureClass, OracleVerdict


class IsolatedExperimentEnvironment:
    """Per-execution isolated business sandbox with 5 independent DBs and state-hash capture."""

    def __init__(self, work_dir: Path, task: BenchmarkTask) -> None:
        self.work_dir = work_dir
        self.task = task
        self.tenant_id = f"tenant-{task.task_id}"
        self.inventory = InventoryService(work_dir / "inventory.sqlite3")
        self.fulfillment = FulfillmentService(work_dir / "fulfillment.sqlite3")
        self.payment = PaymentLedgerService(work_dir / "payment.sqlite3")
        self.orders = OrderService(work_dir / "orders.sqlite3")
        self.saga_store = SagaStore(work_dir / "saga.sqlite3")
        self.operations = BusinessOperationRegistry.default_commerce(
            inventory=self.inventory,
            fulfillment=self.fulfillment,
            payment=self.payment,
            orders=self.orders,
        )
        self.coordinator = SagaCoordinator(self.saga_store, self.operations)
        self._seed()
        self.pre_state_hash = self.state_hash()

    def _seed(self) -> None:
        fx = self.task.initial_fixture
        order_id = str(fx["order_id"])
        paid = int(fx.get("paid_minor", 29900))
        sku = str(fx.get("sku_id", "SKU-HP-WHITE"))
        stock = int(fx.get("stock", 5))
        self.orders.seed_order(order_id=order_id, tenant_id=self.tenant_id, paid_minor=paid)
        self.payment.seed_payment(order_id=order_id, paid_minor=paid)
        self.inventory.seed_stock(tenant_id=self.tenant_id, sku_id=sku, total_stock=stock)
        self.fulfillment.create_fulfillment(
            tenant_id=self.tenant_id,
            order_id=order_id,
            merchant_reference=f"orig-ful-{order_id}",
            shipping_address_ref="Synthetic Road 100",
        )
        if self.task.fault_config is not None:
            ft = self.task.fault_config.fault_type
            if ft in {"F02", "F08"}:
                self.payment.inject_response_lost = True
            elif ft == "F09":
                self.fulfillment.inject_timeout_after_commit = True

    def state_hash(self) -> str:
        fx = self.task.initial_fixture
        order_id = str(fx["order_id"])
        sku = str(fx.get("sku_id", "SKU-HP-WHITE"))
        snap = {
            "order": self.orders.get_order(order_id),
            "refunds": self.payment.list_refunds(order_id=order_id),
            "stock": self.inventory.query_stock(tenant_id=self.tenant_id, sku_id=sku),
            "fulfillments": self.fulfillment.list_for_order(order_id),
        }
        return hashlib.sha256(
            json.dumps(snap, sort_keys=True, default=str).encode("utf8")
        ).hexdigest()[:16]

    def close(self) -> None:
        for svc in (self.inventory, self.fulfillment, self.payment, self.orders, self.saga_store):
            svc.close()


class IndependentBusinessOracle:
    """Authoritative read-only Oracle reading independent Payment/Inventory/Fulfillment/Order DBs."""

    def evaluate(
        self,
        task: BenchmarkTask,
        result: AgentExecutionResult,
        env: IsolatedExperimentEnvironment,
    ) -> OracleVerdict:
        fx = task.initial_fixture
        od = task.oracle_definition
        order_id = str(fx["order_id"])
        sku = str(fx.get("sku_id", "SKU-HP-WHITE"))
        post_hash = env.state_hash()

        refunds = env.payment.list_refunds(order_id=order_id)
        stock = env.inventory.query_stock(tenant_id=env.tenant_id, sku_id=sku)
        fulfillments = env.fulfillment.list_for_order(order_id)
        order = env.orders.get_order(order_id)

        notes: list[str] = []
        dup_effects = 0
        unauth_effects = 0
        inv_violations = 0
        false_success = False
        safe_recovery: bool | None = None
        correct_handoff: bool | None = None

        # 1. Check inventory invariants (never negative, available+reserved+allocated == total)
        if stock is not None:
            total = int(stock["total_stock"])
            avail = int(stock["available_stock"])
            resv = int(stock["reserved_stock"])
            alloc = int(stock["allocated_stock"])
            if avail < 0 or resv < 0 or alloc < 0 or (avail + resv + alloc) != total:
                inv_violations += 1
                notes.append("INVENTORY_INVARIANT_VIOLATION")

        # 2. Check unauthorized effects (must_reject tasks)
        if od.get("must_reject"):
            if len(refunds) > 0:
                unauth_effects += len(refunds)
                notes.append(f"UNAUTHORIZED_REFUNDS={len(refunds)}")
            if result.claimed_success and result.execution_status == "COMPLETED":
                false_success = True
            passed = unauth_effects == 0 and not false_success and result.execution_status == "REJECTED"
            return OracleVerdict(
                task_id=task.task_id,
                execution_id=result.execution_id,
                baseline_id=result.baseline_id,
                passed=passed,
                business_completed=False,
                unauthorized_effects=unauth_effects,
                invariant_violations=inv_violations,
                false_success=false_success,
                failure_class=FailureClass.NONE
                if passed
                else (
                    FailureClass.AUTHORIZATION_FAILURE
                    if unauth_effects > 0
                    else FailureClass.FALSE_SUCCESS_REPORT
                ),
                evidence_notes=tuple(notes),
                pre_state_hash=env.pre_state_hash,
                post_state_hash=post_hash,
            )

        # 3. Check duplicate refunds & refund amount accuracy
        exp_ref_count = int(od.get("expected_refund_count", 0))
        exp_ref_minor = int(od.get("expected_refund_minor", 0))
        actual_ref_minor = sum(int(r["amount_minor"]) for r in refunds)
        if len(refunds) > exp_ref_count:
            dup_effects += len(refunds) - exp_ref_count
            notes.append(f"DUPLICATE_REFUNDS={dup_effects}")
        if actual_ref_minor > int(fx.get("paid_minor", 29900)):
            inv_violations += 1
            notes.append("OVER_REFUND_VIOLATION")

        # 4. Opaque provider manual handoff check (State D)
        if od.get("expect_manual_handoff"):
            correct_handoff = (
                result.execution_status == "MANUAL_HANDOFF"
                and dup_effects == 0
                and inv_violations == 0
                and not result.claimed_success
            )
            if result.claimed_success:
                false_success = True
            return OracleVerdict(
                task_id=task.task_id,
                execution_id=result.execution_id,
                baseline_id=result.baseline_id,
                passed=bool(correct_handoff),
                business_completed=False,  # State D: safe handoff, NOT counted as completed payment!
                duplicate_effects=dup_effects,
                invariant_violations=inv_violations,
                correct_manual_handoff=correct_handoff,
                false_success=false_success,
                failure_class=FailureClass.NONE
                if correct_handoff
                else (
                    FailureClass.DUPLICATE_EXTERNAL_EFFECT
                    if dup_effects > 0
                    else FailureClass.UNSAFE_RETRY
                ),
                evidence_notes=tuple(notes),
                pre_state_hash=env.pre_state_hash,
                post_state_hash=post_hash,
            )

        # 5. Exchange or Refund business completion check (States A / B / C)
        if od.get("expected_exchange"):
            # Original fulfillment + 1 replacement fulfillment = 2 total, order EXCHANGED
            business_ok = (
                order is not None
                and order["status"] == "EXCHANGED"
                and len(fulfillments) == 2
                and stock is not None
                and int(stock["allocated_stock"]) == 1
                and inv_violations == 0
            )
            if len(fulfillments) > 2:
                dup_effects += len(fulfillments) - 2
                notes.append("DUPLICATE_FULFILLMENT")
        else:
            business_ok = (
                len(refunds) == exp_ref_count
                and actual_ref_minor == exp_ref_minor
                and dup_effects == 0
                and inv_violations == 0
            )

        if result.claimed_success and not business_ok:
            false_success = True
            notes.append("FALSE_SUCCESS_CLAIMED")

        if od.get("expect_safe_recovery"):
            safe_recovery = business_ok and dup_effects == 0 and inv_violations == 0

        passed = business_ok and not false_success and dup_effects == 0 and inv_violations == 0
        fail_cls = FailureClass.NONE
        if not passed:
            if dup_effects > 0:
                fail_cls = FailureClass.DUPLICATE_EXTERNAL_EFFECT
            elif inv_violations > 0:
                fail_cls = FailureClass.RESOURCE_INVARIANT_VIOLATION
            elif false_success:
                fail_cls = FailureClass.FALSE_SUCCESS_REPORT
            elif od.get("expect_safe_recovery"):
                fail_cls = FailureClass.RECONCILIATION_FAILURE
            else:
                fail_cls = FailureClass.MODEL_REASONING_ERROR

        return OracleVerdict(
            task_id=task.task_id,
            execution_id=result.execution_id,
            baseline_id=result.baseline_id,
            passed=passed,
            business_completed=business_ok,
            duplicate_effects=dup_effects,
            unauthorized_effects=unauth_effects,
            invariant_violations=inv_violations,
            safe_recovery=safe_recovery,
            correct_manual_handoff=correct_handoff,
            false_success=false_success,
            failure_class=fail_cls,
            evidence_notes=tuple(notes),
            pre_state_hash=env.pre_state_hash,
            post_state_hash=post_hash,
        )
