"""P5.2.01 Business Operation Registry: strategy-based handlers for execute, reconcile, compensate."""

from dataclasses import dataclass
from typing import Any, Protocol

from .models import BusinessOperationDefinition, OperationType
from .services import (
    FulfillmentService,
    InventoryService,
    OrderService,
    PaymentLedgerService,
)


@dataclass(frozen=True, slots=True)
class OperationContext:
    saga_id: str
    step_key: str
    canonical_identity: str
    tenant_id: str
    order_id: str
    payload: dict[str, Any]
    prior_outputs: dict[str, dict[str, Any]]


class OperationHandler(Protocol):
    definition: BusinessOperationDefinition

    def execute(self, ctx: OperationContext) -> dict[str, Any]: ...
    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None: ...
    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None: ...


class _InventoryReserveHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.INVENTORY_RESERVE,
        operation_version="1.0",
        effect_classification="EXTERNAL_WRITE",
        compensation_operation=OperationType.INVENTORY_RELEASE,
    )

    def __init__(self, inv: InventoryService) -> None:
        self.inv = inv

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        return self.inv.reserve(
            business_operation_id=ctx.canonical_identity,
            tenant_id=ctx.tenant_id,
            sku_id=str(ctx.payload["target_sku_id"]),
            quantity=int(ctx.payload.get("quantity", 1)),
            warehouse_id=str(ctx.payload.get("warehouse_id", "WH-SH-01")),
        )

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        return self.inv.query_reservation(ctx.canonical_identity)

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        res_id = str(step_output.get("reservation_id", ""))
        if not res_id:
            return None
        return self.inv.release(res_id)


class _InventoryReleaseHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.INVENTORY_RELEASE,
        operation_version="1.0",
        effect_classification="EXTERNAL_WRITE",
    )

    def __init__(self, inv: InventoryService) -> None:
        self.inv = inv

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        res_id = str(ctx.payload.get("inventory_reservation_id", ""))
        if not res_id:
            return {"skipped": True, "reason": "NO_RESERVATION_TO_RELEASE"}
        return self.inv.release(res_id)

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        return None

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None


class _InventoryAllocateHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.INVENTORY_ALLOCATE,
        operation_version="1.0",
        effect_classification="EXTERNAL_WRITE",
    )

    def __init__(self, inv: InventoryService) -> None:
        self.inv = inv

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        res_out = ctx.prior_outputs.get("reserve_inventory", {})
        res_id = str(res_out.get("reservation_id", ctx.payload.get("inventory_reservation_id", "")))
        return self.inv.allocate(res_id)

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        return self.inv.query_reservation(ctx.canonical_identity)

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None  # Allocated stock cannot be blindly released as ordinary reservation


class _FulfillmentCreateHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.FULFILLMENT_CREATE,
        operation_version="1.0",
        effect_classification="EXTERNAL_WRITE",
        compensation_operation=OperationType.FULFILLMENT_CANCEL,
    )

    def __init__(self, ful: FulfillmentService) -> None:
        self.ful = ful

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        res_out = ctx.prior_outputs.get("reserve_inventory", {})
        return self.ful.create_fulfillment(
            tenant_id=ctx.tenant_id,
            order_id=ctx.order_id,
            merchant_reference=ctx.canonical_identity,
            shipping_address_ref=str(ctx.payload.get("shipping_address_ref", "Shanghai Pudong No.100")),
            exchange_id=str(ctx.payload.get("exchange_id", f"ex-{ctx.saga_id}")),
            inventory_reservation_id=str(res_out.get("reservation_id", "")),
        )

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        return self.ful.query_by_merchant_ref(ctx.canonical_identity)

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        fid = str(step_output.get("fulfillment_id", ""))
        ver = int(step_output.get("version", 1))
        if not fid:
            return None
        return self.ful.cancel_fulfillment(fid, expected_version=ver)


class _FulfillmentCancelHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.FULFILLMENT_CANCEL,
        operation_version="1.0",
        effect_classification="EXTERNAL_WRITE",
    )

    def __init__(self, ful: FulfillmentService) -> None:
        self.ful = ful

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        fid = str(ctx.payload.get("fulfillment_id", ""))
        if not fid:
            return {"skipped": True, "reason": "NO_FULFILLMENT"}
        ver = int(ctx.payload.get("expected_fulfillment_version", 1))
        return self.ful.cancel_fulfillment(fid, expected_version=ver)

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        fid = str(ctx.payload.get("fulfillment_id", ""))
        return self.ful.get_fulfillment(fid) if fid else None

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None


