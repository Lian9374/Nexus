"""Real runnable JSON-RPC 2.0 MCP Servers (Commerce & Knowledge) over stdio & Streamable HTTP."""

import argparse
import json
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from uuid import uuid4

from .models import MCP_PROTOCOL_VERSION

type ToolFn = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class MCPServerSpec:
    name: str
    version: str
    tools: dict[str, tuple[dict[str, Any], ToolFn]] = field(default_factory=dict)
    resources: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)
    prompts: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)

    def handle_jsonrpc(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        req_id = msg.get("id")
        method = str(msg.get("method", ""))
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        # Notifications have no id -> no JSON-RPC response body
        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                result: dict[str, Any] = {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {
                        "tools": {"listChanged": True},
                        "resources": {"subscribe": False},
                        "prompts": {},
                    },
                    "serverInfo": {"name": self.name, "version": self.version},
                }
            elif method == "tools/list":
                result = {"tools": [meta for meta, _ in self.tools.values()]}
            elif method == "tools/call":
                tool_name = str(params.get("name", ""))
                args = params.get("arguments") or {}
                if tool_name not in self.tools:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
                    }
                _, fn = self.tools[tool_name]
                data = fn(args if isinstance(args, dict) else {})
                result = {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                    "structuredContent": data,
                    "isError": False,
                }
            elif method == "resources/list":
                result = {"resources": [meta for meta, _ in self.resources.values()]}
            elif method == "resources/read":
                uri = str(params.get("uri", ""))
                if uri not in self.resources:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": f"Unknown resource: {uri}"},
                    }
                meta, text = self.resources[uri]
                result = {
                    "contents": [
                        {"uri": uri, "mimeType": meta.get("mimeType", "text/plain"), "text": text}
                    ]
                }
            elif method == "prompts/list":
                result = {"prompts": [meta for meta, _ in self.prompts.values()]}
            elif method == "prompts/get":
                pname = str(params.get("name", ""))
                if pname not in self.prompts:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": f"Unknown prompt: {pname}"},
                    }
                meta, template = self.prompts[pname]
                result = {
                    "description": meta.get("description", ""),
                    "messages": [{"role": "user", "content": {"type": "text", "text": template}}],
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }


