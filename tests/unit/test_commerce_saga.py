"""P5.2 tests: Independent Providers, Order Cancel, Product Exchange, Address CAS, Forward/Backward Saga."""

import asyncio
from pathlib import Path

import httpx
import pytest

from nexus.commerce import (
    BusinessOperationRegistry,
    FulfillmentService,
    FulfillmentStatus,
    InventoryService,
    OrderService,
    PaymentLedgerService,
    RunningCommercePlatformAPI,
    SagaCoordinator,
    SagaError,
    SagaFailureDecision,
    SagaFailureDecisionEngine,
    SagaSecurityError,
    SagaStatus,
    SagaStore,
    StepStatus,
)


def _setup_platform(
    tmp_path: Path,
) -> tuple[InventoryService, FulfillmentService, PaymentLedgerService, OrderService, SagaStore, SagaCoordinator]:
    # 5 genuinely separate SQLite WAL DBs — no single local DB transaction can roll back across services!
    inv = InventoryService(tmp_path / "inventory.sqlite3")
    ful = FulfillmentService(tmp_path / "fulfillment.sqlite3")
    pay = PaymentLedgerService(tmp_path / "payment.sqlite3")
    orders = OrderService(tmp_path / "orders.sqlite3")
    saga_store = SagaStore(tmp_path / "saga.sqlite3")
    ops = BusinessOperationRegistry.default_commerce(
        inventory=inv, fulfillment=ful, payment=pay, orders=orders
    )
    coord = SagaCoordinator(saga_store, ops)
    return inv, ful, pay, orders, saga_store, coord


# ---------------------------------------------------------------------------
# 1. Product Exchange Happy Path & Backward Compensation
# ---------------------------------------------------------------------------


def test_product_exchange_happy_path_and_backward_compensation(tmp_path: Path) -> None:
    inv, ful, pay, orders, store, coord = _setup_platform(tmp_path)
    try:
        inv.seed_stock(tenant_id="t1", sku_id="SKU-HP-BLACK", total_stock=5)
        orders.seed_order(order_id="ORD-2001", tenant_id="t1", paid_minor=29900)

        # A. Happy path exchange
        p1 = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-2001",
            saga_type="product-exchange",
            order_id="ORD-2001",
            input_payload={"target_sku_id": "SKU-HP-BLACK", "quantity": 1, "exchange_id": "EX-2001"},
        )
        # Unapproved proposal rejected
        with pytest.raises(SagaSecurityError, match="trusted approval"):
            coord.create_saga(p1.proposal_id)

        coord.authorize_proposal(p1.proposal_id, approval_reference="APR-2001")
        saga1 = coord.create_saga(p1.proposal_id)
        done1 = coord.execute_saga(saga1.saga_id)
        assert done1.execution_status is SagaStatus.COMPLETED
        stock1 = inv.query_stock(tenant_id="t1", sku_id="SKU-HP-BLACK")
        assert stock1 is not None
        assert stock1["available_stock"] == 4
        assert stock1["reserved_stock"] == 0
        assert stock1["allocated_stock"] == 1
        assert orders.get_order("ORD-2001")["status"] == "EXCHANGED"  # type: ignore[index]

        # B. Backward compensation: Fulfillment rejects after Inventory reserved -> auto-release!
        orders.seed_order(order_id="ORD-2002", tenant_id="t1", paid_minor=29900)
        ful.inject_reject_create = True
        p2 = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-2002",
            saga_type="product-exchange",
            order_id="ORD-2002",
            input_payload={"target_sku_id": "SKU-HP-BLACK", "quantity": 1, "exchange_id": "EX-2002"},
        )
        coord.authorize_proposal(p2.proposal_id, approval_reference="APR-2002")
        saga2 = coord.create_saga(p2.proposal_id)
        done2 = coord.execute_saga(saga2.saga_id)
        assert done2.execution_status is SagaStatus.COMPENSATED
        assert done2.steps[0].step_status is StepStatus.COMPENSATED
        assert done2.steps[1].step_status is StepStatus.FAILED
        stock2 = inv.query_stock(tenant_id="t1", sku_id="SKU-HP-BLACK")
        assert stock2 is not None
        assert stock2["available_stock"] == 4  # Restored cleanly!
        assert stock2["reserved_stock"] == 0
        assert coord.metrics.backward_compensations == 1
    finally:
        for svc in (inv, ful, pay, orders, store):
            svc.close()


