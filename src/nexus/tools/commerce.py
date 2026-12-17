"""Register the Commerce service-account read tools at fixed HTTP destinations."""

import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import urlsplit

from pydantic import SecretStr

from nexus.core.tools import EffectClass, ToolDefinition, ToolExecutionContext, ToolStatus
from nexus.core.wire import JsonValue
from nexus.tools.adapters import HttpPolicy, HTTPTool
from nexus.tools.builtins import install_builtins
from nexus.tools.registry import ToolRegistry
from nexus.tools.types import AsyncTool, ExecutionPolicy, ToolFault, ToolOutcome

TOOL_FIELDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "query_order": (("order_id",), ()),
    "list_customer_orders": ((), ()),
    "query_order_items": (("order_id",), ()),
    "query_return_request": ((), ("order_id", "return_id")),
    "query_warehouse_receipt": ((), ("order_id", "sku", "receipt_id")),
    "get_return_policy": (("order_id",), ("sku",)),
    "calculate_refund": (("order_id",), ("sku", "return_id", "quantity")),
    "query_refund_history": (("order_id",), ()),
    "query_approval_status": (("approval_id",), ()),
}
ERROR_CODES = frozenset(
    {
        "ACCESS_DENIED",
        "ORDER_NOT_FOUND",
        "RETURN_NOT_FOUND",
        "RECEIPT_NOT_FOUND",
        "ITEM_NOT_FOUND",
        "INVALID_REQUEST",
        "APPROVAL_NOT_FOUND",
        "INVALID_RETURN_QUANTITY",
        "POLICY_EVIDENCE_MISSING",
        "RETURN_ITEM_MISMATCH",
    }
)


def scoped(tool: HTTPTool, actor: str, tenant: str) -> AsyncTool:
    async def execute(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
        if (ctx.actor_ref, ctx.tenant_ref) != (actor, tenant):
            raise ToolFault("ACCESS_DENIED", ToolStatus.DENIED)
        return await tool.execute(args, ctx)

    return AsyncTool(execute)


@asynccontextmanager
async def commerce_registry(origin: str, actor: str, tenant: str) -> AsyncIterator[ToolRegistry]:
    service = urlsplit(origin)
    if service.path not in {"", "/"} or service.query or service.fragment:
        raise ValueError("Commerce configuration must be an origin")
    token = os.environ.get("NEXUS_COMMERCE_TOKEN")
    if not token:
        raise ValueError("NEXUS_COMMERCE_TOKEN is required for Commerce")
    origin = f"{service.scheme}://{service.netloc}"
    local = service.hostname == "127.0.0.1"
    pinned = os.environ.get("NEXUS_COMMERCE_PINNED_IP", "127.0.0.1" if local else "")
    registry = ToolRegistry()
    install_builtins(registry)
    async with AsyncExitStack() as stack:
        for name, (required, optional) in TOOL_FIELDS.items():
            fields = required + optional
            props: dict[str, JsonValue] = {
                key: {"type": "integer", "minimum": 1, "maximum": 100000}
                if key == "quantity"
                else {"type": "string", "minLength": 1, "maxLength": 80}
                for key in fields
            }
            schema: dict[str, JsonValue] = {
                "type": "object",
                "properties": props,
                "required": list(required),
                "additionalProperties": False,
            }
            if name == "query_return_request":
                schema["anyOf"] = [{"required": ["return_id"]}, {"required": ["order_id"]}]
            if name == "query_warehouse_receipt":
                schema["anyOf"] = [{"required": ["receipt_id"]}, {"required": ["order_id"]}]
            tool = await stack.enter_async_context(
                HTTPTool(
                    HttpPolicy(
                        f"{origin}/api/v1/tools/{name}",
                        pinned,
                        frozenset({origin}),
                        query_keys=fields,
                        allow_test_loopback=local,
                        allow_test_loopback_credentials=local,
                        send_trace_context=True,
                        error_codes=ERROR_CODES,
                    ),
                    effect=EffectClass.READ_ONLY,
                    credential=SecretStr(token),
                )
            )
            registry.register(
                ToolDefinition(
                    name=name,
                    description=name.replace("_", " "),
                    input_schema=schema,
                    tool_version="commerce-1",
                    effect=EffectClass.READ_ONLY,
                    permission_ref="commerce-read",
                    timeout_seconds=6,
                ),
                scoped(tool, actor, tenant),
                policy=ExecutionPolicy(domain="commerce"),
                replace=True,
            )
        yield registry