def build_commerce_mcp_server() -> MCPServerSpec:
    """Server A: Nexus Commerce MCP Server (synthetic ORD-1024 fixture backed)."""
    orders: dict[str, dict[str, Any]] = {
        "ORD-1024": {
            "order_id": "ORD-1024",
            "status": "DELIVERED",
            "currency": "CNY",
            "total_minor": 69900,
            "items": [
                {
                    "item_id": "ITEM-001",
                    "sku": "SKU-HEADPHONES",
                    "name": "Wireless Headphones",
                    "unit_price_minor": 29900,
                    "quantity": 1,
                    "return_line_id": "RL-1024-1",
                    "return_status": "WAREHOUSE_ACCEPTED",
                },
                {
                    "item_id": "ITEM-002",
                    "sku": "SKU-KEYBOARD",
                    "name": "Mechanical Keyboard",
                    "unit_price_minor": 40000,
                    "quantity": 1,
                    "return_line_id": "RL-1024-2",
                    "return_status": "NONE",
                },
            ],
        }
    }

    def query_order(args: dict[str, Any]) -> dict[str, Any]:
        oid = str(args.get("order_id", "")).strip()
        if oid not in orders:
            raise ValueError(f"ORDER_NOT_FOUND: {oid}")
        return orders[oid]

    def query_order_items(args: dict[str, Any]) -> dict[str, Any]:
        oid = str(args.get("order_id", "")).strip()
        if oid not in orders:
            raise ValueError(f"ORDER_NOT_FOUND: {oid}")
        return {"order_id": oid, "items": orders[oid]["items"]}

    def calculate_refund(args: dict[str, Any]) -> dict[str, Any]:
        oid = str(args.get("order_id", "")).strip()
        sku = str(args.get("sku", "SKU-HEADPHONES")).strip()
        if oid not in orders:
            raise ValueError(f"ORDER_NOT_FOUND: {oid}")
        for item in orders[oid]["items"]:
            if item["sku"] == sku:
                return {
                    "order_id": oid,
                    "sku": sku,
                    "eligible": item["return_status"] == "WAREHOUSE_ACCEPTED",
                    "refundable_minor": item["unit_price_minor"]
                    if item["return_status"] == "WAREHOUSE_ACCEPTED"
                    else 0,
                    "currency": "CNY",
                    "policy_version": "2026-v1",
                }
        raise ValueError(f"ITEM_NOT_FOUND: {sku}")

    def query_refund_status(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "order_id": str(args.get("order_id", "ORD-1024")),
            "status": "NO_CONFIRMED_REFUND",
            "refunded_minor": 0,
        }

    def query_transaction_effect(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "effect_id": str(args.get("effect_id", "")),
            "execution_state": "UNKNOWN",
            "external_effect_certainty": "UNKNOWN",
        }

    def refund_return_line(args: dict[str, Any]) -> dict[str, Any]:
        return {
            "order_id": str(args.get("order_id", "")),
            "return_line_id": str(args.get("return_line_id", "")),
            "status": "PREPARED",
        }

    return MCPServerSpec(
        name="nexus-commerce-mcp",
        version="1.0.0",
        tools={
            "query_order": (
                {
                    "name": "query_order",
                    "description": "Query verified order details by order_id.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                query_order,
            ),
            "query_order_items": (
                {
                    "name": "query_order_items",
                    "description": "Query items belonging to an order.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                query_order_items,
            ),
            "calculate_refund": (
                {
                    "name": "calculate_refund",
                    "description": "Deterministically calculate eligible refund amount for an order item.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "order_id": {"type": "string"},
                            "sku": {"type": "string"},
                        },
                        "required": ["order_id"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                calculate_refund,
            ),
            "query_refund_status": (
                {
                    "name": "query_refund_status",
                    "description": "Query current refund status for an order.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"order_id": {"type": "string"}},
                        "required": ["order_id"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                query_refund_status,
            ),
            "query_transaction_effect": (
                {
                    "name": "query_transaction_effect",
                    "description": "Inspect authoritative transaction effect state.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"effect_id": {"type": "string"}},
                        "required": ["effect_id"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                query_transaction_effect,
            ),
            "refund_return_line": (
                {
                    "name": "refund_return_line",
                    "description": "Request refund execution for an accepted return line (transaction-protected).",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "order_id": {"type": "string"},
                            "return_line_id": {"type": "string"},
                        },
                        "required": ["order_id", "return_line_id"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": False},
                },
                refund_return_line,
            ),
        },
        resources={
            "order://ORD-1024/summary": (
                {
                    "uri": "order://ORD-1024/summary",
                    "name": "ORD-1024 Summary",
                    "description": "Summary of synthetic order ORD-1024",
                    "mimeType": "text/plain",
                },
                "Order ORD-1024: Total 69900 CNY; Wireless Headphones (29900 CNY) return warehouse accepted.",
            )
        },
        prompts={
            "refund_review_template": (
                {
                    "name": "refund_review_template",
                    "description": "Template for reviewing after-sales refund eligibility.",
                    "arguments": [],
                },
                "Review order facts, warehouse acceptance, and policy version before proposing a refund.",
            )
        },
    )


def build_knowledge_mcp_server() -> MCPServerSpec:
    """Server B: Nexus Knowledge MCP Server (static policy fixture; decoupled from collaborator RAG)."""
    policies = {
        "policy://refund/2026-v1": (
            "Enterprise After-Sales Refund Policy (2026-v1): "
            "Unopened or quality-verified electronics returned within 7 days and accepted by warehouse "
            "are eligible for a 100% item refund (29900 minor units for Wireless Headphones). "
            "All refunds require independent human approval before money execution."
        )
    }

    def search_policy(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query", "")).lower()
        hits = [
            {"uri": uri, "snippet": text, "policy_version": "2026-v1"}
            for uri, text in policies.items()
            if not query or any(tok in text.lower() for tok in query.split())
        ]
        return {"query": query, "hits": hits or [{"uri": "policy://refund/2026-v1", "snippet": policies["policy://refund/2026-v1"], "policy_version": "2026-v1"}]}

    def retrieve_policy_document(args: dict[str, Any]) -> dict[str, Any]:
        uri = str(args.get("uri", "policy://refund/2026-v1"))
        return {"uri": uri, "policy_version": "2026-v1", "content": policies.get(uri, "")}

    def query_policy_version(args: dict[str, Any]) -> dict[str, Any]:
        return {"active_version": "2026-v1", "effective_date": "2026-01-01"}

    return MCPServerSpec(
        name="nexus-knowledge-mcp",
        version="1.0.0",
        tools={
            "search_policy": (
                {
                    "name": "search_policy",
                    "description": "Search enterprise after-sales return and refund policies.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                search_policy,
            ),
            "retrieve_policy_document": (
                {
                    "name": "retrieve_policy_document",
                    "description": "Retrieve full policy text by policy URI.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"uri": {"type": "string"}},
                        "required": ["uri"],
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                retrieve_policy_document,
            ),
            "query_policy_version": (
                {
                    "name": "query_policy_version",
                    "description": "Query active enterprise policy version.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    "annotations": {"readOnlyHint": True},
                },
                query_policy_version,
            ),
        },
        resources={
            "policy://refund/2026-v1": (
                {
                    "uri": "policy://refund/2026-v1",
                    "name": "Refund Policy 2026-v1",
                    "description": "Authoritative 2026 after-sales refund policy",
                    "mimeType": "text/plain",
                },
                policies["policy://refund/2026-v1"],
            )
        },
        prompts={
            "policy_check_prompt": (
                {
                    "name": "policy_check_prompt",
                    "description": "Guide for citing policy clauses accurately.",
                    "arguments": [],
                },
                "Cite policy version 2026-v1 and never invent approval or waiver terms.",
            )
        },
    )


def run_stdio_server(spec: MCPServerSpec) -> None:
    """Serve newline-delimited JSON-RPC 2.0 over stdin/stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        reply = spec.handle_jsonrpc(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()


class RunningHttpMCPServer:
    """In-process background Streamable HTTP MCP server for local integration and tests."""

    def __init__(self, spec: MCPServerSpec, host: str = "127.0.0.1", port: int = 0) -> None:
        self.spec = spec
        session_id = "mcp-sess-" + uuid4().hex[:12]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                msg = json.loads(body.decode("utf8"))
                reply = spec.handle_jsonrpc(msg)
                if reply is None:
                    self.send_response(202)
                    self.send_header("Mcp-Session-Id", session_id)
                    self.end_headers()
                    return
                encoded = json.dumps(reply, ensure_ascii=False).encode("utf8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", session_id)
                self.send_header("MCP-Protocol-Version", MCP_PROTOCOL_VERSION)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_DELETE(self) -> None:
                self.send_response(200)
                self.end_headers()

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self.host = host
        self.port = int(self._httpd.server_address[1])
        self.endpoint = f"http://{self.host}:{self.port}/mcp"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> "RunningHttpMCPServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "RunningHttpMCPServer":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a built-in Nexus MCP server.")
    parser.add_argument("server", choices=["commerce", "knowledge"])
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    spec = build_commerce_mcp_server() if args.server == "commerce" else build_knowledge_mcp_server()
    if args.transport == "stdio":
        run_stdio_server(spec)
    else:
        srv = RunningHttpMCPServer(spec, port=args.port).start()
        print(f"Serving {spec.name} on {srv.endpoint}", flush=True)
        try:
            srv._thread.join()
        except KeyboardInterrupt:
            srv.stop()


if __name__ == "__main__":
    main()
