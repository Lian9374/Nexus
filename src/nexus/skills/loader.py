"""Deterministic, security-hardened Skill package loader and safe YAML parser."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nexus.context.budget import ConservativeTokenCounter

from .models import (
    LoadedSkillResource,
    SkillActivationPolicy,
    SkillDefinition,
    SkillScope,
    SkillStatus,
    SkillTrustLevel,
)

_COUNTER = ConservativeTokenCounter()

MAX_SKILL_FILE_BYTES = 64_000
MAX_RESOURCE_FILE_BYTES = 32_000
MAX_RESOURCES_PER_SKILL = 16
MAX_TOTAL_SKILL_TOKENS = 8_000

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_UNSAFE_YAML_RE = re.compile(r"(^|\s)!![a-zA-Z0-9_./-]+")
_WINDOWS_DRIVE_RE = re.compile(r"^[a-zA-Z]:")


class SkillLoadError(ValueError):
    """Raised when a skill package violates format or security rules."""


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if _UNSAFE_YAML_RE.search(val):
        raise SkillLoadError("Unsafe YAML tag rejected")
    if (val.startswith('"') and val.endswith('"')) or (
        val.startswith("'") and val.endswith("'")
    ):
        return val[1:-1]
    lower = val.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "~"}:
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    return val


def parse_safe_yaml(text: str, *, max_bytes: int = MAX_SKILL_FILE_BYTES) -> dict[str, Any]:
    """Parse a strict, safe YAML subset (mappings, nested mappings, lists, folded strings).

    Rejects YAML tags (e.g. !!python/...), anchors/aliases, and oversized inputs.
    """
    if len(text.encode("utf8")) > max_bytes:
        raise SkillLoadError("YAML content exceeds maximum allowed size")
    if _UNSAFE_YAML_RE.search(text):
        raise SkillLoadError("Unsafe YAML tag rejected")

    lines = text.splitlines()
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any] | list[Any], str | None]] = [(-1, root, None)]

    i = 0
    while i < len(lines):
        raw_line = lines[i]
        stripped = raw_line.strip()
        i += 1
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if "\t" in raw_line[:indent]:
            raise SkillLoadError("Tab indentation is not allowed in skill YAML")

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()

        _, container, active_key = stack[-1]

        if stripped.startswith("- "):
            item_text = stripped[2:].strip()
            if isinstance(container, dict):
                if active_key is None:
                    raise SkillLoadError("Unexpected list item without key")
                target_list = container.get(active_key)
                if not isinstance(target_list, list):
                    target_list = []
                    container[active_key] = target_list
                target_list.append(_parse_scalar(item_text))
                stack.append((indent, target_list, None))
            elif isinstance(container, list):
                container.append(_parse_scalar(item_text))
            continue

        if ":" not in stripped:
            # Continuation of a multiline plain scalar on the parent mapping key
            if isinstance(container, dict) and active_key and isinstance(container.get(active_key), str):
                prev = str(container[active_key])
                container[active_key] = (prev + " " + stripped).strip()
                continue
            raise SkillLoadError(f"Malformed YAML line: {stripped!r}")

        key_part, _, value_part = stripped.partition(":")
        key = key_part.strip()
        if not key:
            raise SkillLoadError("Empty YAML key")
        val_raw = value_part.strip()

        if not isinstance(container, dict):
            # Pop back to nearest dict container
            while len(stack) > 1 and not isinstance(stack[-1][1], dict):
                stack.pop()
            _, container, _ = stack[-1]
            if not isinstance(container, dict):
                raise SkillLoadError("Invalid YAML nesting")

        if val_raw == "":
            # Could be nested dict or list on following indented lines
            nested: dict[str, Any] = {}
            # Peek next non-empty line to see if it's a list
            j = i
            is_list = False
            while j < len(lines):
                nxt = lines[j].strip()
                if not nxt or nxt.startswith("#"):
                    j += 1
                    continue
                nxt_indent = len(lines[j]) - len(lines[j].lstrip(" "))
                if nxt_indent > indent and nxt.startswith("- "):
                    is_list = True
                break
            if is_list:
                new_list: list[Any] = []
                container[key] = new_list
                stack.append((indent, new_list, None))
            else:
                container[key] = nested
                stack.append((indent, nested, None))
        elif val_raw in {">", "|"}:
            block_lines: list[str] = []
            while i < len(lines):
                b_raw = lines[i]
                b_stripped = b_raw.strip()
                if not b_stripped:
                    block_lines.append("")
                    i += 1
                    continue
                b_indent = len(b_raw) - len(b_raw.lstrip(" "))
                if b_indent <= indent:
                    break
                block_lines.append(b_stripped)
                i += 1
            joiner = " " if val_raw == ">" else "\n"
            container[key] = joiner.join(line for line in block_lines if line).strip()
            stack[-1] = (stack[-1][0], container, key)
        else:
            container[key] = _parse_scalar(val_raw)
            stack[-1] = (stack[-1][0], container, key)

    return root


def split_frontmatter(markdown_text: str) -> tuple[dict[str, Any], str]:
    """Split YAML frontmatter from SKILL.md body."""
    normalized = markdown_text.replace("\r\n", "\n").lstrip("\ufeff")
    if not normalized.startswith("---\n"):
        raise SkillLoadError("SKILL.md must begin with YAML frontmatter delimited by '---'")
    end_idx = normalized.find("\n---", 4)
    if end_idx == -1:
        raise SkillLoadError("SKILL.md frontmatter is missing closing '---'")
    fm_text = normalized[4:end_idx]
    body = normalized[end_idx + 4 :].lstrip("\n")
    frontmatter = parse_safe_yaml(fm_text)
    return frontmatter, body


@dataclass(frozen=True, slots=True)
class SkillLoaderLimits:
    max_skill_file_bytes: int = MAX_SKILL_FILE_BYTES
    max_resource_file_bytes: int = MAX_RESOURCE_FILE_BYTES
    max_resources_per_skill: int = MAX_RESOURCES_PER_SKILL
    max_total_tokens: int = MAX_TOTAL_SKILL_TOKENS


class SkillLoader:
    """Loads, validates, and safely reads skill packages and their resources."""

    def __init__(self, limits: SkillLoaderLimits | None = None) -> None:
        self.limits = limits or SkillLoaderLimits()

    @staticmethod
    def resolve_safe_path(skill_root: Path, relative_ref: str) -> Path:
        """Resolve a relative resource path strictly inside skill_root; blocks traversal & symlinks."""
        if not relative_ref or "\x00" in relative_ref:
            raise SkillLoadError("Empty or invalid resource path")
        if relative_ref.startswith(("/", "\\")) or _WINDOWS_DRIVE_RE.match(relative_ref):
            raise SkillLoadError(f"Absolute resource path rejected: {relative_ref}")
        parts = Path(relative_ref).parts
        if any(part == ".." for part in parts):
            raise SkillLoadError(f"Path traversal rejected: {relative_ref}")

        root_resolved = skill_root.resolve(strict=True)
        candidate = skill_root / relative_ref
        if candidate.is_symlink():
            target_resolved = candidate.resolve(strict=True)
            if not target_resolved.is_relative_to(root_resolved):
                raise SkillLoadError(f"Symlink escape rejected: {relative_ref}")
        candidate_resolved = candidate.resolve(strict=True)
        if not candidate_resolved.is_relative_to(root_resolved):
            raise SkillLoadError(f"Resource escapes skill directory: {relative_ref}")
        if not candidate_resolved.is_file():
            raise SkillLoadError(f"Resource is not a file: {relative_ref}")
        return candidate_resolved

    def _compute_digest(self, skill_md_bytes: bytes, config_bytes: bytes) -> str:
        h = hashlib.sha256()
        h.update(b"skill-v1:")
        h.update(skill_md_bytes)
        h.update(b"\x00")
        h.update(config_bytes)
        return h.hexdigest()

    def load_definition(
        self,
        skill_dir: Path,
        *,
        scope: SkillScope,
        trust_level: SkillTrustLevel,
        source: str,
    ) -> SkillDefinition:
        """Load SKILL.md and optional nexus.skill.yaml without loading Level 3 resources."""
        errors: list[str] = []
        skill_md_path = skill_dir / "SKILL.md"
        if not skill_md_path.is_file():
            raise SkillLoadError(f"Missing SKILL.md in {skill_dir}")

        # Ensure SKILL.md itself is not a symlink escaping skill_dir
        self.resolve_safe_path(skill_dir, "SKILL.md")

        raw_bytes = skill_md_path.read_bytes()
        if len(raw_bytes) > self.limits.max_skill_file_bytes:
            raise SkillLoadError(
                f"SKILL.md exceeds max size ({len(raw_bytes)} > {self.limits.max_skill_file_bytes})"
            )

        text = raw_bytes.decode("utf8")
        frontmatter, body = split_frontmatter(text)
        name = str(frontmatter.get("name", "")).strip()
        description = str(frontmatter.get("description", "")).strip()
        if not name or not _NAME_RE.match(name):
            errors.append(f"Invalid skill name: {name!r}")
        if not description:
            errors.append("Missing skill description")
        if not body.strip():
            errors.append("Empty SKILL.md instructions body")

        config_path = skill_dir / "nexus.skill.yaml"
        config_bytes = b""
        config: dict[str, Any] = {}
        if config_path.exists():
            self.resolve_safe_path(skill_dir, "nexus.skill.yaml")
            config_bytes = config_path.read_bytes()
            if len(config_bytes) > self.limits.max_skill_file_bytes:
                errors.append("nexus.skill.yaml exceeds max file size")
            else:
                config = parse_safe_yaml(config_bytes.decode("utf8"))

        version = str(config.get("version", frontmatter.get("version", "1.0.0"))).strip()
        required_tools = tuple(str(t) for t in config.get("required_tools", []) if str(t).strip())
        requested_permissions = tuple(
            str(p) for p in config.get("requested_permissions", []) if str(p).strip()
        )
        activation_raw = config.get("activation", {})
        if not isinstance(activation_raw, dict):
            activation_raw = {}
        activation_policy = SkillActivationPolicy(
            manual=bool(activation_raw.get("manual", True)),
            automatic=bool(activation_raw.get("automatic", True)),
            allow_partial_tools=bool(activation_raw.get("allow_partial_tools", False)),
        )

        raw_resources = config.get("resources", [])
        if not isinstance(raw_resources, list):
            errors.append("resources must be a list")
            raw_resources = []
        if len(raw_resources) > self.limits.max_resources_per_skill:
            errors.append(
                f"Too many declared resources ({len(raw_resources)} > {self.limits.max_resources_per_skill})"
            )
            raw_resources = raw_resources[: self.limits.max_resources_per_skill]

        validated_resources: list[str] = []
        for ref in raw_resources:
            ref_str = str(ref).strip()
            try:
                self.resolve_safe_path(skill_dir, ref_str)
                validated_resources.append(ref_str)
            except SkillLoadError as exc:
                errors.append(str(exc))

        digest = self._compute_digest(raw_bytes, config_bytes)
        namespace = scope.value
        skill_id = f"{namespace}:{name or skill_dir.name}"
        status = SkillStatus.INVALID if errors else SkillStatus.VALIDATED

        return SkillDefinition(
            skill_id=skill_id,
            namespace=namespace,
            name=name or skill_dir.name,
            description=description,
            version=version,
            source=source,
            source_path=skill_dir.resolve(),
            scope=scope,
            content_digest=digest,
            required_tools=required_tools,
            requested_permissions=requested_permissions,
            activation_policy=activation_policy,
            resource_references=tuple(validated_resources),
            trust_level=trust_level,
            status=status,
            validation_errors=tuple(errors),
        )

    def load_instructions(self, definition: SkillDefinition) -> tuple[str, int]:
        """Level 2 load: return SKILL.md body text and estimated tokens. Never executes scripts."""
        skill_md_path = self.resolve_safe_path(definition.source_path, "SKILL.md")
        raw_bytes = skill_md_path.read_bytes()
        if len(raw_bytes) > self.limits.max_skill_file_bytes:
            raise SkillLoadError("SKILL.md exceeds max size")
        _, body = split_frontmatter(raw_bytes.decode("utf8"))
        tokens = _COUNTER.count_text(body).conservative_value
        if tokens > self.limits.max_total_tokens:
            raise SkillLoadError("Skill instructions exceed token limit")
        return body, tokens

    def load_resource(
        self, definition: SkillDefinition, relative_path: str
    ) -> LoadedSkillResource:
        """Level 3 load: safely read one resource file as data only (never executes scripts)."""
        resolved = self.resolve_safe_path(definition.source_path, relative_path)
        raw_bytes = resolved.read_bytes()
        if len(raw_bytes) > self.limits.max_resource_file_bytes:
            raise SkillLoadError(
                f"Resource exceeds max size ({len(raw_bytes)} > {self.limits.max_resource_file_bytes})"
            )
        content = raw_bytes.decode("utf8")
        tokens = _COUNTER.count_text(content).conservative_value
        digest = hashlib.sha256(raw_bytes).hexdigest()
        return LoadedSkillResource(
            relative_path=relative_path,
            content=content,
            estimated_tokens=tokens,
            content_digest=digest,
        )
