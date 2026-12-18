"""Real-wire JSON-RPC 2.0 MCP Transports: stdio subprocess and Streamable HTTP."""

import asyncio
import json
from typing import Any, Protocol
from uuid import uuid4

import httpx

from .models import MCP_PROTOCOL_VERSION, MCPServerConfig
from .security import (
    build_minimal_subprocess_env,
    validate_remote_endpoint,
    validate_stdio_command,
)

MAX_MCP_RESPONSE_BYTES = 1_048_576  # 1 MiB cap on external MCP responses


class MCPTransportError(RuntimeError):
    def __init__(self, message: str, *, category: str = "TRANSPORT_ERROR") -> None:
        super().__init__(message)
        self.category = category


class MCPProtocolError(RuntimeError):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"JSON-RPC error {code}: {message}")
        self.code = code
        self.rpc_message = message
        self.data = data


class MCPTransport(Protocol):
    async def connect(self) -> None: ...
    async def request(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> dict[str, Any]: ...
    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None: ...
    async def close(self) -> None: ...


class StdioMCPTransport:
    """Controlled local subprocess MCP transport speaking newline-delimited JSON-RPC 2.0."""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self.stderr_lines: list[str] = []
        self._stderr_task: asyncio.Task[None] | None = None

    async def connect(self) -> None:
        argv = validate_stdio_command(self.config)
        env = build_minimal_subprocess_env(self.config)
        self._proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        self._stderr_task = asyncio.create_task(self._drain_stderr())

    async def _drain_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        while True:
            line = await self._proc.stderr.readline()
            if not line:
                break
            self.stderr_lines.append(line.decode("utf8", errors="replace").rstrip())

    async def request(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> dict[str, Any]:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise MCPTransportError("Stdio MCP transport is not connected")
        req_id = "rpc-" + uuid4().hex[:12]
        frame: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            frame["params"] = params
        raw = (json.dumps(frame, separators=(",", ":")) + "\n").encode("utf8")
        effective_timeout = timeout or self.config.timeout_seconds

        async with self._lock:
            if self._proc.returncode is not None:
                raise MCPTransportError(
                    f"MCP subprocess exited unexpectedly (code={self._proc.returncode})",
                    category="SUBPROCESS_EXITED",
                )
            self._proc.stdin.write(raw)
            await self._proc.stdin.drain()
            try:
                line = await asyncio.wait_for(
                    self._proc.stdout.readline(), timeout=effective_timeout
                )
            except TimeoutError as exc:
                raise MCPTransportError(
                    f"MCP stdio request timed out: {method}", category="TIMEOUT"
                ) from exc
            if not line:
                raise MCPTransportError(
                    f"MCP stdio server closed stdout during {method}", category="CONNECTION_CLOSED"
                )
            if len(line) > MAX_MCP_RESPONSE_BYTES:
                raise MCPTransportError("MCP response exceeded maximum byte size", category="OVERSIZE")
            msg = json.loads(line.decode("utf8"))
            if "error" in msg and msg["error"] is not None:
                err = msg["error"]
                raise MCPProtocolError(
                    int(err.get("code", -32603)),
                    str(err.get("message", "Unknown JSON-RPC error")),
                    err.get("data"),
                )
            result = msg.get("result", {})
            return result if isinstance(result, dict) else {"value": result}

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise MCPTransportError("Stdio MCP transport is not connected")
        frame: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            frame["params"] = params
        raw = (json.dumps(frame, separators=(",", ":")) + "\n").encode("utf8")
        async with self._lock:
            self._proc.stdin.write(raw)
            await self._proc.stdin.drain()

    async def close(self) -> None:
        if self._proc is not None:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
            if self._proc.returncode is None:
                self._proc.terminate()
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=2.0)
                except TimeoutError:
                    self._proc.kill()
                    await self._proc.wait()
            self._proc = None
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            try:
                await self._stderr_task
            except asyncio.CancelledError:
                pass
            self._stderr_task = None


class StreamableHttpMCPTransport:
    """Streamable HTTP MCP transport (MCP 2025-03-26) over httpx with TLS & SSRF checks."""

    def __init__(
        self,
        config: MCPServerConfig,
        *,
        auth_token: str | None = None,
        allowed_hosts: frozenset[str] = frozenset(),
    ) -> None:
        self.config = config
        self._auth_token = auth_token
        self._allowed_hosts = allowed_hosts
        self._client: httpx.AsyncClient | None = None
        self._endpoint: str = ""
        self.session_id: str | None = None

    async def connect(self) -> None:
        self._endpoint = validate_remote_endpoint(self.config, allowed_hosts=self._allowed_hosts)
        self._client = httpx.AsyncClient(
            timeout=self.config.timeout_seconds,
            follow_redirects=False,  # Block unsafe SSRF redirects
            verify=True,
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self._auth_token:
            headers["Authorization"] = f"Bearer {self._auth_token}"
        return headers

    async def request(
        self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> dict[str, Any]:
        if self._client is None:
            raise MCPTransportError("Streamable HTTP MCP transport is not connected")
        req_id = "rpc-" + uuid4().hex[:12]
        frame: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            frame["params"] = params
        try:
            resp = await self._client.post(
                self._endpoint,
                json=frame,
                headers=self._headers(),
                timeout=timeout or self.config.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise MCPTransportError(
                f"MCP HTTP request timed out: {method}", category="TIMEOUT"
            ) from exc
        except httpx.HTTPError as exc:
            raise MCPTransportError(
                f"MCP HTTP transport error during {method}: {exc}", category="HTTP_ERROR"
            ) from exc

        if resp.status_code >= 400:
            raise MCPTransportError(
                f"MCP HTTP server returned status {resp.status_code}", category="HTTP_STATUS"
            )
        if len(resp.content) > MAX_MCP_RESPONSE_BYTES:
            raise MCPTransportError("MCP HTTP response exceeded max bytes", category="OVERSIZE")
        if "Mcp-Session-Id" in resp.headers:
            self.session_id = resp.headers["Mcp-Session-Id"]

        msg = resp.json()
        if "error" in msg and msg["error"] is not None:
            err = msg["error"]
            raise MCPProtocolError(
                int(err.get("code", -32603)),
                str(err.get("message", "Unknown JSON-RPC error")),
                err.get("data"),
            )
        result = msg.get("result", {})
        return result if isinstance(result, dict) else {"value": result}

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if self._client is None:
            raise MCPTransportError("Streamable HTTP MCP transport is not connected")
        frame: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            frame["params"] = params
        try:
            await self._client.post(self._endpoint, json=frame, headers=self._headers())
        except httpx.HTTPError as exc:
            raise MCPTransportError(
                f"MCP HTTP notify failed: {exc}", category="HTTP_ERROR"
            ) from exc

    async def close(self) -> None:
        if self._client is not None:
            if self.session_id:
                try:
                    await self._client.delete(self._endpoint, headers=self._headers(), timeout=2.0)
                except Exception:
                    pass
            await self._client.aclose()
            self._client = None
            self.session_id = None
