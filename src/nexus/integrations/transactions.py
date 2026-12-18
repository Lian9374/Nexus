"""Scoped Commerce transaction tools and dispatcher middleware."""

import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import urlsplit

from pydantic import SecretStr

from nexus.core.messages import Message
from nexus.core.state import Run, Session
from nexus.core.tools import (
    EffectCertainty,
    EffectClass,
    ToolDefinition,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from nexus.core.wire import JsonObject, JsonValue
from nexus.runtime.policy import Completion, Decision, Reason
from nexus.tools.adapters import HttpPolicy, HTTPTool
from nexus.tools.commerce import scoped
from nexus.tools.middleware import ExecutionFrame, ToolHooks
from nexus.tools.registry import ToolRegistry
from nexus.tools.types import ExecutionPolicy, ToolFault, ToolOutcome

WRITE_FIELDS = {
    "create_refund_proposal": ("orderId", "sku"),
    "create_refund_intent": ("proposal_id",),
    "execute_refund": ("intent_id",),
    "refund_order_item": ("order_id", "item_id"),
    "refund_return_line": ("return_line_id",),
    "process_approved_refund": ("proposal_id",),
}
READ_FIELDS = {
    "query_refund_proposal": ("proposal_id",),
    "query_refund_intent": ("intent_id",),
    "query_refund_status": ("intent_id",),
    "query_transaction_effect": ("effect_id",),
    "query_recovery_status": ("effect_id",),
    "query_transaction_evidence": ("effect_id",),
    "query_manual_review_status": ("effect_id",),
}
RECONCILE_FIELDS = {
    "reconcile_transaction": ("effect_id",),
}
TOOL_NAMES = frozenset(WRITE_FIELDS.keys() | READ_FIELDS.keys() | RECONCILE_FIELDS.keys())
PLAN_WRITES = frozenset(WRITE_FIELDS.keys() - {"execute_refund"})


class TransactionVerifier:
    def __init__(self, intent_ref: str) -> None:
        self.intent_ref = intent_ref

    def evaluate(
        self,
        session: Session,
        run: Run,
        message: Message,
        results: tuple[ToolResult, ...],
    ) -> Completion:
        for row in results:
            if (
                row.tool_name == "execute_refund"
                and row.intent_ref == self.intent_ref
                and row.status is ToolStatus.SUCCESS
                and row.certainty is EffectCertainty.CONFIRMED
                and row.external_transaction_id
                and row.evidence_ref
            ):
                return Completion(
                    Decision.COMPLETE,
                    Reason.TASK_COMPLETED,
                    (row.evidence_ref, row.external_transaction_id),
                )
        return Completion(
            Decision.UNVERIFIED, Reason.MODEL_FINAL_RESPONSE, missing=("confirmed_refund_receipt",)
        )


class TransactionMiddleware(ToolHooks):
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def before(self, frame: ExecutionFrame) -> JsonObject | None:
        tool = self.registry.get(frame.tool)
        if tool.definition.effect is EffectClass.READ_ONLY:
            return None
        if frame.tool not in WRITE_FIELDS or frame.version != "transaction-1":
            raise ToolFault("TRANSACTION_ROUTE_REQUIRED", ToolStatus.DENIED)
        if frame.tool == "execute_refund" and (
            frame.context.intent_ref is None
            or frame.arguments.get("intent_id") != frame.context.intent_ref
        ):
            raise ToolFault("TRUSTED_INTENT_REQUIRED", ToolStatus.DENIED)
        return None


async def verify_transaction(value: JsonValue, ctx: ToolExecutionContext) -> ToolOutcome:
    if not isinstance(value, dict):
        raise ToolFault("INVALID_TRANSACTION_RECEIPT")
    status = value.get("status")
    effect = value.get("effect_id")
    if value.get("intent_id") != ctx.intent_ref or value.get("retry_allowed") is not False:
        raise ToolFault("INVALID_TRANSACTION_RECEIPT")
    if status == "REJECTED" and value.get("external_effect_certainty") == "NOT_ATTEMPTED":
        return ToolOutcome(value, evidence_ref=ctx.intent_ref)
    if not isinstance(effect, str) or not effect.startswith("effect-"):
        raise ToolFault("INVALID_TRANSACTION_RECEIPT")
    certainty = value.get("external_effect_certainty")
    if status == "PREPARED" and certainty == "NOT_ATTEMPTED":
        return ToolOutcome(value, evidence_ref=effect)
    if status in {"UNKNOWN", "EXECUTING", "RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"} and certainty in {
        "UNKNOWN",
        "NOT_FOUND",
        "PROVIDER_PENDING",
        "CONFLICT",
    }:
        return ToolOutcome(value, EffectCertainty.UNKNOWN, effect)
    external = value.get("external_refund_id")
    if (
        status in {"EXTERNAL_CONFIRMED", "FINALIZING", "FINALIZATION_PENDING"}
        and certainty == "EFFECT_CONFIRMED"
        and isinstance(external, str)
    ):
        return ToolOutcome(value, EffectCertainty.UNKNOWN, effect, external)
    if status in {"FAILED", "NO_EFFECT_CONFIRMED"} and certainty == "NO_EFFECT_CONFIRMED":
        return ToolOutcome(value, evidence_ref=effect)
    amount = value.get("amount_minor")
    local_state = value.get("local_finalization_state")
    if (
        status == "COMMITTED"
        and certainty == "EFFECT_CONFIRMED"
        and (local_state is None or local_state == "COMPLETED")
        and isinstance(external, str)
        and type(amount) is int
        and amount > 0
        and isinstance(value.get("currency"), str)
    ):
        return ToolOutcome(value, EffectCertainty.CONFIRMED, effect, external)
    raise ToolFault("INVALID_TRANSACTION_RECEIPT")


async def verify_reconciliation(value: JsonValue, ctx: ToolExecutionContext) -> ToolOutcome:
    if not isinstance(value, dict):
        raise ToolFault("INVALID_RECONCILIATION_RECEIPT")
    effect = value.get("effect_id")
    status = value.get("business_status")
    certainty = value.get("external_effect_certainty")
    if not isinstance(effect, str) or not effect.startswith("effect-"):
        raise ToolFault("INVALID_RECONCILIATION_RECEIPT")
    if status == "COMMITTED" and certainty == "EFFECT_CONFIRMED":
        external = value.get("external_refund_id")
        if isinstance(external, str):
            return ToolOutcome(value, EffectCertainty.CONFIRMED, effect, external)
    if status in {"NO_EFFECT_CONFIRMED", "FAILED"} and certainty == "NO_EFFECT_CONFIRMED":
        return ToolOutcome(value, EffectCertainty.NONE, effect)
    return ToolOutcome(value, EffectCertainty.UNKNOWN, effect)


async def verify_cross_tool_refund(value: JsonValue, ctx: ToolExecutionContext) -> ToolOutcome:
    if not isinstance(value, dict):
        raise ToolFault("INVALID_TRANSACTION_RECEIPT")
    res_type = value.get("resolution_type")
    if not isinstance(res_type, str):
        raise ToolFault("INVALID_TRANSACTION_RECEIPT")
    effect = value.get("effect_id")
    ev_ref = effect if isinstance(effect, str) and effect.startswith("effect-") else res_type
    status = value.get("business_status") or value.get("status")
    certainty = value.get("external_effect_certainty")
    external = value.get("external_refund_id")
    if status == "COMMITTED" and certainty == "EFFECT_CONFIRMED" and isinstance(external, str):
        return ToolOutcome(value, EffectCertainty.CONFIRMED, ev_ref, external)
    if res_type in {"INTENT_CONFLICT", "AMBIGUOUS_RESOURCE", "APPROVAL_REQUIRED", "INVALID_OPERATION"}:
        return ToolOutcome(value, EffectCertainty.NONE, ev_ref)
    if status in {"NO_EFFECT_CONFIRMED", "FAILED"} and certainty == "NO_EFFECT_CONFIRMED":
        return ToolOutcome(value, EffectCertainty.NONE, ev_ref)
    return ToolOutcome(value, EffectCertainty.UNKNOWN, ev_ref)


async def verify_record(value: JsonValue, ctx: ToolExecutionContext) -> ToolOutcome:
    reference = value.get("id") if isinstance(value, dict) else None
    if not isinstance(reference, str):
        raise ToolFault("INVALID_TRANSACTION_RECORD")
    return ToolOutcome(value, evidence_ref=reference)


@asynccontextmanager
async def transaction_tools(
    registry: ToolRegistry,
    origin: str,
    actor: str,
    tenant: str,
    *,
    cases: bool = False,
) -> AsyncIterator[None]:
    token = os.environ.get("NEXUS_TRANSACTION_AGENT_TOKEN")
    if not token:
        raise ValueError("NEXUS_TRANSACTION_AGENT_TOKEN is required for transaction tools")
    target = urlsplit(origin)
    if target.path not in {"", "/"} or target.query or target.fragment or target.username:
        raise ValueError("Transaction configuration must be a fixed Commerce origin")
    origin = f"{target.scheme}://{target.netloc}"
    local = target.hostname == "127.0.0.1"
    pin = os.environ.get("NEXUS_COMMERCE_PINNED_IP", "127.0.0.1" if local else "")
    async with AsyncExitStack() as stack:
        for name, fields in (READ_FIELDS | WRITE_FIELDS | RECONCILE_FIELDS).items():
            writable = name in WRITE_FIELDS
            reconciling = name in RECONCILE_FIELDS
            post = writable or reconciling
            effect = EffectClass.WRITE if writable else EffectClass.READ_ONLY
            endpoint = f"{origin}/api/v1/transaction-tools/{name}"
            if cases and name == "create_refund_proposal":
                endpoint = f"{origin}/api/v1/cases"
            tool = await stack.enter_async_context(
                HTTPTool(
                    HttpPolicy(
                        endpoint,
                        pin,
                        frozenset({origin}),
                        method="POST" if post else "GET",
                        body_keys=fields if post else (),
                        query_keys=() if post else fields,
                        allow_test_loopback=local,
                        allow_test_loopback_credentials=local,
                        send_trace_context=True,
                        send_session_context=(cases and name == "create_refund_proposal")
                        or name in {"refund_order_item", "refund_return_line", "process_approved_refund"},
                        read_timeout=8,
                        error_codes=frozenset(
                            {
                                "ACCESS_DENIED",
                                "CASE_ORDER_EFFECT_ACTIVE",
                                "CASE_PROPOSAL_CHANGED",
                                "ORDER_NOT_FOUND",
                                "ITEM_NOT_FOUND",
                                "WAREHOUSE_NOT_ACCEPTED",
                                "APPROVAL_REQUIRED",
                                "EFFECT_NOT_FOUND",
                            }
                        ),
                    ),
                    effect=effect,
                    credential=SecretStr(token),
                    verify_receipt=verify_transaction
                    if name == "execute_refund"
                    else verify_cross_tool_refund
                    if name in {"refund_order_item", "refund_return_line", "process_approved_refund"}
                    else verify_reconciliation
                    if reconciling
                    else verify_record
                    if writable
                    else None,
                )
            )
            registry.register(
                ToolDefinition(
                    name=name,
                    description={
                        "create_refund_proposal": "Prepare a pending proposal for an explicitly requested refund. Does not approve or pay.",
                        "create_refund_intent": "Register the stable intent for an already approved proposal. Does not pay.",
                        "execute_refund": "Execute the exact intent bound to this run. Requires independent approval. Never retry unknown effects.",
                        "refund_order_item": "Resolve and execute an authorized refund by order and item through canonical business identity.",
                        "refund_return_line": "Resolve and execute an authorized refund by return line ID through canonical business identity.",
                        "process_approved_refund": "Execute an already approved refund proposal through the unified Transaction Coordinator.",
                        "reconcile_transaction": "Request controlled capability-aware reconciliation for an existing transaction effect.",
                        "query_refund_proposal": "Read a proposal and its approval reference by proposal ID.",
                        "query_refund_intent": "Read a business intent and its current authorization status by intent ID.",
                        "query_refund_status": "Read ledger effects and known payment status for an intent.",
                        "query_transaction_effect": "Read an effect and its evidence by effect ID.",
                        "query_recovery_status": "Read recovery status, jobs, evidence, and manual review state for an effect.",
                        "query_transaction_evidence": "Read persisted external reconciliation evidence for an effect.",
                        "query_manual_review_status": "Read manual review handoff status for an effect.",
                    }[name],
                    input_schema={
                        "type": "object",
                        "properties": {
                            k: {"type": "string", "minLength": 1, "maxLength": 80} for k in fields
                        },
                        "required": list(fields),
                        "additionalProperties": False,
                    },
                    tool_version="transaction-1",
                    permission_ref="transaction-sandbox",
                    effect=effect,
                    timeout_seconds=10,
                ),
                scoped(tool, actor, tenant),
                policy=ExecutionPolicy(
                    domain="transaction", trusted_intent_required=name == "execute_refund"
                ),
            )
        yield
