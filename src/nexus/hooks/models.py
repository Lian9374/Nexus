"""Hook Engine data models, lifecycle event taxonomy, decisions, and sanitized context."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import IntEnum, StrEnum
from typing import Any


class HookEventType(StrEnum):
    # Session lifecycle
    SESSION_STARTED = "SESSION_STARTED"
    SESSION_RESUMED = "SESSION_RESUMED"
    SESSION_ENDED = "SESSION_ENDED"
    # Run lifecycle
    RUN_STARTED = "RUN_STARTED"
    RUN_COMPLETED = "RUN_COMPLETED"
    RUN_PAUSED = "RUN_PAUSED"
    RUN_FAILED = "RUN_FAILED"
    RUN_CANCELLED = "RUN_CANCELLED"
    # Model lifecycle
    BEFORE_MODEL_CALL = "BEFORE_MODEL_CALL"
    AFTER_MODEL_RESPONSE = "AFTER_MODEL_RESPONSE"
    ON_MODEL_ERROR = "ON_MODEL_ERROR"
    # Tool lifecycle
    BEFORE_TOOL_CALL = "BEFORE_TOOL_CALL"
    AFTER_TOOL_RESULT = "AFTER_TOOL_RESULT"
    ON_TOOL_ERROR = "ON_TOOL_ERROR"
    ON_TOOL_BLOCKED = "ON_TOOL_BLOCKED"
    # Context lifecycle
    BEFORE_CONTEXT_BUILD = "BEFORE_CONTEXT_BUILD"
    BEFORE_COMPACTION = "BEFORE_COMPACTION"
    AFTER_COMPACTION = "AFTER_COMPACTION"
    # Skill lifecycle
    ON_SKILL_DISCOVERED = "ON_SKILL_DISCOVERED"
    ON_SKILL_ACTIVATED = "ON_SKILL_ACTIVATED"
    ON_SKILL_DEACTIVATED = "ON_SKILL_DEACTIVATED"
    ON_SKILL_RESOURCE_LOADED = "ON_SKILL_RESOURCE_LOADED"
    # Transaction lifecycle
    ON_TRANSACTION_PREPARED = "ON_TRANSACTION_PREPARED"
    ON_TRANSACTION_UNKNOWN = "ON_TRANSACTION_UNKNOWN"
    ON_TRANSACTION_COMMITTED = "ON_TRANSACTION_COMMITTED"
    ON_MANUAL_REVIEW_REQUIRED = "ON_MANUAL_REVIEW_REQUIRED"
    # MCP & Plugin lifecycle (P4.3)
    MCP_SERVER_CONNECTED = "MCP_SERVER_CONNECTED"
    MCP_SERVER_DISCONNECTED = "MCP_SERVER_DISCONNECTED"
    MCP_TOOLS_CHANGED = "MCP_TOOLS_CHANGED"
    MCP_CALL_STARTED = "MCP_CALL_STARTED"
    MCP_CALL_COMPLETED = "MCP_CALL_COMPLETED"
    MCP_CALL_FAILED = "MCP_CALL_FAILED"
    PLUGIN_ENABLED = "PLUGIN_ENABLED"
    PLUGIN_DISABLED = "PLUGIN_DISABLED"
    PLUGIN_UPDATED = "PLUGIN_UPDATED"
    # Extended CC-aligned lifecycle events (Section 13.3 / 13.4)
    USER_PROMPT_SUBMIT = "USER_PROMPT_SUBMIT"
    PERMISSION_REQUEST = "PERMISSION_REQUEST"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    POST_TOOL_BATCH = "POST_TOOL_BATCH"
    SUBAGENT_START = "SUBAGENT_START"
    SUBAGENT_STOP = "SUBAGENT_STOP"
    NOTIFICATION = "NOTIFICATION"
    INTERRUPT = "INTERRUPT"
    PRE_MODEL_SWITCH = "PRE_MODEL_SWITCH"
    POST_MODEL_SWITCH = "POST_MODEL_SWITCH"


class HookHandlerType(StrEnum):
    """5 Settings JSON hook types + in-process Function hook."""

    COMMAND = "command"
    HTTP = "http"
    MCP_TOOL = "mcp_tool"
    PROMPT = "prompt"
    AGENT = "agent"
    FUNCTION = "function"


class HookPermissionDecision(StrEnum):
    """Strictness hierarchy for PreToolUse conflicts: deny > defer > ask > allow."""

    DENY = "deny"
    DEFER = "defer"
    ASK = "ask"
    ALLOW = "allow"


_PERMISSION_RANK: dict[HookPermissionDecision, int] = {
    HookPermissionDecision.ALLOW: 10,
    HookPermissionDecision.ASK: 20,
    HookPermissionDecision.DEFER: 30,
    HookPermissionDecision.DENY: 40,
}


def merge_permission_decisions(
    current: HookPermissionDecision | None,
    candidate: HookPermissionDecision | None,
) -> HookPermissionDecision | None:
    """Resolve conflicting PreToolUse decisions using strict priority: deny > defer > ask > allow."""
    if candidate is None:
        return current
    if current is None:
        return candidate
    return candidate if _PERMISSION_RANK[candidate] > _PERMISSION_RANK[current] else current


class HookDecision(StrEnum):
    CONTINUE = "CONTINUE"
    BLOCK = "BLOCK"
    PAUSE = "PAUSE"
    ANNOTATE = "ANNOTATE"
    ADD_CONTEXT = "ADD_CONTEXT"


class HookFailurePolicy(StrEnum):
    FAIL_CLOSED = "FAIL_CLOSED"
    FAIL_OPEN = "FAIL_OPEN"


class HookTrustTier(IntEnum):
    CORE_SECURITY = 0
    TRUSTED_SYSTEM = 10
    PROJECT = 20
    USER = 30
    TELEMETRY = 40


_SENSITIVE_KEY_FRAGMENTS = (
    "secret",
    "token",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "private_key",
)


def sanitize_hook_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deep-sanitized copy of payload with sensitive credential keys stripped."""
    sanitized: dict[str, Any] = {}
    for k, v in payload.items():
        lower_k = str(k).lower()
        if any(frag in lower_k for frag in _SENSITIVE_KEY_FRAGMENTS):
            sanitized[str(k)] = "[REDACTED]"
            continue
        if isinstance(v, Mapping):
            sanitized[str(k)] = sanitize_hook_payload(v)
        elif isinstance(v, list | tuple):
            sanitized[str(k)] = [
                sanitize_hook_payload(item) if isinstance(item, Mapping) else item
                for item in v
            ]
        else:
            sanitized[str(k)] = v
    return sanitized


