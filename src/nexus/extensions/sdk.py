"""Minimal, stable Developer SDK for authoring Nexus Skills and Lifecycle Hooks outside core."""

from dataclasses import dataclass
from pathlib import Path

from nexus.hooks import (
    HookContext,
    HookDecision,
    HookDefinition,
    HookEventType,
    HookFailurePolicy,
    HookHandler,
    HookRegistry,
    HookResult,
    HookTrustTier,
)
from nexus.mcp import (
    MCPClientManager,
    MCPEffectClassification,
    MCPServerConfig,
    MCPTransportType,
    MCPTrustLevel,
)
from nexus.plugins import (
    AgentCapabilityScope,
    PluginError,
    PluginLoader,
    PluginManifest,
    PluginRecord,
    PluginRegistry,
    PluginSecurityError,
    PluginStatus,
)
from nexus.skills import (
    SkillDefinition,
    SkillLoader,
    SkillLoadError,
    SkillRegistry,
    SkillScope,
    SkillStatus,
    SkillTrustLevel,
)


@dataclass(frozen=True, slots=True)
class SkillValidationReport:
    valid: bool
    skill_id: str
    version: str
    content_digest: str
    errors: tuple[str, ...] = ()


def validate_skill_package(skill_dir: Path) -> SkillValidationReport:
    """Validate an external skill package directory without activating it."""
    loader = SkillLoader()
    try:
        definition = loader.load_definition(
            skill_dir,
            scope=SkillScope.EXTERNAL,
            trust_level=SkillTrustLevel.UNTRUSTED_EXTERNAL,
            source="sdk-validation",
        )
    except SkillLoadError as exc:
        return SkillValidationReport(
            valid=False,
            skill_id=f"external:{skill_dir.name}",
            version="0.0.0",
            content_digest="",
            errors=(str(exc),),
        )
    return SkillValidationReport(
        valid=definition.status is SkillStatus.VALIDATED,
        skill_id=definition.skill_id,
        version=definition.version,
        content_digest=definition.content_digest,
        errors=definition.validation_errors,
    )


def register_extension_skill(
    registry: SkillRegistry,
    skill_dir: Path,
    *,
    enable: bool = False,
) -> SkillDefinition:
    """Register an external skill package into a SkillRegistry (untrusted by default)."""
    definition = registry.loader.load_definition(
        skill_dir,
        scope=SkillScope.EXTERNAL,
        trust_level=SkillTrustLevel.UNTRUSTED_EXTERNAL,
        source=f"extension:{skill_dir.name}",
    )
    return registry.register(definition, enable=enable)


def register_extension_hook(
    registry: HookRegistry,
    *,
    hook_id: str,
    name: str,
    event_types: tuple[HookEventType, ...],
    handler: HookHandler,
    priority: int = 100,
    failure_policy: HookFailurePolicy = HookFailurePolicy.FAIL_OPEN,
    timeout_ms: int = 500,
    description: str = "",
) -> HookDefinition:
    """Register a third-party extension hook.

    Extensions are strictly scoped to HookTrustTier.USER (never CORE_SECURITY) and
    are always disableable by operators.
    """
    definition = HookDefinition(
        hook_id=hook_id,
        name=name,
        event_types=event_types,
        handler=handler,
        priority=priority,
        trust_tier=HookTrustTier.USER,
        failure_policy=failure_policy,
        timeout_ms=timeout_ms,
        enabled=True,
        disableable=True,
        source="external-extension",
        description=description,
    )
    return registry.register(definition)


@dataclass(frozen=True, slots=True)
class PluginValidationReport:
    valid: bool
    plugin_id: str
    version: str
    content_digest: str
    errors: tuple[str, ...] = ()


def validate_plugin_package(plugin_dir: Path) -> PluginValidationReport:
    """Validate a local Nexus plugin directory without installing or enabling it."""
    loader = PluginLoader()
    try:
        manifest = loader.load_manifest(plugin_dir)
    except (PluginError, PluginSecurityError) as exc:
        return PluginValidationReport(
            valid=False,
            plugin_id=plugin_dir.name,
            version="0.0.0",
            content_digest="",
            errors=(str(exc),),
        )
    return PluginValidationReport(
        valid=len(manifest.validation_errors) == 0,
        plugin_id=manifest.plugin_id,
        version=manifest.version,
        content_digest=manifest.content_digest,
        errors=manifest.validation_errors,
    )


__all__ = [
    "AgentCapabilityScope",
    "HookContext",
    "HookDecision",
    "HookDefinition",
    "HookEventType",
    "HookFailurePolicy",
    "HookHandler",
    "HookRegistry",
    "HookResult",
    "MCPClientManager",
    "MCPEffectClassification",
    "MCPServerConfig",
    "MCPTransportType",
    "MCPTrustLevel",
    "PluginManifest",
    "PluginRecord",
    "PluginRegistry",
    "PluginStatus",
    "PluginValidationReport",
    "SkillDefinition",
    "SkillRegistry",
    "SkillValidationReport",
    "register_extension_hook",
    "register_extension_skill",
    "validate_plugin_package",
    "validate_skill_package",
]
