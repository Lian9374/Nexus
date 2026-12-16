"""Run-local progress observations, independent of assistant prose."""

from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol

from nexus.core.tools import ToolCall, ToolResult, ToolStatus
from nexus.tools.schema import fingerprint

from .policy import Reason


class ProgressDetector(Protocol):
    def observe(
        self, calls: tuple[ToolCall, ...], results: tuple[ToolResult, ...]
    ) -> Reason | None: ...


@dataclass
class Progress:
    no_progress_limit: int
    repeat_limit: int
    stagnant: int = 0
    _seen: set[str] = field(default_factory=set)
    _repeat: Counter[str] = field(default_factory=Counter)

    def observe(
        self, calls: tuple[ToolCall, ...], results: tuple[ToolResult, ...]
    ) -> Reason | None:
        advanced = False
        repeated = False
        for call, result in zip(calls, results, strict=True):
            identity = fingerprint(
                [
                    call.name,
                    call.model_dump(mode="json")["arguments"],
                    result.status.value,
                    result.model_dump(mode="json")["content"],
                ]
            )
            self._repeat[identity] += 1
            if result.status is ToolStatus.SUCCESS and identity not in self._seen:
                advanced = True
                self._seen.add(identity)
            repeated |= self._repeat[identity] >= self.repeat_limit
        self.stagnant = 0 if advanced else self.stagnant + 1
        if repeated and not advanced:
            return Reason.LOOP_DETECTED
        return Reason.NO_PROGRESS if self.stagnant >= self.no_progress_limit else None