@dataclass(frozen=True, slots=True)
class HookContext:
    event_type: HookEventType
    session_id: str = ""
    run_id: str = ""
    tenant_id: str = ""
    actor_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class HookResult:
    decision: HookDecision = HookDecision.CONTINUE
    permission_decision: HookPermissionDecision | None = None
    reason_code: str = ""
    message: str = ""
    annotations: dict[str, Any] = field(default_factory=dict)
    added_context: str | None = None
    updated_input: dict[str, Any] | None = None
    hook_id: str = ""
    duration_ms: float = 0.0


type HookHandler = Callable[[HookContext], HookResult | Awaitable[HookResult]]


@dataclass(frozen=True, slots=True)
class HookDefinition:
    hook_id: str
    name: str
    event_types: tuple[HookEventType, ...]
    handler: HookHandler
    handler_type: HookHandlerType = HookHandlerType.FUNCTION
    matcher: str | None = None
    async_mode: bool = False
    priority: int = 100
    trust_tier: HookTrustTier = HookTrustTier.USER
    failure_policy: HookFailurePolicy = HookFailurePolicy.FAIL_OPEN
    timeout_ms: int = 1_000
    enabled: bool = True
    disableable: bool = True
    source: str = "extension"
    description: str = ""

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "hook_id": self.hook_id,
            "name": self.name,
            "event_types": [e.value for e in self.event_types],
            "handler_type": self.handler_type.value,
            "matcher": self.matcher,
            "async_mode": self.async_mode,
            "priority": self.priority,
            "trust_tier": self.trust_tier.name,
            "failure_policy": self.failure_policy.value,
            "timeout_ms": self.timeout_ms,
            "enabled": self.enabled,
            "disableable": self.disableable,
            "source": self.source,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class HookDispatchSummary:
    event_type: HookEventType
    final_decision: HookDecision
    permission_decision: HookPermissionDecision | None = None
    blocking_hook_id: str | None = None
    reason_code: str = ""
    message: str = ""
    results: tuple[HookResult, ...] = ()
    annotations: dict[str, Any] = field(default_factory=dict)
    added_context: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def blocked(self) -> bool:
        return self.final_decision is HookDecision.BLOCK

    @property
    def paused(self) -> bool:
        return self.final_decision is HookDecision.PAUSE


@dataclass(slots=True)
class HookMetrics:
    total_dispatches: int = 0
    total_executions: int = 0
    blocks: int = 0
    pauses: int = 0
    timeouts: int = 0
    errors: int = 0
    fail_closed_blocks: int = 0
    reentrancy_blocks: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "total_dispatches": self.total_dispatches,
            "total_executions": self.total_executions,
            "blocks": self.blocks,
            "pauses": self.pauses,
            "timeouts": self.timeouts,
            "errors": self.errors,
            "fail_closed_blocks": self.fail_closed_blocks,
            "reentrancy_blocks": self.reentrancy_blocks,
        }