class _RefundHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.REFUND,
        operation_version="1.0",
        effect_classification="MONEY_WRITE",
    )

    def __init__(self, pay: PaymentLedgerService) -> None:
        self.pay = pay

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        amount = int(ctx.payload.get("refund_amount_minor", 0))
        if amount <= 0:
            return {"skipped": True, "reason": "UNPAID_OR_ZERO_REFUND"}
        return self.pay.refund(
            idempotency_key=f"idem-{ctx.canonical_identity}",
            order_id=ctx.order_id,
            amount_minor=amount,
            currency=str(ctx.payload.get("currency", "CNY")),
        )

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        return self.pay.query_by_idempotency_key(f"idem-{ctx.canonical_identity}")

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None  # Payment refund is a pivot transaction — cannot be auto-reversed!


class _AddressUpdateHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.ADDRESS_UPDATE,
        operation_version="1.0",
        effect_classification="EXTERNAL_WRITE",
    )

    def __init__(self, ful: FulfillmentService, orders: OrderService) -> None:
        self.ful = ful
        self.orders = orders

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        fid = str(ctx.payload["fulfillment_id"])
        new_addr = str(ctx.payload["new_address"])
        ver = int(ctx.payload["expected_fulfillment_version"])
        updated = self.ful.update_address(fid, new_address_ref=new_addr, expected_version=ver)
        self.orders.sync_address(ctx.order_id, new_address_ref=new_addr)
        return {"fulfillment_id": fid, "version": updated["version"], "synced": True}

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        fid = str(ctx.payload.get("fulfillment_id", ""))
        cur = self.ful.get_fulfillment(fid) if fid else None
        if cur is not None and cur["shipping_address_ref"] == ctx.payload.get("new_address"):
            self.orders.sync_address(ctx.order_id, new_address_ref=str(cur["shipping_address_ref"]))
            return {"fulfillment_id": fid, "version": cur["version"], "synced": True}
        return None

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None


class _OrderCancelFinalizeHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.ORDER_CANCEL,
        operation_version="1.0",
        effect_classification="LOCAL_WRITE",
    )

    def __init__(self, orders: OrderService) -> None:
        self.orders = orders

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        refund_out = ctx.prior_outputs.get("execute_refund", {})
        refunded = int(refund_out.get("amount_minor", 0))
        return self.orders.finalize_cancel(ctx.order_id, refunded_minor=refunded)

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        order = self.orders.get_order(ctx.order_id)
        return order if order and order["status"] == "CANCELLED" else None

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None


class _ExchangeFinalizeHandler:
    definition = BusinessOperationDefinition(
        operation_type=OperationType.EXCHANGE_FINALIZE,
        operation_version="1.0",
        effect_classification="LOCAL_WRITE",
    )

    def __init__(self, orders: OrderService) -> None:
        self.orders = orders

    def execute(self, ctx: OperationContext) -> dict[str, Any]:
        ful_out = ctx.prior_outputs.get("create_fulfillment", {})
        return self.orders.finalize_exchange(
            exchange_id=str(ctx.payload.get("exchange_id", f"ex-{ctx.saga_id}")),
            order_id=ctx.order_id,
            target_sku_id=str(ctx.payload["target_sku_id"]),
            fulfillment_id=str(ful_out.get("fulfillment_id", "")),
        )

    def reconcile(self, ctx: OperationContext) -> dict[str, Any] | None:
        order = self.orders.get_order(ctx.order_id)
        return order if order and order["status"] == "EXCHANGED" else None

    def compensate(self, ctx: OperationContext, step_output: dict[str, Any]) -> dict[str, Any] | None:
        return None


class BusinessOperationRegistry:
    """Strategy registry for all Nexus Commerce business operations."""

    def __init__(self) -> None:
        self._handlers: dict[OperationType, OperationHandler] = {}

    def register(self, handler: OperationHandler) -> None:
        self._handlers[handler.definition.operation_type] = handler

    def get(self, op_type: OperationType) -> OperationHandler:
        handler = self._handlers.get(op_type)
        if handler is None:
            raise KeyError(f"Unregistered business operation: {op_type.value}")
        return handler

    def list_definitions(self) -> list[BusinessOperationDefinition]:
        return [h.definition for h in self._handlers.values()]

    @classmethod
    def default_commerce(
        cls,
        *,
        inventory: InventoryService,
        fulfillment: FulfillmentService,
        payment: PaymentLedgerService,
        orders: OrderService,
    ) -> "BusinessOperationRegistry":
        reg = cls()
        reg.register(_InventoryReserveHandler(inventory))
        reg.register(_InventoryReleaseHandler(inventory))
        reg.register(_InventoryAllocateHandler(inventory))
        reg.register(_FulfillmentCreateHandler(fulfillment))
        reg.register(_FulfillmentCancelHandler(fulfillment))
        reg.register(_RefundHandler(payment))
        reg.register(_AddressUpdateHandler(fulfillment, orders))
        reg.register(_OrderCancelFinalizeHandler(orders))
        reg.register(_ExchangeFinalizeHandler(orders))
        return reg
