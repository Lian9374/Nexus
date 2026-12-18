"""Plugin Manifest, Registry Record, Lifecycle Status, Capability Scope, and Metrics."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class PluginStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    VALIDATED = "VALIDATED"
    INSTALLED = "INSTALLED"
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"
    INCOMPATIBLE = "INCOMPATIBLE"
    FAILED = "FAILED"
    QUARANTINED = "QUARANTINED"


class PluginTrustLevel(StrEnum):
    TRUSTED_LOCAL = "trusted_local"
    DECLARATIVE = "declarative"
    UNTRUSTED = "untrusted"


@dataclass(frozen=True, slots=True)
class PluginManifest:
    plugin_id: str
    name: str
    version: str
    description: str
    author: str
    nexus_compatibility: str
    source_path: Path
    content_digest: str
    skill_paths: tuple[str, ...] = ()
    mcp_server_configs: tuple[str, ...] = ()
    hook_refs: tuple[str, ...] = ()
    requested_permissions: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    has_executable_code: bool = False
    trust_level: PluginTrustLevel = PluginTrustLevel.UNTRUSTED
    validation_errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PluginRecord:
    manifest: PluginManifest
    source: str
    lifecycle_status: PluginStatus
    granted_permissions: tuple[str, ...] = ()
    registered_skills: tuple[str, ...] = ()
    registered_mcp_servers: tuple[str, ...] = ()
    registered_hooks: tuple[str, ...] = ()
    installed_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    enabled_at: datetime | None = None
    last_error: str = ""

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "plugin_id": self.manifest.plugin_id,
            "name": self.manifest.name,
            "version": self.manifest.version,
            "status": self.lifecycle_status.value,
            "source": self.source,
            "trust_level": self.manifest.trust_level.value,
            "content_digest": self.manifest.content_digest,
            "requested_permissions": list(self.manifest.requested_permissions),
            "granted_permissions": list(self.granted_permissions),
            "registered_skills": list(self.registered_skills),
            "registered_mcp_servers": list(self.registered_mcp_servers),
            "registered_hooks": list(self.registered_hooks),
            "last_error": self.last_error,
        }


@dataclass(frozen=True, slots=True)
class AgentCapabilityScope:
    """P4.4 readiness: per-agent/subagent capability filter (delegation never exceeds parent)."""

    agent_id: str
    allowed_plugins: frozenset[str] = frozenset()
    allowed_mcp_servers: frozenset[str] = frozenset()
    allowed_tools: frozenset[str] = frozenset()
    allowed_skills: frozenset[str] = frozenset()

    def delegate_child(
        self,
        child_agent_id: str,
        *,
        plugins: frozenset[str] | None = None,
        mcp_servers: frozenset[str] | None = None,
        tools: frozenset[str] | None = None,
        skills: frozenset[str] | None = None,
    ) -> "AgentCapabilityScope":
        """Create a strictly attenuated child scope (intersection with parent)."""
        return AgentCapabilityScope(
            agent_id=child_agent_id,
            allowed_plugins=self.allowed_plugins & plugins
            if plugins is not None
            else self.allowed_plugins,
            allowed_mcp_servers=self.allowed_mcp_servers & mcp_servers
            if mcp_servers is not None
            else self.allowed_mcp_servers,
            allowed_tools=self.allowed_tools & tools if tools is not None else self.allowed_tools,
            allowed_skills=self.allowed_skills & skills
            if skills is not None
            else self.allowed_skills,
        )


@dataclass(slots=True)
class PluginMetrics:
    plugin_activation_total: int = 0
    plugin_activation_failure_total: int = 0
    plugin_permission_denied_total: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "plugin_activation_total": self.plugin_activation_total,
            "plugin_activation_failure_total": self.plugin_activation_failure_total,
            "plugin_permission_denied_total": self.plugin_permission_denied_total,
        }
