"""Normalized stream events and deterministic assembly, independent of SSE."""

from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from .errors import ErrorCategory, ErrorInfo, fail
from .messages import ContentBlock, FinishReason, Message, Role, TextBlock, ToolUseBlock
from .model import TokenUsage
from .tools import ToolCall
from .wire import (
    Count,
    Identifier,
    JsonObject,
    RunContext,
    Timestamp,
    Versioned,
    WireModel,
    parse_json,
)


class MessageStart(WireModel):
    type: Literal["message_start"] = "message_start"
    context: RunContext
    message_sequence: Count
    timestamp: Timestamp
    source: Identifier


class TextDelta(WireModel):
    type: Literal["text_delta"] = "text_delta"
    index: Count
    text: str


class ToolCallStart(WireModel):
    type: Literal["tool_call_start"] = "tool_call_start"
    index: Count
    call_id: Identifier
    name: Identifier


class ToolArgumentsDelta(WireModel):
    type: Literal["tool_arguments_delta"] = "tool_arguments_delta"
    index: Count
    call_id: Identifier
    fragment: str


class ToolCallComplete(WireModel):
    type: Literal["tool_call_complete"] = "tool_call_complete"
    index: Count
    call_id: Identifier


class UsageUpdate(WireModel):
    type: Literal["usage_update"] = "usage_update"
    usage: TokenUsage


class MessageComplete(WireModel):
    type: Literal["message_complete"] = "message_complete"
    reason: FinishReason


class StreamError(WireModel):
    type: Literal["stream_error"] = "stream_error"
    error: ErrorInfo


type StreamPayload = Annotated[
    MessageStart
    | TextDelta
    | ToolCallStart
    | ToolArgumentsDelta
    | ToolCallComplete
    | UsageUpdate
    | MessageComplete
    | StreamError,
    Field(discriminator="type"),
]


class StreamEvent(Versioned):
    request_id: Identifier
    message_id: Identifier
    sequence: Count
    payload: StreamPayload


@dataclass
class _ToolDraft:
    call_id: str
    name: str
    fragments: list[str] = field(default_factory=list)
    call: ToolCall | None = None


class _Arguments(WireModel):
    value: JsonObject


class StreamAssembler:
    def __init__(self, *, max_argument_chars: int = 256_000) -> None:
        if max_argument_chars < 1:
            raise ValueError("Argument limit must be positive")
        self._max_argument_chars = max_argument_chars
        self._argument_chars = 0
        self._first: StreamEvent | None = None
        self._next = 0
        self._blocks: dict[int, list[str] | _ToolDraft] = {}
        self._call_ids: set[str] = set()
        self._terminal: FinishReason | None = None
        self.usage = TokenUsage()
        self.error: ErrorInfo | None = None

    def push(self, event: StreamEvent) -> Message | None:
        if self._terminal is not None or event.sequence != self._next:
            raise fail(ErrorCategory.PROTOCOL, "STREAM_EVENT_ORDER")
        payload = event.payload
        if self._first is None:
            if not isinstance(payload, MessageStart):
                raise fail(ErrorCategory.PROTOCOL, "STREAM_START_REQUIRED")
            self._first = event
            self._next += 1
            return None
        if (event.request_id, event.message_id) != (self._first.request_id, self._first.message_id):
            raise fail(ErrorCategory.PROTOCOL, "STREAM_CORRELATION")
        start = self._first.payload
        assert isinstance(start, MessageStart)
        message = self._apply(event, start)
        self._next += 1
        return message

    def _apply(self, event: StreamEvent, start: MessageStart) -> Message | None:
        payload = event.payload
        if isinstance(payload, TextDelta):
            block = self._blocks.setdefault(payload.index, [])
            if not isinstance(block, list):
                raise fail(ErrorCategory.PROTOCOL, "STREAM_BLOCK_TYPE")
            block.append(payload.text)
        elif isinstance(payload, ToolCallStart):
            if payload.index in self._blocks or payload.call_id in self._call_ids:
                raise fail(ErrorCategory.PROTOCOL, "STREAM_DUPLICATE_TOOL")
            self._blocks[payload.index] = _ToolDraft(payload.call_id, payload.name)
            self._call_ids.add(payload.call_id)
        elif isinstance(payload, (ToolArgumentsDelta, ToolCallComplete)):
            draft = self._blocks.get(payload.index)
            if not isinstance(draft, _ToolDraft) or draft.call_id != payload.call_id or draft.call:
                raise fail(ErrorCategory.PROTOCOL, "STREAM_TOOL_PHASE")
            if isinstance(payload, ToolArgumentsDelta):
                size = self._argument_chars + len(payload.fragment)
                if size > self._max_argument_chars:
                    raise fail(ErrorCategory.PROTOCOL, "STREAM_ARGUMENT_LIMIT")
                self._argument_chars = size
                draft.fragments.append(payload.fragment)
            else:
                try:
                    value = parse_json("".join(draft.fragments))
                    if not isinstance(value, dict):
                        raise ValueError("Tool arguments require a JSON object")
                    arguments = _Arguments(value=value).model_dump(mode="json")["value"]
                except (ValueError, ValidationError, RecursionError):
                    raise fail(ErrorCategory.PROTOCOL, "STREAM_INVALID_ARGUMENTS") from None
                draft.call = ToolCall(
                    call_id=draft.call_id,
                    name=draft.name,
                    arguments=arguments,
                    message_id=event.message_id,
                    run_id=start.context.run_id,
                    complete=True,
                )
        elif isinstance(payload, UsageUpdate):
            self.usage = payload.usage
        elif isinstance(payload, (StreamError, MessageComplete)):
            return self._finish(event, start, payload)
        else:
            raise fail(ErrorCategory.PROTOCOL, "STREAM_DUPLICATE_START")
        return None

    def _finish(
        self, event: StreamEvent, start: MessageStart, payload: StreamError | MessageComplete
    ) -> Message:
        reason = FinishReason.ERROR if isinstance(payload, StreamError) else payload.reason
        blocks: list[ContentBlock] = []
        normal = reason in {FinishReason.STOP, FinishReason.TOOL_CALLS}
        for _, block in sorted(self._blocks.items()):
            if isinstance(block, list):
                blocks.append(TextBlock(text="".join(block)))
            elif normal:
                if block.call is None:
                    raise fail(ErrorCategory.PROTOCOL, "STREAM_UNFINISHED_TOOL")
                blocks.append(ToolUseBlock(call=block.call))
        message = Message(
            role=Role.ASSISTANT,
            message_id=event.message_id,
            sequence=start.message_sequence,
            session_id=start.context.session_id,
            run_id=start.context.run_id,
            source=start.source,
            created_at=start.timestamp,
            blocks=tuple(blocks) or (TextBlock(text=""),),
            finish_reason=reason,
        )
        self._terminal = reason
        if isinstance(payload, StreamError):
            self.error = payload.error
        return message