# ---------------------------------------------------------------------------
# 2. Forward Recovery on UNKNOWN Fulfillment Timeout + Local Finalize Retry
# ---------------------------------------------------------------------------


def test_exchange_forward_recovery_on_unknown_timeout_and_local_retry(tmp_path: Path) -> None:
    inv, ful, pay, orders, store, coord = _setup_platform(tmp_path)
    try:
        inv.seed_stock(tenant_id="t1", sku_id="SKU-HP-WHITE", total_stock=3)
        orders.seed_order(order_id="ORD-3001", tenant_id="t1", paid_minor=29900)

        # Inject timeout AFTER Fulfillment commits externally -> UNKNOWN!
        ful.inject_timeout_after_commit = True
        # Also inject transient local finalization failure on first attempt
        orders.inject_local_finalize_error = True

        p = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-3001",
            saga_type="product-exchange",
            order_id="ORD-3001",
            input_payload={"target_sku_id": "SKU-HP-WHITE", "quantity": 1, "exchange_id": "EX-3001"},
        )
        coord.authorize_proposal(p.proposal_id, approval_reference="APR-3001")
        saga = coord.create_saga(p.proposal_id)

        step1_res = coord.execute_saga(saga.saga_id)
        assert step1_res.execution_status is SagaStatus.WAITING_FOR_RECONCILIATION
        assert step1_res.steps[1].step_status is StepStatus.UNKNOWN
        # Inventory reservation is HELD, NOT blindly released!
        stock_mid = inv.query_stock(tenant_id="t1", sku_id="SKU-HP-WHITE")
        assert stock_mid is not None and stock_mid["reserved_stock"] == 1

        # Reconcile UNKNOWN -> confirms existing Fulfillment, allocates inventory, hits local finalize retry
        step2_res = coord.reconcile_and_resume(saga.saga_id)
        assert step2_res.execution_status is SagaStatus.WAITING_RETRY
        assert coord.metrics.forward_recoveries == 1

        # Resume forward -> completes local finalization WITHOUT duplicating Fulfillment!
        step3_res = coord.execute_saga(saga.saga_id)
        assert step3_res.execution_status is SagaStatus.COMPLETED
        assert len(ful.list_for_order("ORD-3001")) == 1  # Strictly 1 fulfillment!
        stock_end = inv.query_stock(tenant_id="t1", sku_id="SKU-HP-WHITE")
        assert stock_end is not None and stock_end["allocated_stock"] == 1 and stock_end["reserved_stock"] == 0
    finally:
        for svc in (inv, ful, pay, orders, store):
            svc.close()


# ---------------------------------------------------------------------------
# 3. Order Cancellation (Paid Unshipped vs. Ship-vs-Cancel Race)
# ---------------------------------------------------------------------------


def test_order_cancellation_and_ship_vs_cancel_race(tmp_path: Path) -> None:
    inv, ful, pay, orders, store, coord = _setup_platform(tmp_path)
    try:
        inv.seed_stock(tenant_id="t1", sku_id="SKU-KB", total_stock=5)
        orders.seed_order(order_id="ORD-4001", tenant_id="t1", paid_minor=69900)
        pay.seed_payment(order_id="ORD-4001", paid_minor=69900)
        res_inv = inv.reserve(business_operation_id="orig-4001", tenant_id="t1", sku_id="SKU-KB", quantity=1)
        f_order = ful.create_fulfillment(
            tenant_id="t1",
            order_id="ORD-4001",
            merchant_reference="orig-ful-4001",
            shipping_address_ref="Beijing Chaoyang No.88",
            inventory_reservation_id=res_inv["reservation_id"],
        )

        # A. Valid cancel before shipping -> cancels fulfillment, refunds 69900, releases inventory
        p1 = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-4001",
            saga_type="order-cancellation",
            order_id="ORD-4001",
            input_payload={
                "fulfillment_id": f_order["fulfillment_id"],
                "expected_fulfillment_version": f_order["version"],
                "refund_amount_minor": 69900,
                "inventory_reservation_id": res_inv["reservation_id"],
            },
            estimated_refund_minor=69900,
        )
        coord.authorize_proposal(p1.proposal_id, approval_reference="APR-4001")
        done1 = coord.execute_saga(coord.create_saga(p1.proposal_id).saga_id)
        assert done1.execution_status is SagaStatus.COMPLETED
        assert len(pay.list_refunds(order_id="ORD-4001")) == 1
        assert pay.list_refunds(order_id="ORD-4001")[0]["amount_minor"] == 69900
        assert orders.get_order("ORD-4001")["status"] == "CANCELLED"  # type: ignore[index]

        # B. Ship-vs-Cancel Race: Order already SHIPPED -> atomic CAS rejects cancel, 0 refunds!
        orders.seed_order(order_id="ORD-4002", tenant_id="t1", paid_minor=40000)
        pay.seed_payment(order_id="ORD-4002", paid_minor=40000)
        f2 = ful.create_fulfillment(
            tenant_id="t1",
            order_id="ORD-4002",
            merchant_reference="orig-ful-4002",
            shipping_address_ref="Shenzhen Nanshan No.12",
        )
        ful.transition_status(f2["fulfillment_id"], FulfillmentStatus.SHIPPED, expected_version=1)

        p2 = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-4002",
            saga_type="order-cancellation",
            order_id="ORD-4002",
            input_payload={
                "fulfillment_id": f2["fulfillment_id"],
                "expected_fulfillment_version": 1,
                "refund_amount_minor": 40000,
            },
            estimated_refund_minor=40000,
        )
        coord.authorize_proposal(p2.proposal_id, approval_reference="APR-4002")
        done2 = coord.execute_saga(coord.create_saga(p2.proposal_id).saga_id)
        assert done2.steps[0].step_status is StepStatus.FAILED
        assert len(pay.list_refunds(order_id="ORD-4002")) == 0  # ZERO unauthorized refunds!
    finally:
        for svc in (inv, ful, pay, orders, store):
            svc.close()


