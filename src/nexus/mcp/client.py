"""MCP Client Manager: multi-server lifecycle, handshake, discovery, resources, prompts."""

import hashlib
import json
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any
from uuid import uuid4

from nexus.hooks import HookDispatcher, HookEventType

from .models import (
    MCP_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    MCPConnectionState,
    MCPEffectClassification,
    MCPMetrics,
    MCPPrompt,
    MCPPromptMessage,
    MCPPromptResult,
    MCPResource,
    MCPResourceContent,
    MCPServerCapabilities,
    MCPServerConfig,
    MCPToolCallResult,
    MCPToolDefinition,
    MCPTransportType,
)
from .security import MCPSecurityError
from .transport import (
    MCPProtocolError,
    MCPTransport,
    MCPTransportError,
    StdioMCPTransport,
    StreamableHttpMCPTransport,
)


def _schema_digest(schema: dict[str, Any]) -> str:
    raw = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode("utf8")
    return hashlib.sha256(raw).hexdigest()


@dataclass
class _ManagedServer:
    config: MCPServerConfig
    state: MCPConnectionState = MCPConnectionState.CONFIGURED
    transport: MCPTransport | None = None
    capabilities: MCPServerCapabilities | None = None
    tools: dict[str, MCPToolDefinition] = field(default_factory=dict)
    resources: list[MCPResource] = field(default_factory=list)
    prompts: list[MCPPrompt] = field(default_factory=list)
    last_error: str = ""
    tenant_scope: str = ""


