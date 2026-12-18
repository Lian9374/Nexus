"""MCP Client, Transport, Capability, Tool, Resource, Prompt, and Metrics data models."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

MCP_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2025-03-26", "2024-11-05"})


class MCPTransportType(StrEnum):
    STDIO = "stdio"
    STREAMABLE_HTTP = "streamable_http"


class MCPConnectionState(StrEnum):
    CONFIGURED = "CONFIGURED"
    CONNECTING = "CONNECTING"
    INITIALIZING = "INITIALIZING"
    READY = "READY"
    DEGRADED = "DEGRADED"
    DISCONNECTED = "DISCONNECTED"
    FAILED = "FAILED"


class MCPTrustLevel(StrEnum):
    TRUSTED_LOCAL = "trusted_local"
    TRUSTED_REMOTE = "trusted_remote"
    UNTRUSTED = "untrusted"


class MCPEffectClassification(StrEnum):
    READ_ONLY = "READ_ONLY"
    LOCAL_WRITE = "LOCAL_WRITE"
    EXTERNAL_WRITE = "EXTERNAL_WRITE"
    MONEY_WRITE = "MONEY_WRITE"
    IRREVERSIBLE_WRITE = "IRREVERSIBLE_WRITE"
    UNKNOWN_EFFECT = "UNKNOWN_EFFECT"


@dataclass(frozen=True, slots=True)
class MCPReconnectPolicy:
    max_attempts: int = 2
    backoff_seconds: float = 0.25


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    server_id: str
    name: str
    transport_type: MCPTransportType
    command: str = ""
    arguments: tuple[str, ...] = ()
    endpoint: str = ""
    environment_refs: tuple[str, ...] = ()
    authentication_ref: str | None = None
    enabled: bool = True
    scope: str = "project"
    trust_level: MCPTrustLevel = MCPTrustLevel.UNTRUSTED
    allowed_tools: tuple[str, ...] = ()
    requested_permissions: tuple[str, ...] = ()
    timeout_seconds: float = 15.0
    reconnect_policy: MCPReconnectPolicy = field(default_factory=MCPReconnectPolicy)
    config_version: str = "1.0.0"
    allow_test_loopback: bool = False
    audited_tool_effects: dict[str, MCPEffectClassification] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MCPServerCapabilities:
    protocol_version: str
    server_name: str = ""
    server_version: str = ""
    tools_supported: bool = False
    resources_supported: bool = False
    prompts_supported: bool = False
    list_changed_supported: bool = False
    logging_supported: bool = False
    # Host-expanding capabilities explicitly disabled by default
    sampling_enabled: bool = False
    roots_enabled: bool = False
    elicitation_enabled: bool = False
    negotiated_capabilities: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MCPToolDefinition:
    internal_tool_id: str
    server_id: str
    external_tool_name: str
    namespace: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    schema_digest: str
    effect_classification: MCPEffectClassification
    required_permissions: tuple[str, ...]
    trust_level: MCPTrustLevel
    registration_version: str = "mcp-1"
    external_annotations: dict[str, Any] = field(default_factory=dict)
    audited: bool = False


@dataclass(frozen=True, slots=True)
class MCPResource:
    uri: str
    name: str
    server_id: str
    description: str = ""
    mime_type: str = "text/plain"
    version: str = "1"


@dataclass(frozen=True, slots=True)
class MCPResourceContent:
    uri: str
    server_id: str
    mime_type: str
    text: str
    content_digest: str
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class MCPPrompt:
    name: str
    server_id: str
    description: str = ""
    arguments: tuple[dict[str, Any], ...] = ()
    version: str = "1"


@dataclass(frozen=True, slots=True)
class MCPPromptMessage:
    role: str
    text: str


@dataclass(frozen=True, slots=True)
class MCPPromptResult:
    name: str
    server_id: str
    description: str
    messages: tuple[MCPPromptMessage, ...]


@dataclass(frozen=True, slots=True)
class MCPToolCallResult:
    server_id: str
    external_tool_name: str
    request_id: str
    is_error: bool
    content: tuple[dict[str, Any], ...]
    structured_content: dict[str, Any] | None = None
    error_category: str = ""
    duration_seconds: float = 0.0
    transport_uncertain: bool = False


@dataclass(slots=True)
class MCPMetrics:
    mcp_connection_total: int = 0
    mcp_connection_failure_total: int = 0
    mcp_active_connections: int = 0
    mcp_tool_discovery_total: int = 0
    mcp_tool_call_total: int = 0
    mcp_timeout_total: int = 0
    mcp_reconnect_total: int = 0
    external_write_blocked_total: int = 0
    total_call_duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, int | float]:
        return {
            "mcp_connection_total": self.mcp_connection_total,
            "mcp_connection_failure_total": self.mcp_connection_failure_total,
            "mcp_active_connections": self.mcp_active_connections,
            "mcp_tool_discovery_total": self.mcp_tool_discovery_total,
            "mcp_tool_call_total": self.mcp_tool_call_total,
            "mcp_timeout_total": self.mcp_timeout_total,
            "mcp_reconnect_total": self.mcp_reconnect_total,
            "external_write_blocked_total": self.external_write_blocked_total,
            "total_call_duration_seconds": round(self.total_call_duration_seconds, 6),
        }
