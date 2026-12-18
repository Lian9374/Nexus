"""Agent Definition Loader and Unified Agent Registry."""

import builtins
import hashlib
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from nexus.skills import SkillLoadError, parse_safe_yaml

from .models import (
    AgentBudgetPolicy,
    AgentDefinition,
    AgentDelegationPolicy,
    AgentScope,
    AgentTrustLevel,
)

_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_SCOPE_PRECEDENCE: dict[AgentScope, int] = {
    AgentScope.BUILTIN: 0,
    AgentScope.PROJECT: 1,
    AgentScope.USER: 2,
    AgentScope.PLUGIN: 3,
}


class AgentDefinitionError(ValueError):
    """Raised when an agent YAML specification is invalid."""


class AgentSecurityError(PermissionError):
    """Raised when an untrusted/project agent attempts to shadow a trusted system agent."""


class AgentLoader:
    """Safely loads YAML agent definitions via Nexus's zero-dependency safe YAML parser."""

    def load_file(
        self,
        path: Path,
        *,
        scope: AgentScope,
        trust_level: AgentTrustLevel,
    ) -> AgentDefinition:
        if not path.is_file():
            raise AgentDefinitionError(f"Agent definition file not found: {path}")
        raw_bytes = path.read_bytes()
        try:
            data = parse_safe_yaml(raw_bytes.decode("utf8"))
        except SkillLoadError as exc:
            raise AgentDefinitionError(f"Invalid agent YAML in {path}: {exc}") from exc

        agent_id = str(data.get("id", "")).strip()
        if not agent_id or not _AGENT_ID_RE.match(agent_id):
            raise AgentDefinitionError(f"Invalid agent id: {agent_id!r}")
        name = str(data.get("name", agent_id)).strip()
        description = str(data.get("description", "")).strip()
        version = str(data.get("version", "1.0.0")).strip()
        role_prompt = str(data.get("role_prompt", description)).strip()
        if not role_prompt:
            raise AgentDefinitionError(f"Agent {agent_id!r} requires a non-empty role_prompt")

        model_raw = data.get("model", {})
        model_ref = (
            str(model_raw.get("reference", "default")).strip()
            if isinstance(model_raw, dict)
            else str(model_raw or "default").strip()
        )
        allowed_tools = tuple(str(t) for t in data.get("allowed_tools", []) if str(t).strip())
        allowed_skills = tuple(str(s) for s in data.get("skills", []) if str(s).strip())
        allowed_plugins = tuple(str(p) for p in data.get("plugins", []) if str(p).strip())
        requested_permissions = tuple(
            str(p) for p in data.get("permissions", []) if str(p).strip()
        )
        memory_scope = str(data.get("memory_scope", "isolated")).strip()
        read_only = bool(data.get("read_only", True))

        budget_raw = data.get("budget", {})
        if not isinstance(budget_raw, dict):
            budget_raw = {}
        budget = AgentBudgetPolicy(
            max_model_rounds=int(budget_raw.get("max_model_rounds", 6)),
            max_tool_calls=int(budget_raw.get("max_tool_calls", 12)),
            max_tokens=int(budget_raw.get("max_tokens", 16_000)),
            max_execution_seconds=float(budget_raw.get("max_execution_seconds", 30.0)),
        )

        del_raw = data.get("delegation", {})
        if not isinstance(del_raw, dict):
            del_raw = {}
        delegation = AgentDelegationPolicy(
            enabled=bool(del_raw.get("enabled", False)),
            max_depth=int(del_raw.get("max_depth", 1)),
            max_active_subagents=int(del_raw.get("max_active_subagents", 4)),
            max_total_child_tasks=int(del_raw.get("max_total_child_tasks", 12)),
            allowed_targets=tuple(str(t) for t in del_raw.get("allowed_targets", [])),
        )

        digest = hashlib.sha256(b"agent-v1:" + raw_bytes).hexdigest()
        return AgentDefinition(
            agent_id=agent_id,
            name=name,
            description=description,
            version=version,
            role_prompt=role_prompt,
            model_reference=model_ref,
            allowed_tools=allowed_tools,
            allowed_skills=allowed_skills,
            allowed_plugins=allowed_plugins,
            memory_scope=memory_scope,
            requested_permissions=requested_permissions,
            budget=budget,
            delegation=delegation,
            scope=scope,
            trust_level=trust_level,
            source_path=path.resolve(),
            content_digest=digest,
            enabled=True,
            read_only=read_only,
        )


