# MCP Server Integration Guide (P4.3)

## 1. Running Built-in MCP Servers

Start the built-in Commerce or Knowledge MCP server over `stdio` or `Streamable HTTP`:

```powershell
# Stdio transport (spawned by MCPClientManager)
.venv-foundation\Scripts\python.exe -m nexus.mcp.servers commerce --transport stdio
.venv-foundation\Scripts\python.exe -m nexus.mcp.servers knowledge --transport stdio

# Streamable HTTP transport (localhost testing)
.venv-foundation\Scripts\python.exe -m nexus.mcp.servers commerce --transport http --port 8765
.venv-foundation\Scripts\python.exe -m nexus.mcp.servers knowledge --transport http --port 8766
```

## 2. Connecting via `MCPClientManager`

```python
import sys
from nexus.mcp import (
    MCPClientManager,
    MCPEffectClassification,
    MCPServerConfig,
    MCPToolAdapter,
    MCPTransportType,
    MCPTrustLevel,
)

manager = MCPClientManager()
manager.register_server(
    MCPServerConfig(
        server_id="commerce",
        name="Commerce MCP",
        transport_type=MCPTransportType.STDIO,
        command=sys.executable,
        arguments=("-m", "nexus.mcp.servers", "commerce", "--transport", "stdio"),
        trust_level=MCPTrustLevel.TRUSTED_LOCAL,
        allowed_tools=("query_order", "calculate_refund"),
        audited_tool_effects={
            "query_order": MCPEffectClassification.READ_ONLY,
            "calculate_refund": MCPEffectClassification.READ_ONLY,
        },
    )
)
await manager.connect("commerce", tenant_id="tenant-commerce")
tools = await manager.list_tools("commerce")
```

## 3. CLI Management Commands

- `/mcp servers` — list configured servers, transport, status, protocol version, and tool counts.
- `/mcp inspect <server_id>` — inspect negotiated capabilities, tools, resources, and prompts.
- `/mcp connect <server_id>` / `/mcp disconnect <server_id>` — manage live connections.
- `/mcp tools|resources|prompts <server_id>` — inspect discovered MCP primitives.
