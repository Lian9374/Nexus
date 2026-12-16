"""Model-safe discovery snapshots bound to immutable registered definitions."""

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from uuid import uuid4

from nexus.core.tools import EffectClass, ToolDefinition, ToolStatus

from .schema import Schema, ShapeLimits, fingerprint
from .types import ExecutionPolicy, ToolFault, ToolImplementation

_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


@dataclass(frozen=True, slots=True)
class RegisteredTool:
    definition: ToolDefinition
    implementation: ToolImplementation
    policy: ExecutionPolicy
    generation: str
    fingerprint: str
    inputs: Schema
    outputs: Schema | None


@dataclass(frozen=True, slots=True)
class Pin:
    version: str
    generation: str
    fingerprint: str


@dataclass(frozen=True, slots=True)
class ToolSnapshot:
    reference: str
    pins: Mapping[str, Pin]
    tools: tuple[ToolDefinition, ...]


DEFAULT_SHAPE_LIMITS = ShapeLimits()
DEFAULT_POLICY = ExecutionPolicy()


class ToolRegistry:
    def __init__(self, *, limits: ShapeLimits = DEFAULT_SHAPE_LIMITS) -> None:
        self.limits = limits
        self._entries: dict[str, RegisteredTool] = {}
        self._disabled: set[str] = set()

    def register(
        self,
        definition: ToolDefinition,
        implementation: ToolImplementation,
        *,
        policy: ExecutionPolicy = DEFAULT_POLICY,
        replace: bool = False,
    ) -> RegisteredTool:
        name = definition.name
        declared = getattr(implementation, "declared_effect", None)
        if declared is not None and declared is not definition.effect:
            raise ToolFault("TOOL_IMPLEMENTATION_EFFECT_MISMATCH", ToolStatus.DENIED)

        if (
            not _NAME.fullmatch(name)
            or not _NAME.fullmatch(policy.namespace)
            or (policy.namespace != "builtin" and not name.startswith(policy.namespace + "__"))
            or not callable(getattr(implementation, "execute", None))
            or not 1 <= policy.attempts <= 5
            or not math.isfinite(policy.retry_delay)
            or policy.retry_delay < 0
            or not math.isfinite(policy.queue_timeout)
            or policy.queue_timeout <= 0
            or definition.effect is not EffectClass.READ_ONLY
            and policy.attempts != 1
        ):
            raise ToolFault("TOOL_REGISTRATION_INVALID", ToolStatus.DENIED)
        previous = self._entries.get(name)
        if previous and (
            not replace
            or previous.definition.tool_version == definition.tool_version
            or previous.policy.namespace != policy.namespace
        ):
            raise ToolFault("TOOL_REGISTRATION_CONFLICT", ToolStatus.DENIED)
        data = definition.model_dump(mode="json")
        item = RegisteredTool(
            definition,
            implementation,
            policy,
            uuid4().hex,
            fingerprint(data),
            Schema(data["input_schema"], self.limits),
            Schema(data["output_schema"], self.limits)
            if definition.output_schema is not None
            else None,
        )
        self._entries[name] = item
        return item

    def get(self, name: str) -> RegisteredTool:
        try:
            entry = self._entries[name]
        except KeyError:
            raise ToolFault("TOOL_UNKNOWN", ToolStatus.DENIED) from None
        if name in self._disabled:
            raise ToolFault("TOOL_DISABLED", ToolStatus.DENIED)
        return entry

    def enable(self, name: str, enabled: bool) -> None:
        if name not in self._entries:
            raise ToolFault("TOOL_UNKNOWN", ToolStatus.DENIED)
        if enabled:
            self._disabled.discard(name)
        else:
            self._disabled.add(name)

    def unregister(self, name: str) -> None:
        if self._entries.pop(name, None) is None:
            raise ToolFault("TOOL_UNKNOWN", ToolStatus.DENIED)
        self._disabled.discard(name)

    def available(self) -> tuple[RegisteredTool, ...]:
        return tuple(
            entry for name, entry in sorted(self._entries.items()) if name not in self._disabled
        )

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(_model_view(entry) for entry in self.available())

    def resolve(self, name: str, snapshot: ToolSnapshot) -> RegisteredTool:
        entry = self.get(name)
        pin = snapshot.pins.get(name)
        if pin is None:
            raise ToolFault("TOOL_NOT_DISCOVERED", ToolStatus.DENIED)
        if pin != _pin(entry):
            raise ToolFault("TOOL_SNAPSHOT_STALE", ToolStatus.DENIED)
        return entry

    @staticmethod
    def snapshot(entries: tuple[RegisteredTool, ...]) -> ToolSnapshot:
        return ToolSnapshot(
            "tools-" + uuid4().hex,
            MappingProxyType({entry.definition.name: _pin(entry) for entry in entries}),
            tuple(_model_view(entry) for entry in entries),
        )


def _pin(entry: RegisteredTool) -> Pin:
    return Pin(entry.definition.tool_version, entry.generation, entry.fingerprint)


def _model_view(entry: RegisteredTool) -> ToolDefinition:
    return entry.definition.evolve(
        output_schema=None,
        permission_ref="server-policy",
        capabilities={},
    )
