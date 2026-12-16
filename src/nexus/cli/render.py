"""Render user-visible data without allowing terminal control injection."""

import json
import sys
import unicodedata
from collections.abc import Mapping

from nexus.core.events import Event, EventType
from nexus.runtime.demo import summary
from nexus.runtime.policy import RunResult


def safe(value: str) -> str:
    return "".join(char for char in value if char in "\n\t" or unicodedata.category(char)[0] != "C")


def encode(data: object) -> str:
    return json.dumps(data, ensure_ascii=True, default=str)


class Renderer:
    def __init__(
        self,
        json_output: bool,
        *,
        provider: str = "scripted",
        model: str = "fixture",
        log_level: str = "INFO",
    ) -> None:
        self.json_output = json_output
        self.provider = provider
        self.model = model
        self.log_level = log_level
        self._streamed = False

    def event(self, event: Event) -> None:
        if self.json_output:
            return
        if event.type is EventType.RUNTIME_MODEL_DELTA:
            text = event.payload.get("text")
            if isinstance(text, str):
                print(safe(text), end="", flush=True)
                self._streamed = True
        elif self.log_level in {"DEBUG", "INFO"} and event.type in {
            EventType.TOOL_STARTED,
            EventType.TOOL_COMPLETED,
            EventType.TOOL_FAILED,
            EventType.TOOL_DENIED,
            EventType.TOOL_OUTCOME_UNKNOWN,
        }:
            name = event.payload.get("tool")
            print(safe(f"[{event.type.value}] {name} [{event.tool_call_id}]"), file=sys.stderr)

    def result(self, result: RunResult, observations: Mapping[str, object]) -> None:
        data = summary(result)
        if self.json_output:
            print(
                encode(
                    {
                        **data,
                        "metrics": observations,
                        "provider": self.provider,
                        "model": self.model,
                    }
                )
            )
            return
        final = data.get("final")
        if final and not self._streamed:
            print(safe(str(final)), flush=True)
        if self._streamed:
            print(flush=True)
        print(
            safe(
                f"{result.run.state.value} / {result.outcome.value} / {result.reason.value} "
                f"({result.run.context.run_id})"
            )
        )
        if result.completion.human_action:
            print(safe(result.completion.human_action))
        if result.unresolved:
            print("UNKNOWN", *(safe(row.execution_id) for row in result.unresolved))