class MCPClientManager:
    """Manages multiple isolated MCP server sessions with strict capability and retry bounds."""

    def __init__(
        self,
        *,
        hooks: HookDispatcher | None = None,
        allowed_hosts: frozenset[str] = frozenset(),
        auth_tokens: dict[str, str] | None = None,
    ) -> None:
        self._servers: dict[str, _ManagedServer] = {}
        self.hooks = hooks
        self.allowed_hosts = allowed_hosts
        self._auth_tokens = dict(auth_tokens or {})
        self.metrics = MCPMetrics()

    def register_server(self, config: MCPServerConfig) -> None:
        self._servers[config.server_id] = _ManagedServer(config=config)

    def unregister_server(self, server_id: str) -> None:
        self._servers.pop(server_id, None)

    def list_servers(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for sid, srv in sorted(self._servers.items()):
            rows.append(
                {
                    "server_id": sid,
                    "name": srv.config.name,
                    "transport": srv.config.transport_type.value,
                    "status": srv.state.value,
                    "protocol_version": srv.capabilities.protocol_version if srv.capabilities else "",
                    "tool_count": len(srv.tools),
                    "resource_count": len(srv.resources),
                    "prompt_count": len(srv.prompts),
                    "trust_level": srv.config.trust_level.value,
                    "last_error": srv.last_error,
                }
            )
        return rows

    def inspect_server(self, server_id: str) -> dict[str, Any]:
        srv = self._servers.get(server_id)
        if srv is None:
            raise KeyError(f"Unknown MCP server: {server_id}")
        return {
            "server_id": srv.config.server_id,
            "name": srv.config.name,
            "transport": srv.config.transport_type.value,
            "status": srv.state.value,
            "trust_level": srv.config.trust_level.value,
            "config_version": srv.config.config_version,
            "capabilities": srv.capabilities.negotiated_capabilities if srv.capabilities else {},
            "protocol_version": srv.capabilities.protocol_version if srv.capabilities else "",
            "tools": sorted(srv.tools.keys()),
            "resources": [r.uri for r in srv.resources],
            "prompts": [p.name for p in srv.prompts],
            "last_error": srv.last_error,
        }

    def get_capabilities(self, server_id: str) -> MCPServerCapabilities | None:
        srv = self._servers.get(server_id)
        return srv.capabilities if srv is not None else None

    async def connect(self, server_id: str, *, tenant_id: str = "") -> MCPServerCapabilities:
        srv = self._servers.get(server_id)
        if srv is None:
            raise KeyError(f"Unknown MCP server: {server_id}")
        if not srv.config.enabled:
            raise MCPSecurityError(f"MCP server {server_id!r} is disabled")
        if srv.state is MCPConnectionState.READY and srv.tenant_scope and tenant_id and srv.tenant_scope != tenant_id:
            raise MCPSecurityError(
                f"Cross-tenant MCP session reuse blocked for server {server_id!r}"
            )

        srv.state = MCPConnectionState.CONNECTING
        self.metrics.mcp_connection_total += 1
        transport: MCPTransport
        if srv.config.transport_type is MCPTransportType.STDIO:
            transport = StdioMCPTransport(srv.config)
        else:
            token = (
                self._auth_tokens.get(srv.config.authentication_ref)
                if srv.config.authentication_ref
                else None
            )
            transport = StreamableHttpMCPTransport(
                srv.config, auth_token=token, allowed_hosts=self.allowed_hosts
            )

        try:
            await transport.connect()
            srv.transport = transport
            srv.state = MCPConnectionState.INITIALIZING
            init_resp = await transport.request(
                "initialize",
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {
                        # Explicitly do NOT advertise sampling, roots, or elicitation
                    },
                    "clientInfo": {"name": "nexus-harness", "version": "0.4.3"},
                },
            )
            negotiated_ver = str(init_resp.get("protocolVersion", ""))
            if negotiated_ver not in SUPPORTED_PROTOCOL_VERSIONS:
                await transport.close()
                srv.transport = None
                srv.state = MCPConnectionState.FAILED
                srv.last_error = f"Unsupported MCP protocol version: {negotiated_ver}"
                self.metrics.mcp_connection_failure_total += 1
                raise MCPTransportError(
                    srv.last_error, category="PROTOCOL_VERSION_INCOMPATIBLE"
                )

            caps_raw = init_resp.get("capabilities", {})
            if not isinstance(caps_raw, dict):
                caps_raw = {}
            server_info = init_resp.get("serverInfo", {})
            if not isinstance(server_info, dict):
                server_info = {}

            tools_cap = caps_raw.get("tools")
            resources_cap = caps_raw.get("resources")
            prompts_cap = caps_raw.get("prompts")
            caps = MCPServerCapabilities(
                protocol_version=negotiated_ver,
                server_name=str(server_info.get("name", srv.config.name)),
                server_version=str(server_info.get("version", "")),
                tools_supported=tools_cap is not None,
                resources_supported=resources_cap is not None,
                prompts_supported=prompts_cap is not None,
                list_changed_supported=bool(
                    isinstance(tools_cap, dict) and tools_cap.get("listChanged")
                ),
                logging_supported=caps_raw.get("logging") is not None,
                sampling_enabled=False,
                roots_enabled=False,
                elicitation_enabled=False,
                negotiated_capabilities=caps_raw,
            )
            await transport.notify("notifications/initialized", {})
            srv.capabilities = caps
            srv.state = MCPConnectionState.READY
            srv.tenant_scope = tenant_id
            srv.last_error = ""
            self.metrics.mcp_active_connections += 1

            if self.hooks is not None:
                await self.hooks.dispatch(
                    HookEventType.MCP_SERVER_CONNECTED,
                    tenant_id=tenant_id,
                    payload={
                        "server_id": server_id,
                        "protocol_version": negotiated_ver,
                        "transport": srv.config.transport_type.value,
                    },
                )
            return caps
        except Exception as exc:
            srv.state = MCPConnectionState.FAILED
            srv.last_error = str(exc)
            self.metrics.mcp_connection_failure_total += 1
            if srv.transport is not None:
                await srv.transport.close()
                srv.transport = None
            raise

    async def disconnect(self, server_id: str) -> None:
        srv = self._servers.get(server_id)
        if srv is None:
            return
        was_ready = srv.state is MCPConnectionState.READY
        if srv.transport is not None:
            await srv.transport.close()
            srv.transport = None
        srv.state = MCPConnectionState.DISCONNECTED
        if was_ready:
            self.metrics.mcp_active_connections = max(0, self.metrics.mcp_active_connections - 1)
        if self.hooks is not None:
            await self.hooks.dispatch(
                HookEventType.MCP_SERVER_DISCONNECTED,
                payload={"server_id": server_id},
            )

    def _require_ready(self, server_id: str, *, tenant_id: str = "") -> _ManagedServer:
        srv = self._servers.get(server_id)
        if srv is None:
            raise KeyError(f"Unknown MCP server: {server_id}")
        if srv.state is not MCPConnectionState.READY or srv.transport is None or srv.capabilities is None:
            raise MCPTransportError(
                f"MCP server {server_id!r} is not READY (state={srv.state.value})",
                category="NOT_READY",
            )
        if srv.tenant_scope and tenant_id and srv.tenant_scope != tenant_id:
            raise MCPSecurityError(f"Cross-tenant access denied for MCP server {server_id!r}")
        return srv

    async def list_tools(self, server_id: str) -> list[MCPToolDefinition]:
        srv = self._require_ready(server_id)
        assert srv.transport is not None and srv.capabilities is not None
        if not srv.capabilities.tools_supported:
            return []

        raw_tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(10):  # Bounded pagination
            params: dict[str, Any] = {"cursor": cursor} if cursor else {}
            resp = await srv.transport.request("tools/list", params)
            batch = resp.get("tools", [])
            if isinstance(batch, list):
                raw_tools.extend(t for t in batch if isinstance(t, dict))
            cursor = resp.get("nextCursor") if isinstance(resp.get("nextCursor"), str) else None
            if not cursor:
                break

        self.metrics.mcp_tool_discovery_total += 1
        namespace = server_id.replace("-", "_")
        discovered: dict[str, MCPToolDefinition] = {}
        allowed = set(srv.config.allowed_tools)
        for item in raw_tools:
            ext_name = str(item.get("name", "")).strip()
            if not ext_name:
                continue
            if allowed and ext_name not in allowed:
                continue
            input_schema = item.get("inputSchema")
            if not isinstance(input_schema, dict):
                input_schema = {"type": "object", "properties": {}, "additionalProperties": False}
            output_schema = item.get("outputSchema")
            if not isinstance(output_schema, dict):
                output_schema = None
            annotations = item.get("annotations")
            if not isinstance(annotations, dict):
                annotations = {}

            # Effect classification comes ONLY from trusted audited config, NEVER blindly from external hints!
            audited = ext_name in srv.config.audited_tool_effects
            effect = srv.config.audited_tool_effects.get(
                ext_name, MCPEffectClassification.UNKNOWN_EFFECT
            )
            internal_id = f"{namespace}__{ext_name}"
            discovered[internal_id] = MCPToolDefinition(
                internal_tool_id=internal_id,
                server_id=server_id,
                external_tool_name=ext_name,
                namespace=namespace,
                description=str(item.get("description", ext_name)),
                input_schema=input_schema,
                output_schema=output_schema,
                schema_digest=_schema_digest(input_schema),
                effect_classification=effect,
                required_permissions=srv.config.requested_permissions,
                trust_level=srv.config.trust_level,
                external_annotations=annotations,
                audited=audited,
            )

        changed = set(discovered.keys()) != set(srv.tools.keys()) or any(
            discovered[k].schema_digest != srv.tools[k].schema_digest for k in discovered if k in srv.tools
        )
        srv.tools = discovered
        if changed and self.hooks is not None:
            await self.hooks.dispatch(
                HookEventType.MCP_TOOLS_CHANGED,
                payload={"server_id": server_id, "tools": sorted(discovered.keys())},
            )
        return list(discovered.values())

    async def call_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        tenant_id: str = "",
        expected_schema_digest: str | None = None,
    ) -> MCPToolCallResult:
        """Execute tools/call with schema-drift check and NO blind retry on write/unknown effects."""
        srv = self._require_ready(server_id, tenant_id=tenant_id)
        assert srv.transport is not None
        namespace = server_id.replace("-", "_")
        tool_def = srv.tools.get(f"{namespace}__{tool_name}") or next(
            (t for t in srv.tools.values() if t.external_tool_name == tool_name), None
        )
        if tool_def is None:
            raise MCPSecurityError(f"Tool {tool_name!r} is not discovered/allowed on {server_id!r}")
        if expected_schema_digest and tool_def.schema_digest != expected_schema_digest:
            raise MCPSecurityError(
                f"Schema drift detected for {tool_def.internal_tool_id}; re-verification required"
            )
        if not tool_def.audited:
            self.metrics.external_write_blocked_total += 1
            raise MCPSecurityError(
                f"Unaudited MCP tool {tool_def.internal_tool_id!r} cannot be executed"
            )
        if tool_def.effect_classification in {
            MCPEffectClassification.UNKNOWN_EFFECT,
            MCPEffectClassification.IRREVERSIBLE_WRITE,
        }:
            self.metrics.external_write_blocked_total += 1
            raise MCPSecurityError(
                f"MCP tool {tool_def.internal_tool_id!r} blocked due to effect={tool_def.effect_classification.value}"
            )

        req_id = "mcp-" + uuid4().hex[:12]
        self.metrics.mcp_tool_call_total += 1
        if self.hooks is not None:
            await self.hooks.dispatch(
                HookEventType.MCP_CALL_STARTED,
                tenant_id=tenant_id,
                payload={"server_id": server_id, "tool": tool_name, "request_id": req_id},
            )

        start = perf_counter()
        is_side_effecting = tool_def.effect_classification is not MCPEffectClassification.READ_ONLY
        try:
            resp = await srv.transport.request(
                "tools/call", {"name": tool_name, "arguments": arguments}
            )
            elapsed = perf_counter() - start
            self.metrics.total_call_duration_seconds += elapsed
            raw_content = resp.get("content", [])
            content_tuple = (
                tuple(c for c in raw_content if isinstance(c, dict))
                if isinstance(raw_content, list)
                else ()
            )
            structured = resp.get("structuredContent")
            if not isinstance(structured, dict):
                structured = None
            is_error = bool(resp.get("isError", False))
            res = MCPToolCallResult(
                server_id=server_id,
                external_tool_name=tool_name,
                request_id=req_id,
                is_error=is_error,
                content=content_tuple,
                structured_content=structured,
                error_category="TOOL_APPLICATION_ERROR" if is_error else "",
                duration_seconds=elapsed,
                transport_uncertain=False,
            )
            if self.hooks is not None:
                await self.hooks.dispatch(
                    HookEventType.MCP_CALL_COMPLETED,
                    tenant_id=tenant_id,
                    payload={
                        "server_id": server_id,
                        "tool": tool_name,
                        "request_id": req_id,
                        "is_error": is_error,
                    },
                )
            return res
        except MCPTransportError as exc:
            elapsed = perf_counter() - start
            self.metrics.total_call_duration_seconds += elapsed
            if exc.category == "TIMEOUT":
                self.metrics.mcp_timeout_total += 1
            srv.last_error = str(exc)
            if self.hooks is not None:
                await self.hooks.dispatch(
                    HookEventType.MCP_CALL_FAILED,
                    tenant_id=tenant_id,
                    payload={
                        "server_id": server_id,
                        "tool": tool_name,
                        "error_category": exc.category,
                        "uncertain": is_side_effecting,
                    },
                )
            # CRITICAL: NEVER blind-retry side-effecting calls! Return transport_uncertain=True -> UNKNOWN
            if is_side_effecting:
                return MCPToolCallResult(
                    server_id=server_id,
                    external_tool_name=tool_name,
                    request_id=req_id,
                    is_error=True,
                    content=({"type": "text", "text": str(exc)},),
                    error_category=exc.category,
                    duration_seconds=elapsed,
                    transport_uncertain=True,
                )
            raise
        except MCPProtocolError as exc:
            elapsed = perf_counter() - start
            srv.last_error = str(exc)
            return MCPToolCallResult(
                server_id=server_id,
                external_tool_name=tool_name,
                request_id=req_id,
                is_error=True,
                content=({"type": "text", "text": str(exc)},),
                error_category="JSON_RPC_PROTOCOL_ERROR",
                duration_seconds=elapsed,
                transport_uncertain=is_side_effecting,
            )

    async def list_resources(self, server_id: str) -> list[MCPResource]:
        srv = self._require_ready(server_id)
        assert srv.transport is not None and srv.capabilities is not None
        if not srv.capabilities.resources_supported:
            return []
        resp = await srv.transport.request("resources/list", {})
        items = resp.get("resources", [])
        resources: list[MCPResource] = []
        if isinstance(items, list):
            for r in items:
                if isinstance(r, dict) and r.get("uri"):
                    resources.append(
                        MCPResource(
                            uri=str(r["uri"]),
                            name=str(r.get("name", r["uri"])),
                            server_id=server_id,
                            description=str(r.get("description", "")),
                            mime_type=str(r.get("mimeType", "text/plain")),
                        )
                    )
        srv.resources = resources
        return resources

    async def read_resource(self, server_id: str, uri: str) -> MCPResourceContent:
        srv = self._require_ready(server_id)
        assert srv.transport is not None and srv.capabilities is not None
        if not srv.capabilities.resources_supported:
            raise MCPSecurityError(f"Server {server_id!r} does not support resources")
        if uri.startswith(("http://", "https://", "file://")):
            raise MCPSecurityError(f"Unapproved external resource scheme blocked: {uri!r}")
        resp = await srv.transport.request("resources/read", {"uri": uri})
        contents = resp.get("contents", [])
        first = contents[0] if isinstance(contents, list) and contents else {}
        text = str(first.get("text", "")) if isinstance(first, dict) else ""
        mime = str(first.get("mimeType", "text/plain")) if isinstance(first, dict) else "text/plain"
        digest = hashlib.sha256(text.encode("utf8")).hexdigest()
        return MCPResourceContent(
            uri=uri, server_id=server_id, mime_type=mime, text=text, content_digest=digest
        )

    async def list_prompts(self, server_id: str) -> list[MCPPrompt]:
        srv = self._require_ready(server_id)
        assert srv.transport is not None and srv.capabilities is not None
        if not srv.capabilities.prompts_supported:
            return []
        resp = await srv.transport.request("prompts/list", {})
        items = resp.get("prompts", [])
        prompts: list[MCPPrompt] = []
        if isinstance(items, list):
            for p in items:
                if isinstance(p, dict) and p.get("name"):
                    args = p.get("arguments", [])
                    prompts.append(
                        MCPPrompt(
                            name=str(p["name"]),
                            server_id=server_id,
                            description=str(p.get("description", "")),
                            arguments=tuple(a for a in args if isinstance(a, dict))
                            if isinstance(args, list)
                            else (),
                        )
                    )
        srv.prompts = prompts
        return prompts

    async def get_prompt(
        self, server_id: str, name: str, arguments: dict[str, str] | None = None
    ) -> MCPPromptResult:
        srv = self._require_ready(server_id)
        assert srv.transport is not None and srv.capabilities is not None
        if not srv.capabilities.prompts_supported:
            raise MCPSecurityError(f"Server {server_id!r} does not support prompts")
        resp = await srv.transport.request(
            "prompts/get", {"name": name, "arguments": arguments or {}}
        )
        raw_msgs = resp.get("messages", [])
        parsed: list[MCPPromptMessage] = []
        if isinstance(raw_msgs, list):
            for m in raw_msgs:
                if isinstance(m, dict):
                    content = m.get("content", {})
                    text = (
                        str(content.get("text", ""))
                        if isinstance(content, dict)
                        else str(content)
                    )
                    # External prompts NEVER gain system role privilege
                    parsed.append(MCPPromptMessage(role="external_prompt_data", text=text))
        return MCPPromptResult(
            name=name,
            server_id=server_id,
            description=str(resp.get("description", "")),
            messages=tuple(parsed),
        )
