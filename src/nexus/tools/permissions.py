"""Deterministic permissions derived from an authenticated server-side run grant."""

from dataclasses import dataclass, field

from nexus.contracts import PermissionDecision
from nexus.core.tools import EffectClass
from nexus.core.wire import RunContext

from .registry import RegisteredTool, ToolRegistry, ToolSnapshot


@dataclass(frozen=True, slots=True)
class RunGrant:
    context: RunContext
    actor: str
    tenant: str
    allow: frozenset[str]
    deny: frozenset[str] = field(default_factory=frozenset)
    namespaces: frozenset[str] = frozenset({"builtin"})
    roles: frozenset[str] = field(default_factory=frozenset)
    approvals: frozenset[str] = field(default_factory=frozenset)
    domains: frozenset[str] = field(default_factory=frozenset)
    allow_effects: frozenset[EffectClass] = frozenset({EffectClass.READ_ONLY})
    model_tools: bool = True


class PermissionEngine:
    def decide(self, entry: RegisteredTool, grant: RunGrant) -> PermissionDecision:
        name = entry.definition.name
        policy = entry.policy
        if (
            name not in grant.allow
            or name in grant.deny
            or policy.namespace not in grant.namespaces
            or entry.definition.effect not in grant.allow_effects
            or (policy.role and policy.role not in grant.roles)
            or (policy.domain and policy.domain not in grant.domains)
            or (policy.tenants and grant.tenant not in policy.tenants)
            or not grant.model_tools
        ):
            return PermissionDecision.DENY
        if policy.approval and name not in grant.approvals:
            return PermissionDecision.REQUIRE_APPROVAL
        return PermissionDecision.ALLOW

    def discover(self, registry: ToolRegistry, grant: RunGrant) -> ToolSnapshot:
        return registry.snapshot(
            tuple(
                item
                for item in registry.available()
                if self.decide(item, grant) is PermissionDecision.ALLOW
            )
        )
