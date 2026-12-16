"""Message blocks and transcript correlation rules."""

from collections.abc import Sequence
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .errors import ErrorCategory, fail
from .tools import ToolCall, ToolResult
from .wire import Count, Identifier, JsonObject, Timestamp, Versioned, WireModel


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class FinishReason(StrEnum):
    STOP = "stop"
    TOOL_CALLS = "tool_calls"
    OUTPUT_LIMIT = "output_limit"
    ERROR = "error"
    CANCELLED = "cancelled"


class TextBlock(WireModel):
    type: Literal["text"] = "text"
    text: str


class ToolUseBlock(WireModel):
    type: Literal["tool_use"] = "tool_use"
    call: ToolCall


class ToolResultBlock(WireModel):
    type: Literal["tool_result"] = "tool_result"
    result: ToolResult


type ContentBlock = Annotated[
    TextBlock | ToolUseBlock | ToolResultBlock, Field(discriminator="type")
]


class Message(Versioned):
    role: Role
    message_id: Identifier
    sequence: Count
    session_id: Identifier
    run_id: Identifier
    created_at: Timestamp
    source: Identifier
    blocks: tuple[ContentBlock, ...] = Field(min_length=1)
    finish_reason: FinishReason | None = None
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_role(self) -> Self:
        if (self.role is Role.ASSISTANT) != (self.finish_reason is not None):
            raise fail(ErrorCategory.PROTOCOL, "MESSAGE_FINISH_REASON")
        for block in self.blocks:
            if isinstance(block, ToolUseBlock):
                if self.role is not Role.ASSISTANT or (
                    block.call.message_id,
                    block.call.run_id,
                ) != (self.message_id, self.run_id):
                    raise fail(ErrorCategory.PROTOCOL, "TOOL_CALL_PARENT")
                block.call.require_complete()
            elif isinstance(block, ToolResultBlock):
                if self.role is not Role.TOOL or block.result.run_id != self.run_id:
                    raise fail(ErrorCategory.PROTOCOL, "TOOL_RESULT_PARENT")
            elif self.role is Role.TOOL:
                raise fail(ErrorCategory.PROTOCOL, "TOOL_RESULT_BLOCK_REQUIRED")
        if bool(self.tool_calls) != (self.finish_reason is FinishReason.TOOL_CALLS):
            raise fail(ErrorCategory.PROTOCOL, "TOOL_CALL_FINISH_REASON")
        return self

    @property
    def tool_calls(self) -> tuple[ToolCall, ...]:
        return tuple(block.call for block in self.blocks if isinstance(block, ToolUseBlock))


def validate_transcript(messages: Sequence[Message], *, complete_run: str | None = None) -> None:
    if not messages:
        return
    message_ids = set()
    calls: set[tuple[str, str]] = set()
    settled: set[tuple[str, str]] = set()
    executions: dict[tuple[str, str], str] = {}
    uncertain: dict[tuple[str, str], str] = {}
    session = messages[0].session_id
    previous = -1
    for message in messages:
        if message.session_id != session or message.sequence <= previous:
            raise fail(ErrorCategory.PROTOCOL, "MESSAGE_ORDER_OR_SESSION")
        if message.message_id in message_ids:
            raise fail(ErrorCategory.PROTOCOL, "DUPLICATE_MESSAGE_ID")
        previous = message.sequence
        message_ids.add(message.message_id)
        for block in message.blocks:
            if isinstance(block, ToolUseBlock):
                key = (message.run_id, block.call.call_id)
                if key in calls:
                    raise fail(ErrorCategory.PROTOCOL, "DUPLICATE_TOOL_CALL")
                calls.add(key)
            elif isinstance(block, ToolResultBlock):
                result = block.result
                key = (message.run_id, result.call_id)
                if key not in calls:
                    raise fail(ErrorCategory.PROTOCOL, "UNRECOGNIZED_TOOL_CALL")
                if key in settled:
                    raise fail(ErrorCategory.PROTOCOL, "TOOL_RESULT_ALREADY_SETTLED")
                execution = (message.run_id, result.execution_id)
                if executions.setdefault(execution, result.call_id) != result.call_id:
                    raise fail(ErrorCategory.PROTOCOL, "EXECUTION_ID_REUSED")
                if key in uncertain and uncertain[key] != result.execution_id:
                    raise fail(ErrorCategory.PROTOCOL, "UNRESOLVED_PRIOR_EXECUTION")
                if result.settled:
                    uncertain.pop(key, None)
                    settled.add(key)
                else:
                    uncertain[key] = result.execution_id
    if any(run_id == complete_run for run_id, _ in calls - settled):
        raise fail(ErrorCategory.PROTOCOL, "UNRESOLVED_TOOL_CALL")
