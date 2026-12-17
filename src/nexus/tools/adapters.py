"""Fixed-target HTTP tools with explicit numeric destination pinning."""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import ip_address
from urllib.parse import urlsplit

import httpx
from pydantic import SecretStr

from nexus.core.errors import ErrorCategory
from nexus.core.tools import EffectClass, ToolExecutionContext, ToolStatus
from nexus.core.wire import JsonValue, parse_json

from .types import ToolFault, ToolOutcome


@dataclass(frozen=True, slots=True)
class HttpPolicy:
    url: str
    pinned_ip: str
    allowed_origins: frozenset[str]
    method: str = "GET"
    query_keys: tuple[str, ...] = ()
    body_keys: tuple[str, ...] = ()
    allow_test_loopback: bool = False
    connect_timeout: float = 3
    read_timeout: float = 3
    response_bytes: int = 32_768
    connections: int = 4
    allow_test_loopback_credentials: bool = False
    send_trace_context: bool = False
    send_session_context: bool = False
    error_codes: frozenset[str] = frozenset()


type ReceiptVerifier = Callable[[JsonValue, ToolExecutionContext], Awaitable[ToolOutcome]]


class HTTPTool:
    def __init__(
        self,
        policy: HttpPolicy,
        *,
        effect: EffectClass,
        credential: SecretStr | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        verify_receipt: ReceiptVerifier | None = None,
    ) -> None:
        self.policy = policy
        try:
            target = urlsplit(policy.url)
            address = ip_address(policy.pinned_ip)
            port = target.port or (443 if target.scheme == "https" else 80)
            host = target.hostname
        except ValueError:
            raise ToolFault("TOOL_HTTP_TARGET_INVALID", ToolStatus.DENIED) from None
        loopback = (
            policy.allow_test_loopback
            and address.is_loopback
            and host in {"localhost", "127.0.0.1", "::1"}
        )
        if (
            not host
            or not host.isascii()
            or not target.path.startswith("/")
            or target.username
            or target.password
            or target.query
            or target.fragment
            or "\\" in target.path
            or "%" in target.path
            or ".." in target.path.split("/")
            or target.scheme not in ({"http", "https"} if loopback else {"https"})
            or (not address.is_global and not loopback)
            or f"{target.scheme}://{target.netloc}" not in policy.allowed_origins
            or policy.method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}
            or (policy.method != "GET" and effect is EffectClass.READ_ONLY)
            or (policy.method == "GET" and policy.body_keys)
            or (loopback and credential is not None and not policy.allow_test_loopback_credentials)
            or policy.response_bytes <= 0
            or policy.connections <= 0
        ):
            raise ToolFault("TOOL_HTTP_TARGET_DENIED", ToolStatus.DENIED)
        pinned = f"[{address}]" if address.version == 6 else str(address)
        self._url = f"{target.scheme}://{pinned}:{port}{target.path}"
        self._sni = host
        self._headers = {
            "host": target.netloc,
            "accept": "application/json",
            "accept-encoding": "identity",
        }
        if credential is not None:
            self._headers["authorization"] = f"Bearer {credential.get_secret_value()}"
        self._effect = effect
        self._verify_receipt = verify_receipt
        # One pool per fixed origin so an IP shared by multiple TLS hosts cannot mix identities.
        self._client = httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            timeout=httpx.Timeout(policy.read_timeout, connect=policy.connect_timeout),
            limits=httpx.Limits(
                max_connections=policy.connections, max_keepalive_connections=policy.connections
            ),
        )

    @property
    def declared_effect(self) -> EffectClass:
        return self._effect

    async def __aenter__(self) -> "HTTPTool":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._client.aclose()

    async def execute(
        self, arguments: dict[str, JsonValue], context: ToolExecutionContext
    ) -> ToolOutcome:
        params: dict[str, str] = {}
        for name in self.policy.query_keys:
            value = arguments.get(name)
            if value is None:
                continue
            if not isinstance(value, (str, int, float, bool)):
                raise ToolFault("TOOL_HTTP_QUERY_TYPE", ToolStatus.INVALID_ARGUMENTS)
            params[name] = str(value)
        body = {key: arguments[key] for key in self.policy.body_keys if key in arguments}
        headers = dict(self._headers)
        if self.policy.send_trace_context:
            if re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", context.run.run_id):
                headers["x-nexus-run-id"] = context.run.run_id
                if self.policy.send_session_context:
                    headers["x-nexus-session-id"] = context.run.session_id
            if context.run.trace is not None:
                headers["x-nexus-trace-id"] = context.run.trace.trace_id
            for key, value in (
                ("x-nexus-call-id", context.call_id),
                ("x-nexus-execution-id", context.execution_ref),
            ):
                if value is not None and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
                    headers[key] = value
        try:
            async with self._client.stream(
                self.policy.method,
                self._url,
                headers=headers,
                params=params,
                json=body if self.policy.body_keys else None,
                extensions={"sni_hostname": self._sni},
            ) as response:
                if 300 <= response.status_code < 400:
                    raise ToolFault("TOOL_HTTP_REDIRECT_DENIED")
                failed = not 200 <= response.status_code < 300
                if failed and not self.policy.error_codes:
                    raise ToolFault(
                        f"TOOL_HTTP_STATUS_{response.status_code}",
                        retry=response.status_code in {429, 500, 502, 503, 504},
                    )
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ToolFault("TOOL_HTTP_ENCODING_DENIED")
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(raw) + len(chunk) > self.policy.response_bytes:
                        raise ToolFault("TOOL_HTTP_RESPONSE_LIMIT")
                    raw.extend(chunk)
                if failed:
                    code = f"TOOL_HTTP_STATUS_{response.status_code}"
                    try:
                        error = parse_json(bytes(raw))
                        if isinstance(error, dict):
                            supplied = error.get("code")
                            if isinstance(supplied, str) and supplied in self.policy.error_codes:
                                code = supplied
                    except (ValueError, RecursionError):
                        pass
                    raise ToolFault(
                        code,
                        ToolStatus.DENIED
                        if response.status_code in {401, 403}
                        else ToolStatus.FAILED,
                        retry=response.status_code in {429, 500, 502, 503, 504},
                    )
            if not raw:
                value = None
            else:
                try:
                    value = parse_json(bytes(raw))
                except (ValueError, RecursionError):
                    raise ToolFault("TOOL_HTTP_INVALID_JSON") from None
        except httpx.ConnectTimeout:
            raise ToolFault(
                "TOOL_HTTP_CONNECT_TIMEOUT",
                ToolStatus.TIMEOUT,
                category=ErrorCategory.TIMEOUT,
                retry=True,
            ) from None
        except httpx.TimeoutException:
            raise ToolFault(
                "TOOL_HTTP_READ_TIMEOUT",
                ToolStatus.TIMEOUT,
                category=ErrorCategory.TIMEOUT,
                retry=True,
            ) from None
        except httpx.TransportError:
            raise ToolFault("TOOL_HTTP_TRANSPORT_INTERRUPTED", retry=True) from None
        if self._effect is not EffectClass.READ_ONLY and self._verify_receipt is not None:
            return await self._verify_receipt(value, context)
        return ToolOutcome(value)
