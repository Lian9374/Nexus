"""Bounded reusable HTTP transport. Provider payloads stay outside this layer."""

import json
import math
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from nexus.core.wire import JsonValue, parse_json

from .errors import GatewayError


@dataclass(frozen=True, slots=True)
class Limits:
    connect: float = 5
    read: float = 15
    write: float = 5
    pool: float = 5
    first_content: float = 15
    content_idle: float = 15
    request_bytes: int = 2_000_000
    response_bytes: int = 4_000_000
    event_chars: int = 256_000
    argument_chars: int = 256_000
    blocks: int = 128
    connections: int = 16

    def __post_init__(self) -> None:
        if (
            any(
                not math.isfinite(value) or value <= 0
                for value in (
                    self.connect,
                    self.read,
                    self.write,
                    self.pool,
                    self.first_content,
                    self.content_idle,
                )
            )
            or min(
                self.request_bytes,
                self.response_bytes,
                self.event_chars,
                self.argument_chars,
                self.blocks,
                self.connections,
            )
            < 1
        ):
            raise ValueError("Invalid transport limits")


def endpoint(base: str, resource: str) -> str:
    parsed = urlsplit(base)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or (parsed.scheme != "https" and not (local and parsed.scheme == "http"))
    ):
        raise GatewayError("INVALID_PROVIDER_ENDPOINT", stage="configuration")
    return base.rstrip("/") + "/" + resource


def retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            seconds = (date - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def http_error(status: int, headers: Mapping[str, str], detail: object = None) -> GatewayError:
    native = (
        detail
        if isinstance(detail, str)
        and detail.isascii()
        and detail.replace("_", "").isalnum()
        and len(detail) <= 64
        else None
    )
    known = {
        "context_length_exceeded",
        "authentication_error",
        "permission_error",
        "rate_limit_error",
        "overloaded_error",
        "not_found_error",
        "invalid_request_error",
        "api_error",
    }
    codes = {
        400: "INVALID_REQUEST",
        401: "AUTHENTICATION_ERROR",
        403: "PERMISSION_DENIED",
        404: "MODEL_NOT_FOUND",
        408: "PROVIDER_TIMEOUT",
        429: "RATE_LIMIT",
        503: "PROVIDER_OVERLOADED",
        529: "PROVIDER_OVERLOADED",
    }
    code = (
        "CONTEXT_LENGTH_EXCEEDED"
        if native == "context_length_exceeded"
        else codes.get(
            status,
            "PROVIDER_SERVER_ERROR" if status >= 500 else "UNEXPECTED_HTTP_STATUS",
        )
    )
    return GatewayError(
        code,
        stage="http",
        status=status,
        retryable=status in {408, 429, 500, 502, 503, 504, 529},
        retry_after=retry_after(headers.get("retry-after")),
        provider_code=native if native in known else None,
    )


@dataclass(frozen=True, slots=True)
class ResponseBody:
    response: httpx.Response
    max_bytes: int

    @property
    def request_id(self) -> str | None:
        raw: str | None = self.response.headers.get("request-id") or self.response.headers.get(
            "x-request-id"
        )
        if (
            raw
            and len(raw) <= 128
            and raw[0].isalnum()
            and raw.isascii()
            and all(char.isalnum() or char in "_.:-" for char in raw)
        ):
            return raw
        return None

    async def chunks(self) -> AsyncGenerator[bytes, None]:
        size = 0
        async for block in self.response.aiter_bytes(chunk_size=None):
            size += len(block)
            if size > self.max_bytes:
                raise GatewayError("RESPONSE_BODY_LIMIT")
            yield block

    async def json(self) -> dict[str, JsonValue]:
        data = bytearray()
        async for chunk in self.chunks():
            data.extend(chunk)
        try:
            value = parse_json(bytes(data))
        except (ValueError, RecursionError):
            raise GatewayError("INVALID_PROVIDER_JSON") from None
        if not isinstance(value, dict):
            raise GatewayError("INVALID_PROVIDER_JSON")
        return value


DEFAULT_LIMITS = Limits()


class HttpTransport:
    def __init__(
        self, limits: Limits = DEFAULT_LIMITS, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.limits = limits
        self._client = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(
                connect=limits.connect, read=limits.read, write=limits.write, pool=limits.pool
            ),
            limits=httpx.Limits(
                max_connections=limits.connections, max_keepalive_connections=limits.connections
            ),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "HttpTransport":
        return self

    async def __aexit__(self, *error: object) -> None:
        await self.aclose()

    @asynccontextmanager
    async def open(
        self,
        url: str,
        headers: Mapping[str, str],
        payload: dict[str, JsonValue],
        *,
        stream: bool,
    ) -> AsyncIterator[ResponseBody]:
        content = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(content) > self.limits.request_bytes:
            raise GatewayError("REQUEST_BODY_LIMIT")
        try:
            async with self._client.stream(
                "POST",
                url,
                headers={
                    **headers,
                    "content-type": "application/json",
                    "accept": "text/event-stream" if stream else "application/json",
                    "accept-encoding": "identity",
                },
                content=content,
            ) as response:
                body = ResponseBody(response, self.limits.response_bytes)
                if not 200 <= response.status_code < 300:
                    detail = None
                    try:
                        data = (await body.json()).get("error")
                        if isinstance(data, dict):
                            detail = data.get("code") or data.get("type")
                    except (GatewayError, httpx.TransportError):
                        pass
                    error = http_error(response.status_code, response.headers, detail)
                    error.provider_request_id = body.request_id
                    raise error
                if (
                    stream
                    and response.headers.get("content-type", "").split(";")[0].strip().lower()
                    != "text/event-stream"
                ):
                    raise GatewayError("EXPECTED_EVENT_STREAM")
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise GatewayError("UNSUPPORTED_RESPONSE_ENCODING")
                yield body
        except httpx.ConnectTimeout:
            raise GatewayError(
                "CONNECTION_TIMEOUT", stage="connect_timeout", retryable=True
            ) from None
        except httpx.ReadTimeout:
            raise GatewayError("READ_IDLE_TIMEOUT", stage="read_idle", retryable=True) from None
        except httpx.TimeoutException:
            raise GatewayError("TRANSPORT_TIMEOUT", stage="deadline", retryable=True) from None
        except httpx.TransportError:
            raise GatewayError("CONNECTION_ERROR", stage="transport", retryable=True) from None
