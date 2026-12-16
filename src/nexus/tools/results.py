"""Normalize untrusted outputs and keep large result data tenant-scoped."""

from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from nexus.core.wire import JsonValue

from .schema import ShapeLimits, encode


@dataclass(frozen=True, slots=True)
class Artifact:
    tenant: str
    session: str
    actor: str
    data: bytes


class ArtifactStore:
    def __init__(self, capacity_bytes: int = 500_000) -> None:
        self._maximum = capacity_bytes
        self._used = 0
        self._items: dict[str, Artifact] = {}

    def put(self, tenant: str, session: str, actor: str, data: bytes) -> str | None:
        if self._used + len(data) > self._maximum:
            return None
        reference = "artifact-" + uuid4().hex
        self._items[reference] = Artifact(tenant, session, actor, data)
        self._used += len(data)
        return reference

    def read(self, ref: str, *, tenant: str, session: str, actor: str) -> bytes | None:
        item = self._items.get(ref)
        if item is None or (item.tenant, item.session, item.actor) != (tenant, session, actor):
            return None
        return item.data


class ArtifactWriter(Protocol):
    def put(self, tenant: str, session: str, actor: str, data: bytes) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Normalized:
    content: dict[str, JsonValue]
    size: int
    truncated: bool
    artifact_ref: str | None = None


class ResultNormalizer:
    def __init__(self, inline: int = 4096, *, artifacts: ArtifactWriter | None = None) -> None:
        if inline < 512:
            raise ValueError("Inline result size must allow the result envelope")
        self.inline = inline
        self.artifacts = artifacts
        self.limits = ShapeLimits(
            max_bytes=262_144, max_string=130_000, max_nodes=8192, max_items=2048
        )

    def normalize(self, value: JsonValue, *, tenant: str, session: str, actor: str) -> Normalized:
        raw = self.limits.inspect(value)
        if value is None:
            data: dict[str, JsonValue] = {}
        elif isinstance(value, dict):
            data = value
        elif isinstance(value, str):
            data = {"text": value}
        else:
            data = {"value": value}
        if len(encode(data)) <= self.inline:
            return Normalized(data, len(raw), False)
        ref = self.artifacts.put(tenant, session, actor, raw) if self.artifacts else None
        # Preview is bounded before JSON escaping; no malformed JSON slicing.
        preview = raw[: min(256, self.inline // 10)].decode("utf-8", errors="ignore")
        return Normalized(
            {"truncated": True, "preview": preview, "artifact_ref": ref, "untrusted": True},
            len(raw),
            True,
            ref,
        )
