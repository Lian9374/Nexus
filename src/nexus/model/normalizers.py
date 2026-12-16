"""Stateful Anthropic Messages and Chat Completions event normalization."""

import json
from dataclasses import dataclass

from nexus.core.messages import FinishReason
from nexus.core.model import TokenUsage
from nexus.core.stream import (
    MessageComplete,
    StreamPayload,
    TextDelta,
    ToolArgumentsDelta,
    ToolCallComplete,
    ToolCallStart,
    UsageUpdate,
)
from nexus.core.wire import JsonValue

from .errors import GatewayError
from .protocol import Dialect, Object, arr, finish, index, merge_snapshot, obj, parse, string
from .sse import Frame
from .transport import http_error
from .usage import Rates, usage


@dataclass
class _Block:
    kind: str
    call_id: str = ""
    name: str = ""
    opened: bool = False
    closed: bool = False


class Normalizer:
    def __init__(self, dialect: Dialect, limit: int, rates: Rates | None) -> None:
        self.dialect = dialect
        self.limit = limit
        self.rates = rates
        self.blocks: dict[int, _Block] = {}
        self.native_usage: Object = {}
        self.reason: FinishReason | None = None
        self.raw_reason: str | None = None
        self.started = False
        self.done = False
        self.ignored_extensions = 0

    def _block(self, i: int, kind: str) -> _Block:
        if i >= self.limit:
            raise GatewayError("CONTENT_BLOCK_LIMIT")
        block = self.blocks.setdefault(i, _Block(kind))
        if block.kind != kind or block.closed:
            raise GatewayError("PROVIDER_BLOCK_PHASE")
        return block

    def _finish(self, value: JsonValue) -> None:
        if self.reason is not None:
            raise GatewayError("DUPLICATE_PROVIDER_FINISH")
        self.reason = finish(value, self.dialect)
        self.raw_reason = string(value)

    def current_usage(self) -> TokenUsage:
        return usage(self.native_usage, anthropic=self.dialect == "anthropic", rates=self.rates)

    def _usage(self, value: JsonValue) -> list[StreamPayload]:
        if value is None:
            return []
        merge_snapshot(self.native_usage, obj(value))
        return [UsageUpdate(usage=self.current_usage())]

    def _terminal(self) -> list[StreamPayload]:
        if self.reason is None:
            raise GatewayError("PROVIDER_FINISH_MISSING")
        self.done = True
        return []

    def terminal(self) -> MessageComplete:
        if not self.done or self.reason is None:
            raise GatewayError("STREAM_INTERRUPTED", stage="stream", retryable=True)
        return MessageComplete(reason=self.reason)

    def feed(self, frame: Frame) -> list[StreamPayload]:
        if self.done:
            raise GatewayError("PROVIDER_EVENT_AFTER_TERMINAL")
        if frame.event == "ping" and not frame.data:
            self.ignored_extensions += 1
            return []
        if self.dialect == "chat" and frame.data == "[DONE]":
            return self._terminal()
        raw = parse(frame.data)
        if raw.get("error") is not None or raw.get("type") == "error":
            error = raw.get("error")
            native = error.get("code") or error.get("type") if isinstance(error, dict) else None
            status = (
                {
                    "overloaded_error": 529,
                    "rate_limit_error": 429,
                    "authentication_error": 401,
                    "invalid_request_error": 400,
                    "context_length_exceeded": 400,
                    "permission_error": 403,
                    "not_found_error": 404,
                }.get(native, 500)
                if isinstance(native, str)
                else 500
            )
            raise http_error(status, {}, native)
        return self._anthropic(raw, frame.event) if self.dialect == "anthropic" else self._chat(raw)

    def _anthropic(self, raw: Object, event: str) -> list[StreamPayload]:
        kind = string(raw.get("type"))
        if event not in {"message", kind}:
            raise GatewayError("SSE_EVENT_TYPE_MISMATCH")
        if kind == "ping":
            self.ignored_extensions += 1
            return []
        if kind == "message_start":
            if self.started:
                raise GatewayError("DUPLICATE_PROVIDER_START")
            self.started = True
            message = obj(raw.get("message"))
            if message.get("role") not in {None, "assistant"} or message.get("content") not in (
                None,
                [],
            ):
                raise GatewayError("INVALID_PROVIDER_START")
            return self._usage(message.get("usage"))
        if not self.started:
            raise GatewayError("PROVIDER_START_MISSING")
        if kind == "message_stop":
            return self._terminal()
        if kind == "message_delta":
            if any(not block.closed for block in self.blocks.values()):
                raise GatewayError("PROVIDER_BLOCK_NOT_CLOSED")
            stop = obj(raw.get("delta")).get("stop_reason")
            if stop is not None:
                self._finish(stop)
            return self._usage(raw.get("usage"))
        if kind not in {"content_block_start", "content_block_delta", "content_block_stop"}:
            raise GatewayError("UNKNOWN_ANTHROPIC_EVENT")
        if self.reason is not None:
            raise GatewayError("PROVIDER_CONTENT_AFTER_FINISH")
        i = index(raw.get("index"))
        if kind == "content_block_start":
            if i in self.blocks:
                raise GatewayError("DUPLICATE_PROVIDER_BLOCK")
            item = obj(raw.get("content_block"))
            block = self._block(i, string(item.get("type")))
            if block.kind == "text":
                text = string(item.get("text", ""))
                return [TextDelta(index=i, text=text)] if text else []
            if block.kind == "tool_use":
                block.call_id, block.name = string(item.get("id")), string(item.get("name"))
                out: list[StreamPayload] = [
                    ToolCallStart(index=i, call_id=block.call_id, name=block.name)
                ]
                initial = obj(item.get("input"))
                if initial:
                    out.append(
                        ToolArgumentsDelta(
                            index=i, call_id=block.call_id, fragment=json.dumps(initial)
                        )
                    )
                    block.opened = True
                return out
            if block.kind in {"thinking", "redacted_thinking"}:
                self.ignored_extensions += 1
                return []
            raise GatewayError("UNKNOWN_ANTHROPIC_BLOCK")
        opened = self.blocks.get(i)
        if opened is None or opened.closed:
            raise GatewayError("PROVIDER_BLOCK_PHASE")
        block = opened
        if kind == "content_block_stop":
            block.closed = True
            # Defer parameter parsing to the normal message boundary. Truncation may stop a partial block.
            return []
        delta = obj(raw.get("delta"))
        delta_kind = delta.get("type")
        if block.kind == "text" and delta_kind == "text_delta":
            return [TextDelta(index=i, text=string(delta.get("text")))]
        if block.kind == "tool_use" and delta_kind == "input_json_delta":
            block.opened = True
            return [
                ToolArgumentsDelta(
                    index=i, call_id=block.call_id, fragment=string(delta.get("partial_json"))
                )
            ]
        if block.kind in {"thinking", "redacted_thinking"} and delta_kind in {
            "thinking_delta",
            "signature_delta",
        }:
            return []
        raise GatewayError("UNKNOWN_ANTHROPIC_DELTA")

    def _chat(self, raw: Object) -> list[StreamPayload]:
        choices = arr(raw.get("choices"))
        out: list[StreamPayload] = self._usage(raw.get("usage"))
        if not choices:
            if raw.get("usage") is None:
                self.ignored_extensions += 1
            return out
        if len(choices) != 1 or index(obj(choices[0]).get("index")) != 0:
            raise GatewayError("UNSUPPORTED_CHAT_CHOICES")
        if self.reason is not None:
            raise GatewayError("PROVIDER_CONTENT_AFTER_FINISH")
        choice = obj(choices[0])
        delta = obj(choice.get("delta"))
        if delta.get("role") not in {None, "assistant"}:
            raise GatewayError("UNEXPECTED_CHAT_ROLE")
        for field in {"function_call", "audio"}:
            if delta.get(field) is not None:
                raise GatewayError("UNSUPPORTED_CHAT_DELTA")
        content = delta.get("content")
        if content is not None:
            self._block(0, "text")
            out.append(TextDelta(index=0, text=string(content)))
        for entry in arr(delta.get("tool_calls", [])):
            out.extend(self._chat_tool(obj(entry)))
        if choice.get("finish_reason") is not None:
            self._finish(choice["finish_reason"])
        return out

    def _chat_tool(self, data: Object) -> list[StreamPayload]:
        i = index(data.get("index")) + 1
        block = self._block(i, "function")
        if data.get("type") not in {None, "function"}:
            raise GatewayError("UNSUPPORTED_CHAT_TOOL")
        function = obj(data.get("function", {}))
        call_id = string(data.get("id", ""))
        name = string(function.get("name", ""))
        if block.opened and (
            (call_id and call_id != block.call_id) or (name and name != block.name)
        ):
            raise GatewayError("CHAT_TOOL_IDENTITY_CHANGED")
        if not block.opened:
            block.call_id += call_id
            block.name += name
        arguments = string(function.get("arguments", ""))
        if not arguments:
            return []
        if not block.call_id or not block.name:
            raise GatewayError("CHAT_TOOL_IDENTITY_MISSING")
        out: list[StreamPayload] = []
        if not block.opened:
            out.append(ToolCallStart(index=i, call_id=block.call_id, name=block.name))
            block.opened = True
        out.append(ToolArgumentsDelta(index=i, call_id=block.call_id, fragment=arguments))
        return out

    def close_tools(self) -> list[StreamPayload]:
        if self.reason is not FinishReason.TOOL_CALLS:
            if self.reason is FinishReason.STOP and any(
                block.kind in {"tool_use", "function"} for block in self.blocks.values()
            ):
                raise GatewayError("TOOL_CALL_FINISH_REASON")
            return []
        out: list[StreamPayload] = []
        for i, block in sorted(self.blocks.items()):
            if block.kind not in {"tool_use", "function"}:
                continue
            if not block.opened:
                if block.kind == "function":
                    raise GatewayError("CHAT_TOOL_ARGUMENTS_MISSING")
                out.append(ToolArgumentsDelta(index=i, call_id=block.call_id, fragment="{}"))
            out.append(ToolCallComplete(index=i, call_id=block.call_id))
        return out
