"""HTTP provider adapters and a deterministic in-process provider."""

import asyncio
import json
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal

from pydantic import SecretStr, ValidationError

from nexus.core.errors import NexusError
from nexus.core.model import ModelRequest, ModelResponse
from nexus.core.stream import (
    StreamAssembler,
    StreamEvent,
    StreamPayload,
    UsageUpdate,
)

from .errors import GatewayError
from .normalizers import Normalizer
from .protocol import Dialect, EventFactory, Object, arr, index, obj, request_payload
from .sse import Frame, SSEParser
from .telemetry import current_attempt
from .transport import HttpTransport, ResponseBody, endpoint
from .usage import Rates


@dataclass(frozen=True, slots=True)
class HTTPProviderOptions:
    provider_id: str
    dialect: Dialect
    base_url: str
    models: Mapping[str, str]
    credential: SecretStr = field(repr=False)
    auth: Literal["bearer", "api_key"] = "bearer"
    anthropic_version: str = "2023-06-01"
    max_token_field: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"
    stream_usage: bool = False
    parallel_tools: bool | None = None
    cache_system: bool = False


class HTTPProvider:
    def __init__(
        self,
        config: HTTPProviderOptions,
        transport: HttpTransport,
        *,
        rates: Mapping[str, Rates] | None = None,
    ) -> None:
        self.config = config
        self._models = dict(config.models)
        self._rates = dict(rates or {})
        self.transport = transport
        if not self._models or not config.credential.get_secret_value():
            raise GatewayError("INVALID_PROVIDER_CONFIGURATION", stage="configuration")
        self.url = endpoint(
            config.base_url, "messages" if config.dialect == "anthropic" else "chat/completions"
        )

    def _request(self, request: ModelRequest, stream: bool) -> tuple[dict[str, str], Object]:
        model = self._models.get(request.model_id)
        if model is None:
            raise GatewayError("MODEL_NOT_REGISTERED", stage="configuration")
        key = self.config.credential.get_secret_value()
        headers = (
            {"x-api-key": key}
            if self.config.auth == "api_key"
            else {"authorization": f"Bearer {key}"}
        )
        if self.config.dialect == "anthropic":
            headers["anthropic-version"] = self.config.anthropic_version
        return headers, request_payload(
            request,
            self.config.dialect,
            model,
            streaming=stream,
            max_token_field=self.config.max_token_field,
            stream_usage=self.config.stream_usage,
            parallel_tools=self.config.parallel_tools,
            cache_system=self.config.cache_system,
        )

    def _state(self, request: ModelRequest) -> Normalizer:
        return Normalizer(
            self.config.dialect, self.transport.limits.blocks, self._rates.get(request.model_id)
        )

    def _headers(self, body: ResponseBody) -> None:
        attempt = current_attempt.get()
        if attempt:
            attempt.headers_at = monotonic()
            attempt.http_status = body.response.status_code
            attempt.provider_request_id = body.request_id
            attempt.phase = "streaming"

    @staticmethod
    def _capture(normalizer: Normalizer) -> None:
        attempt = current_attempt.get()
        if attempt:
            attempt.raw_reason = normalizer.raw_reason
            attempt.extensions = normalizer.ignored_extensions
            raw = normalizer.native_usage
            read = normalizer.current_usage().cached_input_tokens
            created = raw.get("cache_creation_input_tokens")
            total = raw.get("total_tokens")
            attempt.cache_read_tokens = read
            attempt.cache_creation_tokens = created if type(created) is int else None
            attempt.reported_total_tokens = total if type(total) is int else None

    async def complete(self, request: ModelRequest) -> ModelResponse:
        started = monotonic()
        headers, wire = self._request(request, False)
        state = self._state(request)
        factory = EventFactory(request, self.config.provider_id)
        assembler = StreamAssembler(max_argument_chars=self.transport.limits.argument_chars)
        try:
            async with self.transport.open(self.url, headers, wire, stream=False) as body:
                self._headers(body)
                raw = await body.json()
                req_id = body.request_id
            if not req_id:
                native_id = raw.get("id")
                if (
                    isinstance(native_id, str)
                    and native_id.isascii()
                    and native_id
                    and (
                        len(native_id) <= 128
                        and native_id[0].isalnum()
                        and all(char.isalnum() or char in "_.:-" for char in native_id)
                    )
                ):
                    req_id = native_id
            assembler.push(factory.start())
            for payload in self._whole(raw, state):
                assembler.push(factory.event(payload))
            assistant = assembler.push(factory.event(state.terminal()))
            self._capture(state)
            assert assistant is not None and assistant.finish_reason is not None
            return ModelResponse(
                message=assistant,
                finish_reason=assistant.finish_reason,
                usage=assembler.usage,
                provider_request_id=req_id,
                metadata={"provider_stop_reason": state.raw_reason},
                model_id=request.model_id,
                duration_seconds=monotonic() - started,
            )
        except GatewayError:
            raise
        except (NexusError, ValueError, TypeError, KeyError, RecursionError):
            raise GatewayError("INVALID_PROVIDER_RESPONSE") from None

    def _whole(self, raw: Object, state: Normalizer) -> list[StreamPayload]:
        out: list[StreamPayload] = []

        def push(data: Object) -> None:
            out.extend(state.feed(Frame(json.dumps(data, ensure_ascii=False))))

        if self.config.dialect == "anthropic":
            if raw.get("type") not in {"message", None} or raw.get("role") != "assistant":
                raise GatewayError("INVALID_ANTHROPIC_RESPONSE")
            push(
                {
                    "type": "message_start",
                    "message": {"role": "assistant", "usage": raw.get("usage")},
                }
            )
            for i, block in enumerate(arr(raw.get("content"))):
                push({"type": "content_block_start", "index": i, "content_block": block})
                push({"type": "content_block_stop", "index": i})
            push({"type": "message_delta", "delta": {"stop_reason": raw.get("stop_reason")}})
            push({"type": "message_stop"})
        else:
            choices = arr(raw.get("choices"))
            if len(choices) != 1 or index(obj(choices[0]).get("index")) != 0:
                raise GatewayError("UNSUPPORTED_CHAT_CHOICES")
            choice = obj(choices[0])
            message = dict(obj(choice.get("message")))
            if message.get("role") != "assistant":
                raise GatewayError("UNEXPECTED_CHAT_ROLE")
            calls = arr(message.get("tool_calls") or [])
            if calls:
                message["tool_calls"] = [{**obj(call), "index": i} for i, call in enumerate(calls)]
            else:
                message.pop("tool_calls", None)
            push(
                {
                    "choices": [
                        {"index": 0, "delta": message, "finish_reason": choice.get("finish_reason")}
                    ],
                    "usage": raw.get("usage"),
                }
            )
            state.feed(Frame("[DONE]"))
        out.extend(state.close_tools())
        return out

    async def stream(self, request: ModelRequest) -> AsyncGenerator[StreamEvent, None]:
        headers, wire = self._request(request, True)
        parser = SSEParser(self.transport.limits.event_chars)
        state = self._state(request)
        factory = EventFactory(request, self.config.provider_id)
        try:
            async with self.transport.open(self.url, headers, wire, stream=True) as body:
                self._headers(body)
                yield factory.start()
                async with aclosing(body.chunks()) as chunks:
                    async for chunk in chunks:
                        for frame in parser.feed(chunk):
                            attempt = current_attempt.get()
                            if attempt and attempt.first_frame_at is None:
                                attempt.first_frame_at = monotonic()
                            payloads = state.feed(frame)
                            if any(isinstance(item, UsageUpdate) for item in payloads):
                                self._capture(state)
                            for payload in payloads:
                                yield factory.event(payload)
                parser.finish()
                terminal = state.terminal()
                for payload in state.close_tools():
                    yield factory.event(payload)
                self._capture(state)
            yield factory.event(terminal)
        except GatewayError as error:
            error.usage = state.current_usage()
            self._capture(state)
            raise
        except (NexusError, ValidationError, ValueError, TypeError, KeyError, RecursionError):
            raise GatewayError("INVALID_PROVIDER_RESPONSE") from None


