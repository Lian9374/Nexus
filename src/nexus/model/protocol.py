"""Shared validation and request/response adaptation primitives."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from nexus.core.messages import (
    FinishReason,
    Message,
    Role,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from nexus.core.model import ModelRequest, ToolChoice
from nexus.core.stream import MessageStart, StreamEvent, StreamPayload
from nexus.core.tools import ToolResult
from nexus.core.wire import JsonValue, parse_json

from .errors import GatewayError

type Object = dict[str, JsonValue]
type Dialect = Literal["anthropic", "chat"]


def obj(value: JsonValue) -> Object:
    if not isinstance(value, dict):
        raise GatewayError("INVALID_PROVIDER_OBJECT")
    return value


def arr(value: JsonValue) -> list[JsonValue]:
    if not isinstance(value, list):
        raise GatewayError("INVALID_PROVIDER_ARRAY")
    return value


def string(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise GatewayError("INVALID_PROVIDER_STRING")
    return value


def index(value: JsonValue) -> int:
    if type(value) is not int or value < 0:
        raise GatewayError("INVALID_PROVIDER_INDEX")
    return value


def parse(data: str) -> Object:
    try:
        return obj(parse_json(data))
    except (ValueError, RecursionError):
        raise GatewayError("INVALID_PROVIDER_EVENT_JSON") from None


def finish(raw: JsonValue, dialect: Dialect) -> FinishReason:
    value = string(raw)
    table = {
        "anthropic": {
            "end_turn": FinishReason.STOP,
            "stop_sequence": FinishReason.STOP,
            "tool_use": FinishReason.TOOL_CALLS,
            "max_tokens": FinishReason.OUTPUT_LIMIT,
            "refusal": FinishReason.ERROR,
        },
        "chat": {
            "stop": FinishReason.STOP,
            "tool_calls": FinishReason.TOOL_CALLS,
            "length": FinishReason.OUTPUT_LIMIT,
            "content_filter": FinishReason.ERROR,
        },
    }
    if value not in table[dialect]:
        raise GatewayError("UNKNOWN_FINISH_REASON")
    return table[dialect][value]


def result_text(result: ToolResult) -> str:
    data = result.model_dump(mode="json")
    return json.dumps(
        {
            "status": data["status"],
            "content": data["content"],
            "certainty": data["certainty"],
            "error_code": result.error.code if result.error else None,
            "retry_hint": data["retry"],
        },
        ensure_ascii=False,
    )


def _anthropic_message(message: Message) -> Object:
    blocks: list[JsonValue] = []
    for block in message.blocks:
        if isinstance(block, TextBlock):
            blocks.append({"type": "text", "text": block.text})
        elif isinstance(block, ToolUseBlock):
            data = block.call.model_dump(mode="json")
            blocks.append(
                {
                    "type": "tool_use",
                    "id": block.call.call_id,
                    "name": block.call.name,
                    "input": data["arguments"],
                }
            )
        else:
            result = block.result
            blocks.append(
                {
                    "type": "tool_result",
                    "tool_use_id": result.call_id,
                    "content": result_text(result),
                    "is_error": result.status.value != "success",
                }
            )
    return {"role": "assistant" if message.role is Role.ASSISTANT else "user", "content": blocks}


def _chat_messages(message: Message) -> list[Object]:
    if message.role is Role.TOOL:
        return [
            {
                "role": "tool",
                "tool_call_id": block.result.call_id,
                "content": result_text(block.result),
            }
            for block in message.blocks
            if isinstance(block, ToolResultBlock)
        ]
    text = "".join(block.text for block in message.blocks if isinstance(block, TextBlock))
    calls: list[JsonValue] = [
        {
            "id": call.call_id,
            "type": "function",
            "function": {
                "name": call.name,
                "arguments": json.dumps(
                    call.model_dump(mode="json")["arguments"],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        }
        for call in message.tool_calls
    ]
    item: Object = {"role": message.role.value, "content": text if text or not calls else None}
    if calls:
        item["tool_calls"] = calls
    return [item]


def request_payload(
    request: ModelRequest,
    dialect: Dialect,
    native_model: str,
    *,
    streaming: bool,
    max_token_field: str = "max_completion_tokens",
    stream_usage: bool = False,
    parallel_tools: bool | None = None,
    cache_system: bool = False,
) -> Object:
    data: Object = {"model": native_model, "stream": streaming}
    if request.temperature is not None:
        data["temperature"] = request.temperature
    if dialect == "chat":
        data[max_token_field] = request.max_output_tokens
        data["n"] = 1
        data["messages"] = [
            item for message in request.messages for item in _chat_messages(message)
        ]
        if request.tools:
            data["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.model_dump(mode="json")["input_schema"],
                    },
                }
                for tool in request.tools
            ]
            data["tool_choice"] = request.tool_choice.value
            if parallel_tools is not None:
                data["parallel_tool_calls"] = parallel_tools
        if stream_usage and streaming:
            data["stream_options"] = {"include_usage": True}
        return data

    data["max_tokens"] = request.max_output_tokens
    instructions: list[JsonValue] = []
    messages: list[Object] = []
    for message in request.messages:
        if message.role is Role.SYSTEM:
            if messages:
                raise GatewayError("ANTHROPIC_SYSTEM_ORDER")
            instructions.extend(arr(_anthropic_message(message)["content"]))
            continue
        item = _anthropic_message(message)
        if messages and messages[-1]["role"] == item["role"]:
            previous = arr(messages[-1]["content"])
            current = arr(item["content"])
            # Anthropic requires tool results to precede the next user text.
            merged = previous + current
            seen_text = False
            for entry in merged:
                result = obj(entry)["type"] == "tool_result"
                if result and seen_text:
                    raise GatewayError("ANTHROPIC_TOOL_RESULT_ORDER")
                seen_text |= not result
            messages[-1]["content"] = merged
        else:
            messages.append(item)
    if not messages or messages[0]["role"] != "user":
        raise GatewayError("ANTHROPIC_USER_REQUIRED")
    if instructions:
        if cache_system:
            obj(instructions[-1])["cache_control"] = {"type": "ephemeral"}
        data["system"] = instructions
    data["messages"] = list(messages)
    if request.tools:
        data["tools"] = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.model_dump(mode="json")["input_schema"],
            }
            for tool in request.tools
        ]
        choice: Object = {
            "type": "any"
            if request.tool_choice is ToolChoice.REQUIRED
            else request.tool_choice.value
        }
        if parallel_tools is False and request.tool_choice is not ToolChoice.NONE:
            choice["disable_parallel_tool_use"] = True
        data["tool_choice"] = choice
    return data


class EventFactory:
    def __init__(self, request: ModelRequest, source: str) -> None:
        self.request = request
        self.source = source
        self.message_id = f"msg-{uuid4().hex}"
        self.sequence = 0

    def start(self) -> StreamEvent:
        return self.event(
            MessageStart(
                context=self.request.context,
                message_sequence=self.request.messages[-1].sequence + 1,
                timestamp=datetime.now(UTC),
                source=self.source,
            )
        )

    def event(self, payload: StreamPayload) -> StreamEvent:
        event = StreamEvent(
            request_id=self.request.request_id,
            message_id=self.message_id,
            sequence=self.sequence,
            payload=payload,
        )
        self.sequence += 1
        return event


def merge_snapshot(target: Object, snapshot: Mapping[str, JsonValue]) -> None:
    for key, value in snapshot.items():
        if value is not None:
            target[key] = value