class AgentRegistry:
    """Discovers, validates, resolves, and protects built-in and extension Agent definitions."""

    def __init__(
        self,
        *,
        builtin_dir: Path | None = None,
        project_dir: Path | None = None,
    ) -> None:
        self.loader = AgentLoader()
        self.builtin_dir = builtin_dir
        self.project_dir = project_dir
        self._agents: dict[str, AgentDefinition] = {}

    def register(self, definition: AgentDefinition) -> AgentDefinition:
        existing = self._agents.get(definition.agent_id)
        if (
            existing is not None
            and existing.trust_level is AgentTrustLevel.TRUSTED_SYSTEM
            and definition.trust_level is not AgentTrustLevel.TRUSTED_SYSTEM
        ):
            raise AgentSecurityError(
                f"Cannot shadow trusted system agent {definition.agent_id!r} with {definition.scope.value} agent"
            )
        self._agents[definition.agent_id] = definition
        return definition

    def discover_directory(
        self,
        root: Path,
        *,
        scope: AgentScope,
        trust_level: AgentTrustLevel,
    ) -> builtins.list[AgentDefinition]:
        if not root.is_dir():
            return []
        loaded: builtins.list[AgentDefinition] = []
        for child in sorted(root.glob("*.yaml")):
            defn = self.loader.load_file(child, scope=scope, trust_level=trust_level)
            loaded.append(self.register(defn))
        return loaded

    def discover(self) -> builtins.list[AgentDefinition]:
        found: builtins.list[AgentDefinition] = []
        if self.builtin_dir is not None:
            found.extend(
                self.discover_directory(
                    self.builtin_dir,
                    scope=AgentScope.BUILTIN,
                    trust_level=AgentTrustLevel.TRUSTED_SYSTEM,
                )
            )
        if self.project_dir is not None:
            found.extend(
                self.discover_directory(
                    self.project_dir,
                    scope=AgentScope.PROJECT,
                    trust_level=AgentTrustLevel.TRUSTED_PROJECT,
                )
            )
        return found

    def get(self, agent_id: str) -> AgentDefinition | None:
        return self._agents.get(agent_id)

    def list(self, *, scope: AgentScope | None = None) -> builtins.list[AgentDefinition]:
        items = list(self._agents.values())
        if scope is not None:
            items = [a for a in items if a.scope is scope]
        items.sort(key=lambda a: (_SCOPE_PRECEDENCE.get(a.scope, 99), a.agent_id))
        return items

    def enable(self, agent_id: str) -> AgentDefinition:
        defn = self._agents.get(agent_id)
        if defn is None:
            raise KeyError(f"Unknown agent: {agent_id}")
        updated = replace(defn, enabled=True)
        self._agents[agent_id] = updated
        return updated

    def disable(self, agent_id: str) -> AgentDefinition:
        defn = self._agents.get(agent_id)
        if defn is None:
            raise KeyError(f"Unknown agent: {agent_id}")
        updated = replace(defn, enabled=False)
        self._agents[agent_id] = updated
        return updated

    def inspect(self, agent_id: str) -> dict[str, Any]:
        defn = self._agents.get(agent_id)
        if defn is None:
            raise KeyError(f"Unknown agent: {agent_id}")
        return {
            **defn.to_summary_dict(),
            "role_prompt": defn.role_prompt,
            "memory_scope": defn.memory_scope,
            "budget": {
                "max_model_rounds": defn.budget.max_model_rounds,
                "max_tool_calls": defn.budget.max_tool_calls,
                "max_tokens": defn.budget.max_tokens,
                "max_execution_seconds": defn.budget.max_execution_seconds,
            },
            "delegation": {
                "enabled": defn.delegation.enabled,
                "max_depth": defn.delegation.max_depth,
                "max_active_subagents": defn.delegation.max_active_subagents,
                "max_total_child_tasks": defn.delegation.max_total_child_tasks,
                "allowed_targets": list(defn.delegation.allowed_targets),
            },
        }

    def resolve(
        self,
        *,
        required_tools: frozenset[str] = frozenset(),
        read_only_only: bool = False,
    ) -> builtins.list[AgentDefinition]:
        matches: builtins.list[AgentDefinition] = []
        for agent in self.list():
            if not agent.enabled:
                continue
            if read_only_only and not agent.read_only:
                continue
            if required_tools and not required_tools.issubset(set(agent.allowed_tools)):
                continue
            matches.append(agent)
        return matches