# ---------------------------------------------------------------------------
# 4. Address CAS Conflict, PII Masking, Batch Sagas & REST API
# ---------------------------------------------------------------------------


def test_address_cas_conflict_batch_and_commerce_rest_api(tmp_path: Path) -> None:
    async def _run() -> None:
        inv, ful, pay, orders, store, coord = _setup_platform(tmp_path)
        try:
            inv.seed_stock(tenant_id="t1", sku_id="SKU-CAM", total_stock=2)
            orders.seed_order(
                order_id="ORD-5001", tenant_id="t1", shipping_address_ref="Shanghai Xuhui Road 10"
            )
            f1 = ful.create_fulfillment(
                tenant_id="t1",
                order_id="ORD-5001",
                merchant_reference="ful-5001",
                shipping_address_ref="Shanghai Xuhui Road 10",
            )

            # Agent 1 updates address using version=1 -> succeeds (version becomes 2)
            p_a1 = coord.create_proposal(
                tenant_id="t1",
                case_id="CASE-A1",
                saga_type="address-modification",
                order_id="ORD-5001",
                input_payload={
                    "fulfillment_id": f1["fulfillment_id"],
                    "expected_fulfillment_version": 1,
                    "new_address": "Hangzhou West Lake Ave 99",
                },
            )
            coord.authorize_proposal(p_a1.proposal_id, approval_reference="APR-A1")

            # Agent 2 concurrently proposes another address using stale version=1 -> CAS conflict!
            p_a2 = coord.create_proposal(
                tenant_id="t1",
                case_id="CASE-A2",
                saga_type="address-modification",
                order_id="ORD-5001",
                input_payload={
                    "fulfillment_id": f1["fulfillment_id"],
                    "expected_fulfillment_version": 1,
                    "new_address": "Guangzhou Tianhe Ave 77",
                },
            )
            coord.authorize_proposal(p_a2.proposal_id, approval_reference="APR-A2")

            # Run both via batch -> first succeeds, second fails CAS without rolling back first!
            batch_res = coord.execute_batch([p_a1.proposal_id, p_a2.proposal_id])
            assert batch_res[0]["status"] == "COMPLETED"
            assert batch_res[1]["status"] == "COMPENSATED"
            assert coord.metrics.cas_conflicts == 1
            assert orders.get_order("ORD-5001")["shipping_address_ref"] == "Hangzhou West Lake Ave 99"  # type: ignore[index]

            # Commerce Platform HTTP REST API with PII masking & tenant isolation
            with RunningCommercePlatformAPI(
                coordinator=coord, inventory=inv, fulfillment=ful, orders=orders
            ) as api:
                async with httpx.AsyncClient() as client:
                    r_ord = await client.get(
                        f"{api.base_url}/v1/commerce/orders/ORD-5001",
                        headers={"X-Nexus-Tenant": "t1"},
                    )
                    assert r_ord.status_code == 200
                    # PII address is redacted in API response!
                    assert "****" in r_ord.json()["shipping_address_ref"]
                    assert "West Lake" not in r_ord.json()["shipping_address_ref"]

                    r_sagas = await client.get(
                        f"{api.base_url}/v1/commerce/sagas",
                        headers={"X-Nexus-Tenant": "t1"},
                    )
                    assert r_sagas.status_code == 200
                    assert r_sagas.json()["count"] == 2

                    r_inv = await client.get(
                        f"{api.base_url}/v1/commerce/inventory/SKU-CAM",
                        headers={"X-Nexus-Tenant": "t1"},
                    )
                    assert r_inv.status_code == 200
                    assert r_inv.json()["available_stock"] == 2

                    # Cross-tenant blocked
                    r_x = await client.get(
                        f"{api.base_url}/v1/commerce/orders/ORD-5001",
                        headers={"X-Nexus-Tenant": "other-tenant"},
                    )
                    assert r_x.status_code == 404
        finally:
            for svc in (inv, ful, pay, orders, store):
                svc.close()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 5. Cross-Operation Conflict, Failure Decision Engine & Saga Crash Recovery (S7/S8)
