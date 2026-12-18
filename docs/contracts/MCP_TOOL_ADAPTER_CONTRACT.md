# MCP Tool Adapter Contract (v1.0)

## 1. Naming & Namespace Mapping

- Internal Nexus tool ID: `<server_ns>__<external_tool_name>` where `server_ns = server_id.replace("-", "_")`.
- Registered with `ExecutionPolicy(namespace=server_ns, domain=server_ns, attempts=1)`.
- Requires explicit `RunGrant.namespaces` and `RunGrant.domains` inclusion via `PermissionEngine`.

## 2. Schema Drift Protection

- `MCPClientManager.list_tools()` computes a SHA-256 `schema_digest` over each tool's `inputSchema`.
- `MCPToolAdapter` pins `schema_digest` at registration time and passes `expected_schema_digest` on every `call_tool()`. Any unexpected schema mutation raises `MCPSecurityError`.

## 3. Result Normalization & Uncertainty

- Successful read-only calls return `EffectCertainty.NONE`; confirmed write calls return `EffectCertainty.CONFIRMED`.
- Transport timeout/disconnect during a side-effecting call returns `EffectCertainty.UNKNOWN` with `execution_state="UNKNOWN"` and `evidence_ref=request_id`.
- `MONEY_WRITE` tools MUST execute through `TransactionAwareMCPBridge`; calling without a bridge or trusted `intent_ref` returns `ToolStatus.DENIED`.

## 4. Resources & Prompts Trust Boundary

- `MCPContextContributor` tags all MCP Resources and Prompts as `TrustLevel.UNTRUSTED_DATA`.
- External resource URIs using `http://`, `https://`, or `file://` are rejected by `read_resource()`.
