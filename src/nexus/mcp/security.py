"""MCP security policies: command allowlist, remote endpoint SSRF protection, permission intersection."""

import ipaddress
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .models import MCPServerConfig, MCPTransportType, MCPTrustLevel


class MCPSecurityError(PermissionError):
    """Raised when an MCP configuration, command, endpoint, or tool violates security policy."""


DEFAULT_ALLOWED_EXECUTABLES = frozenset(
    {
        Path(sys.executable).name.lower(),
        "python",
        "python3",
        "python.exe",
    }
)

_FORBIDDEN_ENV_PREFIXES = (
    "OPENAI_",
    "ANTHROPIC_",
    "AWS_",
    "AZURE_",
    "GCP_",
    "NEXUS_API_KEY",
    "NEXUS_SECRET",
)


def validate_stdio_command(
    config: MCPServerConfig,
    *,
    allowed_executables: frozenset[str] = DEFAULT_ALLOWED_EXECUTABLES,
) -> tuple[str, ...]:
    """Validate stdio subprocess command and build minimal argv (never uses shell=True)."""
    if config.transport_type is not MCPTransportType.STDIO:
        raise MCPSecurityError("Expected stdio transport")
    if config.trust_level is MCPTrustLevel.UNTRUSTED:
        raise MCPSecurityError(
            f"Untrusted MCP server {config.server_id!r} cannot spawn local subprocess without sandbox"
        )
    cmd = config.command.strip()
    if not cmd:
        raise MCPSecurityError("MCP stdio command cannot be empty")
    exe_name = Path(cmd).name.lower()
    if exe_name not in allowed_executables:
        raise MCPSecurityError(f"MCP stdio executable not in allowlist: {cmd!r}")
    resolved_cmd = sys.executable if cmd.lower() in {"python", "python3", "python.exe"} else cmd
    for arg in config.arguments:
        if any(ch in arg for ch in ("\x00", "\n", "\r", "|", "&", ";", "`", "$(")):
            raise MCPSecurityError(f"Unsafe shell metacharacter in MCP argument: {arg!r}")
    return (resolved_cmd, *config.arguments)


def build_minimal_subprocess_env(config: MCPServerConfig) -> dict[str, str]:
    """Pass only minimal required env vars + explicitly referenced safe env vars."""
    env: dict[str, str] = {}
    for key in ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "PYTHONPATH", "PYTHONIOENCODING"):
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env["PYTHONUTF8"] = "1"
    for ref in config.environment_refs:
        if any(ref.upper().startswith(p) for p in _FORBIDDEN_ENV_PREFIXES):
            raise MCPSecurityError(f"Sensitive environment variable cannot be forwarded: {ref}")
        val = os.environ.get(ref)
        if val is not None:
            env[ref] = val
    return env


def validate_remote_endpoint(
    config: MCPServerConfig,
    *,
    allowed_hosts: frozenset[str] = frozenset(),
) -> str:
    """Validate Streamable HTTP endpoint against SSRF, private IP, and scheme rules."""
    if config.transport_type is not MCPTransportType.STREAMABLE_HTTP:
        raise MCPSecurityError("Expected streamable_http transport")
    endpoint = config.endpoint.strip()
    if not endpoint:
        raise MCPSecurityError("MCP endpoint cannot be empty")
    parsed = urlsplit(endpoint)
    host = (parsed.hostname or "").lower()
    if not host:
        raise MCPSecurityError(f"Invalid MCP endpoint host: {endpoint!r}")

    is_loopback = host in {"127.0.0.1", "localhost", "::1"}
    if is_loopback:
        if not config.allow_test_loopback:
            raise MCPSecurityError(f"Loopback MCP endpoint blocked by default: {endpoint!r}")
        if parsed.scheme not in {"http", "https"}:
            raise MCPSecurityError(f"Unsupported scheme for loopback MCP endpoint: {parsed.scheme}")
        return endpoint

    # Remote endpoints MUST use HTTPS and MUST NOT target private/link-local/metadata IPs
    if parsed.scheme != "https":
        raise MCPSecurityError(f"Remote MCP endpoint must use HTTPS: {endpoint!r}")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise MCPSecurityError(f"SSRF blocked for private/internal IP: {host}")
    except ValueError:
        # Hostname rather than literal IP; require allowlist if configured
        if host.endswith((".internal", ".local")) or host == "metadata.google.internal":
            raise MCPSecurityError(f"SSRF blocked for internal hostname: {host}") from None
    if allowed_hosts and host not in allowed_hosts:
        raise MCPSecurityError(f"MCP remote host {host!r} is not in allowlist")
    return endpoint


def intersect_permissions(
    *,
    actor_permissions: frozenset[str],
    agent_permissions: frozenset[str],
    plugin_permissions: frozenset[str] | None = None,
    server_permissions: frozenset[str] | None = None,
    tool_permissions: frozenset[str] | None = None,
) -> frozenset[str]:
    """Compute strict permission intersection across all trust layers."""
    effective = actor_permissions & agent_permissions
    if plugin_permissions is not None:
        effective &= plugin_permissions
    if server_permissions is not None:
        effective &= server_permissions
    if tool_permissions is not None:
        effective &= tool_permissions
    return effective