# ---------------------------------------------------------------------------


def test_cross_operation_conflict_decision_engine_and_crash_fencing(tmp_path: Path) -> None:
    inv, ful, pay, orders, store, coord = _setup_platform(tmp_path)
    try:
        inv.seed_stock(tenant_id="t1", sku_id="SKU-CONFLICT", total_stock=5)
        orders.seed_order(order_id="ORD-6001", tenant_id="t1", paid_minor=29900)
        ful.inject_timeout_after_commit = True

        # Start exchange saga -> enters WAITING_FOR_RECONCILIATION (active!)
        p_ex = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-6001",
            saga_type="product-exchange",
            order_id="ORD-6001",
            input_payload={"target_sku_id": "SKU-CONFLICT", "quantity": 1},
        )
        coord.authorize_proposal(p_ex.proposal_id, approval_reference="APR-6001")
        saga_ex = coord.create_saga(p_ex.proposal_id)
        paused = coord.execute_saga(saga_ex.saga_id, owner_id="worker-a")
        assert paused.execution_status is SagaStatus.WAITING_FOR_RECONCILIATION
        assert paused.ownership_epoch == 1

        # Deterministic Failure Decision Engine selects RECONCILE_CURRENT_STEP (or MANUAL_REVIEW if opaque)
        assert (
            SagaFailureDecisionEngine.evaluate(paused, provider_supports_reconciliation=True)
            is SagaFailureDecision.RECONCILE_CURRENT_STEP
        )
        assert (
            SagaFailureDecisionEngine.evaluate(paused, provider_supports_reconciliation=False)
            is SagaFailureDecision.MANUAL_REVIEW_REQUIRED
        )

        # Cross-Operation Conflict Detector blocks concurrent order-cancellation on same active order!
        p_can = coord.create_proposal(
            tenant_id="t1",
            case_id="CASE-6001-CAN",
            saga_type="order-cancellation",
            order_id="ORD-6001",
            input_payload={"refund_amount_minor": 29900},
        )
        coord.authorize_proposal(p_can.proposal_id, approval_reference="APR-6001-CAN")
        with pytest.raises(SagaError, match="CROSS_OPERATION_CONFLICT"):
            coord.create_saga(p_can.proposal_id)

        # Simulated crash recovery: worker-b takes over (epoch=2), completes forward; stale worker-a (epoch=1) fenced out!
        resumed = coord.reconcile_and_resume(saga_ex.saga_id, owner_id="worker-b")
        assert resumed.execution_status is SagaStatus.COMPLETED
        assert resumed.ownership_epoch == 2
        assert (
            store.fenced_update_saga(
                saga_ex.saga_id,
                owner_id="worker-a",
                expected_epoch=1,
                status=SagaStatus.FAILED,
                event_type="STALE_OVERWRITE",
            )
            is False
        )
        # No duplicate inventory reservation or duplicate fulfillment after takeover!
        stock = inv.query_stock(tenant_id="t1", sku_id="SKU-CONFLICT")
        assert stock is not None and stock["available_stock"] == 4 and stock["allocated_stock"] == 1
        assert len(ful.list_for_order("ORD-6001")) == 1
    finally:
        for svc in (inv, ful, pay, orders, store):
            svc.close()
