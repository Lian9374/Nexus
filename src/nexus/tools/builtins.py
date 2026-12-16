"""Bounded built-ins and read-only synthetic commerce tools."""

import ast
import operator
import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, DecimalException, localcontext
from pathlib import Path

from nexus.core.tools import EffectClass, ToolDefinition, ToolExecutionContext, ToolStatus
from nexus.core.wire import JsonValue

from .registry import ToolRegistry
from .types import ExecutionPolicy, SyncTool, ToolFault, ToolOutcome

_BINARY: dict[type[ast.operator], Callable[[Decimal, Decimal], Decimal]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_NUMBER = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,2})?\Z")


def _calculate(expr: str) -> str:
    if len(expr) > 128 or not expr.isascii():
        raise ToolFault("CALCULATOR_EXPRESSION_DENIED", ToolStatus.INVALID_ARGUMENTS)

    def visit(node: ast.AST, depth: int = 0) -> Decimal:
        if depth > 12:
            raise ToolFault("CALCULATOR_EXPRESSION_DENIED", ToolStatus.INVALID_ARGUMENTS)
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            token = ast.get_source_segment(expr, node)
            if token is not None and _NUMBER.fullmatch(token):
                return Decimal(token)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            result = visit(node.operand, depth + 1)
            return result if isinstance(node.op, ast.UAdd) else -result
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            return _BINARY[type(node.op)](visit(node.left, depth + 1), visit(node.right, depth + 1))
        raise ToolFault("CALCULATOR_EXPRESSION_DENIED", ToolStatus.INVALID_ARGUMENTS)

    try:
        with localcontext() as ctx:
            ctx.prec = 34
            ctx.Emax = 99
            ctx.Emin = -99
            result = visit(ast.parse(expr, mode="eval").body)
            return str(result)
    except (SyntaxError, DecimalException, ValueError):
        raise ToolFault("CALCULATOR_EXPRESSION_DENIED", ToolStatus.INVALID_ARGUMENTS) from None


class WorkspaceResources:
    """Take a bounded snapshot of authorized test resources before exposing tools."""

    def __init__(self, root: Path, allowed: tuple[str, ...], *, file_limit: int = 32_768) -> None:
        if len(allowed) > 32 or not 1 <= file_limit <= 65_536:
            raise ValueError("Invalid resource policy")
        base = root.resolve(strict=True)
        self._resources: dict[str, str] = {}
        for entry in allowed:
            candidate = (base / entry).resolve(strict=True)
            if not candidate.is_relative_to(base) or not candidate.is_file():
                raise ToolFault("WORKSPACE_PATH_DENIED", ToolStatus.DENIED)
            with candidate.open("rb") as stream:
                data = stream.read(file_limit + 1)
            if len(data) > file_limit:
                raise ToolFault("WORKSPACE_FILE_LIMIT", ToolStatus.DENIED)
            self._resources[entry] = data.decode("utf-8")

    def read(self, arguments: dict[str, JsonValue], context: ToolExecutionContext) -> ToolOutcome:
        path = _string(arguments, "path")
        if path not in self._resources:
            raise ToolFault("WORKSPACE_PATH_DENIED", ToolStatus.DENIED)
        return ToolOutcome({"path": path, "text": self._resources[path]})

    def search(self, arguments: dict[str, JsonValue], context: ToolExecutionContext) -> ToolOutcome:
        query = _string(arguments, "text").casefold()
        hits: list[JsonValue] = []
        for path, text in self._resources.items():
            for index, line in enumerate(text.splitlines(), 1):
                if query in line.casefold():
                    hits.append({"path": path, "line": index, "preview": line[:240]})
                    if len(hits) == 20:
                        return ToolOutcome({"hits": hits, "limited": True})
        return ToolOutcome({"hits": hits, "limited": False})


def _string(arguments: dict[str, JsonValue], name: str) -> str:
    value = arguments.get(name)
    if not isinstance(value, str):
        raise ToolFault("TOOL_INPUT_SCHEMA", ToolStatus.INVALID_ARGUMENTS)
    return value


def _order(arguments: dict[str, JsonValue]) -> None:
    if arguments.get("order_id") != "ORD-1024":
        raise ToolFault("FIXTURE_ORDER_NOT_FOUND")


def calculator(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
    return ToolOutcome({"value": _calculate(_string(args, "expression"))})


def current_time(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
    return ToolOutcome({"timestamp": datetime.now(UTC).isoformat(), "timezone": "UTC"})


def query_order(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
    _order(args)
    return ToolOutcome(
        {
            "order_id": "ORD-1024",
            "currency": "CNY",
            "order_total_minor": 69_900,
            "items": [
                {"sku": "headphones", "price_minor": 29_900, "quantity": 1},
                {"sku": "other", "price_minor": 40_000, "quantity": 1},
            ],
        }
    )


def get_return_policy(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
    _order(args)
    return ToolOutcome({"revision": "synthetic-v1", "condition": "warehouse_receipt_accepted"})


def query_warehouse_receipt(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
    _order(args)
    return ToolOutcome({"order_id": "ORD-1024", "sku": "headphones", "status": "ACCEPTED"})


def calculate_refund(args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
    _order(args)
    if args.get("sku") != "headphones":
        raise ToolFault("FIXTURE_ITEM_NOT_RETURNED")
    # Synthetic service supplies both accepted quantity and the price; arguments do not supply money.
    price_minor, accepted_quantity = 29_900, 1
    return ToolOutcome(
        {
            "order_id": "ORD-1024",
            "sku": "headphones",
            "currency": "CNY",
            "eligible_refund_minor": price_minor * accepted_quantity,
            "executed_refund": False,
        }
    )


def definition(
    name: str,
    description: str,
    properties: dict[str, JsonValue],
    *,
    effect: EffectClass = EffectClass.READ_ONLY,
    timeout: float = 1.5,
) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=description,
        tool_version="1",
        effect=effect,
        permission_ref="trusted-grant",
        timeout_seconds=timeout,
        input_schema={
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    )


def install_builtins(registry: ToolRegistry, workspace: WorkspaceResources | None = None) -> None:
    order: JsonValue = {"type": "string", "maxLength": 32}
    text: JsonValue = {"type": "string", "minLength": 1, "maxLength": 128}
    registry.register(
        definition("calculator", "Evaluate bounded decimal arithmetic.", {"expression": text}),
        SyncTool(calculator),
    )
    registry.register(
        definition("get_current_time", "Read the current UTC time.", {}), SyncTool(current_time)
    )
    if workspace:
        registry.register(
            definition(
                "read_workspace_resource", "Read an authorized test resource.", {"path": text}
            ),
            SyncTool(workspace.read),
        )
        registry.register(
            definition(
                "search_workspace_resource",
                "Find text in authorized test resources.",
                {"text": text},
            ),
            SyncTool(workspace.search),
        )
    policy = ExecutionPolicy(domain="synthetic-commerce")
    for name, desc, execute in (
        ("query_order", "Read synthetic order lines.", query_order),
        ("get_return_policy", "Read synthetic return eligibility policy.", get_return_policy),
        (
            "query_warehouse_receipt",
            "Read synthetic warehouse acceptance.",
            query_warehouse_receipt,
        ),
        (
            "calculate_refund",
            "Calculate eligible refund in CNY minor units without moving funds.",
            calculate_refund,
        ),
    ):
        properties = {"order_id": order}
        if name == "calculate_refund":
            properties["sku"] = {"type": "string", "enum": ["headphones"]}
        registry.register(definition(name, desc, properties), SyncTool(execute), policy=policy)
