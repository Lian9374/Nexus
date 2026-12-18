"""Unified Skill Registry with namespace conflict protection and safe reload."""

import builtins
from dataclasses import replace
from pathlib import Path

from .loader import SkillLoader, SkillLoadError
from .models import SkillDefinition, SkillScope, SkillStatus, SkillTrustLevel

_SCOPE_PRECEDENCE: dict[SkillScope, int] = {
    SkillScope.BUILTIN: 0,
    SkillScope.AGENT: 1,
    SkillScope.PROJECT: 2,
    SkillScope.USER: 3,
    SkillScope.EXTERNAL: 4,
}


class SkillConflictError(ValueError):
    """Raised when an untrusted/project skill attempts to shadow a trusted system skill."""


class SkillRegistry:
    """Discovers, validates, enables/disables, and inspects skills across scopes."""

    def __init__(
        self,
        *,
        loader: SkillLoader | None = None,
        builtin_dir: Path | None = None,
        project_dir: Path | None = None,
        user_dir: Path | None = None,
    ) -> None:
        self.loader = loader or SkillLoader()
        self.builtin_dir = builtin_dir
        self.project_dir = project_dir
        self.user_dir = user_dir
        self._skills: dict[str, SkillDefinition] = {}
        self._conflicts: list[dict[str, str]] = []

    @property
    def conflicts(self) -> tuple[dict[str, str], ...]:
        return tuple(self._conflicts)

    def register(self, definition: SkillDefinition, *, enable: bool = True) -> SkillDefinition:
        # Check for untrusted/project skill trying to shadow a trusted built-in skill by short name
        for existing in self._skills.values():
            if (
                existing.name == definition.name
                and existing.skill_id != definition.skill_id
                and existing.trust_level is SkillTrustLevel.TRUSTED_SYSTEM
                and definition.trust_level is not SkillTrustLevel.TRUSTED_SYSTEM
            ):
                self._conflicts.append(
                    {
                        "name": definition.name,
                        "existing_skill_id": existing.skill_id,
                        "shadowing_skill_id": definition.skill_id,
                        "action": "NAMESPACE_ISOLATED",
                    }
                )
        final_status = definition.status
        if definition.status is SkillStatus.VALIDATED and enable:
            final_status = SkillStatus.ENABLED
        stored = replace(definition, status=final_status)
        self._skills[stored.skill_id] = stored
        return stored

    def discover_directory(
        self,
        root: Path,
        *,
        scope: SkillScope,
        trust_level: SkillTrustLevel,
        source: str,
        enable_valid: bool = True,
    ) -> builtins.list[SkillDefinition]:
        if not root.is_dir():
            return []
        found: builtins.list[SkillDefinition] = []
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            if not (child / "SKILL.md").exists():
                continue
            try:
                definition = self.loader.load_definition(
                    child, scope=scope, trust_level=trust_level, source=source
                )
            except SkillLoadError as exc:
                definition = SkillDefinition(
                    skill_id=f"{scope.value}:{child.name}",
                    namespace=scope.value,
                    name=child.name,
                    description="",
                    version="0.0.0",
                    source=source,
                    source_path=child.resolve(),
                    scope=scope,
                    content_digest="",
                    trust_level=trust_level,
                    status=SkillStatus.INVALID,
                    validation_errors=(str(exc),),
                )
            stored = self.register(definition, enable=enable_valid)
            found.append(stored)
        return found

    def discover(self) -> builtins.list[SkillDefinition]:
        """Discover skills across configured built-in, project, and user roots."""
        discovered: builtins.list[SkillDefinition] = []
        if self.builtin_dir is not None:
            discovered.extend(
                self.discover_directory(
                    self.builtin_dir,
                    scope=SkillScope.BUILTIN,
                    trust_level=SkillTrustLevel.TRUSTED_SYSTEM,
                    source="builtin",
                    enable_valid=True,
                )
            )
        if self.project_dir is not None:
            discovered.extend(
                self.discover_directory(
                    self.project_dir,
                    scope=SkillScope.PROJECT,
                    trust_level=SkillTrustLevel.TRUSTED_PROJECT,
                    source="project",
                    enable_valid=True,
                )
            )
        if self.user_dir is not None:
            discovered.extend(
                self.discover_directory(
                    self.user_dir,
                    scope=SkillScope.USER,
                    trust_level=SkillTrustLevel.UNTRUSTED_EXTERNAL,
                    source="user",
                    enable_valid=False,  # User/external skills require explicit enable
                )
            )
        return discovered

    def reload(self) -> builtins.list[SkillDefinition]:
        """Re-discover skills without mutating already-pinned active SkillActivation records."""
        self._skills.clear()
        self._conflicts.clear()
        return self.discover()

    def list(
        self,
        *,
        status: SkillStatus | None = None,
        scope: SkillScope | None = None,
    ) -> builtins.list[SkillDefinition]:
        items = list(self._skills.values())
        if status is not None:
            items = [s for s in items if s.status is status]
        if scope is not None:
            items = [s for s in items if s.scope is scope]
        items.sort(key=lambda s: (_SCOPE_PRECEDENCE.get(s.scope, 99), s.skill_id))
        return items

    def get(self, identifier: str) -> SkillDefinition | None:
        """Lookup by exact namespaced skill_id, or by short name with trusted-first precedence."""
        if identifier in self._skills:
            return self._skills[identifier]
        matches = [s for s in self._skills.values() if s.name == identifier]
        if not matches:
            return None
        matches.sort(key=lambda s: _SCOPE_PRECEDENCE.get(s.scope, 99))
        return matches[0]

    def validate(self, identifier: str) -> SkillDefinition:
        skill = self.get(identifier)
        if skill is None:
            raise KeyError(f"Unknown skill: {identifier}")
        reloaded = self.loader.load_definition(
            skill.source_path,
            scope=skill.scope,
            trust_level=skill.trust_level,
            source=skill.source,
        )
        self._skills[reloaded.skill_id] = reloaded
        return reloaded

    def enable(self, identifier: str) -> SkillDefinition:
        skill = self.get(identifier)
        if skill is None:
            raise KeyError(f"Unknown skill: {identifier}")
        if skill.status in {SkillStatus.INVALID, SkillStatus.INCOMPATIBLE, SkillStatus.QUARANTINED}:
            raise ValueError(f"Cannot enable skill in status {skill.status.value}: {skill.skill_id}")
        updated = replace(skill, status=SkillStatus.ENABLED)
        self._skills[updated.skill_id] = updated
        return updated

    def disable(self, identifier: str) -> SkillDefinition:
        skill = self.get(identifier)
        if skill is None:
            raise KeyError(f"Unknown skill: {identifier}")
        updated = replace(skill, status=SkillStatus.DISABLED)
        self._skills[updated.skill_id] = updated
        return updated

    def quarantine(self, identifier: str, reason: str) -> SkillDefinition:
        skill = self.get(identifier)
        if skill is None:
            raise KeyError(f"Unknown skill: {identifier}")
        updated = replace(
            skill,
            status=SkillStatus.QUARANTINED,
            validation_errors=(*skill.validation_errors, reason),
        )
        self._skills[updated.skill_id] = updated
        return updated

    def inspect(self, identifier: str) -> dict[str, object]:
        skill = self.get(identifier)
        if skill is None:
            raise KeyError(f"Unknown skill: {identifier}")
        return {
            **skill.to_metadata_dict(),
            "source": skill.source,
            "source_path": str(skill.source_path),
            "activation_policy": {
                "manual": skill.activation_policy.manual,
                "automatic": skill.activation_policy.automatic,
                "allow_partial_tools": skill.activation_policy.allow_partial_tools,
            },
            "validation_errors": list(skill.validation_errors),
        }
