"""Agent Definition, Scope, Trust, Budget, and Delegation Policy models."""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class AgentScope(StrEnum):
    BUILTIN = "builtin"
    PROJECT = "project"
    USER = "user"
    PLUGIN = "plugin"


class AgentTrustLevel(StrEnum):
    TRUSTED_SYSTEM = "trusted_system"
    TRUSTED_PROJECT = "trusted_project"
    UNTRUSTED_EXTERNAL = "untrusted_external"


@dataclass(frozen=True, slots=True)
class AgentBudgetPolicy:
    max_model_rounds: int = 6
    max_tool_calls: int = 12
    max_tokens: int = 16_000
    max_execution_seconds: float = 30.0


@dataclass(frozen=True, slots=True)
class AgentDelegationPolicy:
    enabled: bool = False
    max_depth: int = 1
    max_active_subagents: int = 4
    max_total_child_tasks: int = 12
    allowed_targets: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    agent_id: str
    name: str
    description: str
    version: str
    role_prompt: str
    model_reference: str = "default"
    allowed_tools: tuple[str, ...] = ()
    allowed_skills: tuple[str, ...] = ()
    allowed_plugins: tuple[str, ...] = ()
    memory_scope: str = "isolated"
    requested_permissions: tuple[str, ...] = ()
    budget: AgentBudgetPolicy = field(default_factory=AgentBudgetPolicy)
    delegation: AgentDelegationPolicy = field(default_factory=AgentDelegationPolicy)
    output_schema: dict[str, Any] = field(default_factory=dict)
    scope: AgentScope = AgentScope.BUILTIN
    trust_level: AgentTrustLevel = AgentTrustLevel.TRUSTED_SYSTEM
    source_path: Path | None = None
    content_digest: str = ""
    enabled: bool = True
    read_only: bool = True

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "model_reference": self.model_reference,
            "allowed_tools": list(self.allowed_tools),
            "allowed_skills": list(self.allowed_skills),
            "allowed_plugins": list(self.allowed_plugins),
            "requested_permissions": list(self.requested_permissions),
            "delegation_enabled": self.delegation.enabled,
            "read_only": self.read_only,
            "scope": self.scope.value,
            "trust_level": self.trust_level.value,
            "enabled": self.enabled,
            "content_digest": self.content_digest,
        }
