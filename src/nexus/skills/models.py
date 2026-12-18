"""Skill data models, activation records, and progressive disclosure metrics."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class SkillStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    VALIDATED = "VALIDATED"
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"
    INVALID = "INVALID"
    INCOMPATIBLE = "INCOMPATIBLE"
    QUARANTINED = "QUARANTINED"


class SkillScope(StrEnum):
    BUILTIN = "builtin"
    USER = "user"
    PROJECT = "project"
    AGENT = "agent"
    EXTERNAL = "external"


class SkillTrustLevel(StrEnum):
    TRUSTED_SYSTEM = "TRUSTED_SYSTEM"
    TRUSTED_PROJECT = "TRUSTED_PROJECT"
    UNTRUSTED_EXTERNAL = "UNTRUSTED_EXTERNAL"


class SkillActivationStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    VALIDATED = "VALIDATED"
    ACTIVATED = "ACTIVATED"
    ACTIVE = "ACTIVE"
    DEACTIVATED = "DEACTIVATED"


class DisclosureLevel(StrEnum):
    LEVEL_1_METADATA = "LEVEL_1_METADATA"
    LEVEL_2_INSTRUCTIONS = "LEVEL_2_INSTRUCTIONS"
    LEVEL_3_RESOURCES = "LEVEL_3_RESOURCES"


@dataclass(frozen=True, slots=True)
class SkillActivationPolicy:
    manual: bool = True
    automatic: bool = True
    allow_partial_tools: bool = False


@dataclass(frozen=True, slots=True)
class SkillDefinition:
    skill_id: str
    namespace: str
    name: str
    description: str
    version: str
    source: str
    source_path: Path
    scope: SkillScope
    content_digest: str
    required_tools: tuple[str, ...] = ()
    requested_permissions: tuple[str, ...] = ()
    activation_policy: SkillActivationPolicy = field(default_factory=SkillActivationPolicy)
    resource_references: tuple[str, ...] = ()
    trust_level: SkillTrustLevel = SkillTrustLevel.UNTRUSTED_EXTERNAL
    status: SkillStatus = SkillStatus.DISCOVERED
    validation_errors: tuple[str, ...] = ()

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "namespace": self.namespace,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "scope": self.scope.value,
            "trust_level": self.trust_level.value,
            "status": self.status.value,
            "required_tools": list(self.required_tools),
            "requested_permissions": list(self.requested_permissions),
            "resources": list(self.resource_references),
            "content_digest": self.content_digest,
        }


@dataclass(frozen=True, slots=True)
class LoadedSkillResource:
    relative_path: str
    content: str
    estimated_tokens: int
    content_digest: str


@dataclass(frozen=True, slots=True)
class SkillActivation:
    activation_id: str
    skill_id: str
    skill_version: str
    content_digest: str
    session_id: str
    run_id: str | None
    activation_source: str  # manual | model | agent_default | rule
    activation_reason: str
    granted_capabilities: tuple[str, ...]
    loaded_resources: tuple[str, ...] = ()
    missing_tools: tuple[str, ...] = ()
    activated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: SkillActivationStatus = SkillActivationStatus.ACTIVE
    pinned_instructions: str = ""
    instructions_tokens: int = 0


@dataclass(frozen=True, slots=True)
class SkillDiscoveryCandidate:
    skill_id: str
    name: str
    description: str
    score: float
    matched_terms: tuple[str, ...]
    required_tools: tuple[str, ...]
    missing_tools: tuple[str, ...]
    scope: SkillScope
    trust_level: SkillTrustLevel


@dataclass(slots=True)
class SkillMetrics:
    metadata_tokens: int = 0
    instructions_tokens: int = 0
    resource_tokens: int = 0
    active_skill_count: int = 0
    discovery_count: int = 0
    activation_count: int = 0
    rejected_activations: int = 0
    resource_loads: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "metadata_tokens": self.metadata_tokens,
            "instructions_tokens": self.instructions_tokens,
            "resource_tokens": self.resource_tokens,
            "active_skill_count": self.active_skill_count,
            "discovery_count": self.discovery_count,
            "activation_count": self.activation_count,
            "rejected_activations": self.rejected_activations,
            "resource_loads": self.resource_loads,
        }