@dataclass(frozen=True, slots=True)
class ScriptedModel:
    script: tuple[StreamPayload | GatewayError | float, ...]
    by_request: Mapping[str, tuple[StreamPayload | GatewayError | float, ...]] = field(
        default_factory=dict,
    )

    async def stream(self, request: ModelRequest) -> AsyncGenerator[StreamEvent, None]:
        factory = EventFactory(request, "scripted")
        yield factory.start()
        for item in self.by_request.get(request.request_id, self.script):
            if isinstance(item, float):
                await asyncio.sleep(item)
            elif isinstance(item, GatewayError):
                raise GatewayError(
                    str(item.info.code),
                    stage=item.stage,
                    status=item.status,
                    retryable=item.info.retry.value == "possible",
                    retry_after=item.retry_after,
                )
            else:
                yield factory.event(item)

    async def complete(self, request: ModelRequest) -> ModelResponse:
        assembler = StreamAssembler()
        started = monotonic()
        assistant = None
        async with aclosing(self.stream(request)) as events:
            async for event in events:
                assistant = assembler.push(event)
        if assistant is None or assistant.finish_reason is None:
            raise GatewayError("STREAM_INTERRUPTED", stage="stream", retryable=True)
        return ModelResponse(
            message=assistant,
            finish_reason=assistant.finish_reason,
            usage=assembler.usage,
            model_id=request.model_id,
            duration_seconds=monotonic() - started,
        )
