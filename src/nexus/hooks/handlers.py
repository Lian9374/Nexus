"""Settings Hook Handlers (command / http / mcp_tool / prompt / agent) & JSON config loader.

Implements Section 13 semantics:
- Event -> Matcher -> Handler 3-layer declarative configuration
- Command hook: stdin JSON -> exit code 0 (success/parse JSON), exit code 2 (blocking error), other non-zero (non-blocking error)
- HTTP hook: enforces HTTPS (or loopback for local tests) + explicit URL allowlist + timeout
- MCP Tool / Prompt / Agent hook adapters with structured JSON decision parsing
"""

import asyncio
import json
import shlex
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx

from .models import (
    HookContext,
    HookDecision,
    HookDefinition,
    HookEventType,
    HookFailurePolicy,
    HookHandler,
    HookHandlerType,
    HookPermissionDecision,
    HookResult,
    HookTrustTier,
)

CC_EVENT_ALIASES: dict[str, HookEventType] = {
    "SessionStart": HookEventType.SESSION_STARTED,
    "SessionEnd": HookEventType.SESSION_ENDED,
    "UserPromptSubmit": HookEventType.USER_PROMPT_SUBMIT,
    "PreToolUse": HookEventType.BEFORE_TOOL_CALL,
    "PermissionRequest": HookEventType.PERMISSION_REQUEST,
    "PermissionDenied": HookEventType.PERMISSION_DENIED,
    "PostToolUse": HookEventType.AFTER_TOOL_RESULT,
    "PostToolUseFailure": HookEventType.ON_TOOL_ERROR,
    "PostToolBatch": HookEventType.POST_TOOL_BATCH,
    "SubagentStart": HookEventType.SUBAGENT_START,
    "SubagentStop": HookEventType.SUBAGENT_STOP,
    "Stop": HookEventType.RUN_COMPLETED,
    "StopFailure": HookEventType.RUN_FAILED,
    "PreCompact": HookEventType.BEFORE_COMPACTION,
    "PostCompact": HookEventType.AFTER_COMPACTION,
    "Notification": HookEventType.NOTIFICATION,
    "Interrupt": HookEventType.INTERRUPT,
    "PreModelSwitch": HookEventType.PRE_MODEL_SWITCH,
    "PostModelSwitch": HookEventType.POST_MODEL_SWITCH,
}


def parse_structured_hook_json(raw: Mapping[str, Any]) -> HookResult:
    """Parse structured JSON decision output (allow/ask/defer/deny, additionalContext, updatedInput)."""
    perm_raw = str(raw.get("permissionDecision") or raw.get("permission_decision") or "").strip().lower()
    perm: HookPermissionDecision | None = None
    if perm_raw in {"deny", "defer", "ask", "allow"}:
        perm = HookPermissionDecision(perm_raw)

    decision_raw = str(raw.get("decision") or "").strip().upper()
    if perm is HookPermissionDecision.DENY or decision_raw == "BLOCK":
        decision = HookDecision.BLOCK
    elif perm in {HookPermissionDecision.DEFER, HookPermissionDecision.ASK} or decision_raw == "PAUSE":
        decision = HookDecision.PAUSE
    elif raw.get("additionalContext") or raw.get("added_context"):
        decision = HookDecision.ADD_CONTEXT
    else:
        decision = HookDecision.CONTINUE

    added = raw.get("additionalContext") or raw.get("added_context")
    updated_in = raw.get("updatedInput") or raw.get("updated_input")
    return HookResult(
        decision=decision,
        permission_decision=perm,
        reason_code=str(raw.get("reasonCode") or raw.get("reason_code") or ""),
        message=str(raw.get("message") or raw.get("reason") or ""),
        annotations=dict(raw.get("annotations") or {}),
        added_context=str(added) if added is not None else None,
        updated_input=dict(updated_in) if isinstance(updated_in, Mapping) else None,
    )


def make_command_handler(
    command: str | Sequence[str],
    *,
    timeout_seconds: float = 5.0,
) -> HookHandler:
    """Create a Command Hook handler: passes event JSON via stdin; exit 0=ok/JSON, 2=block, else non-blocking."""
    argv = list(command) if not isinstance(command, str) else shlex.split(command)

    async def _run(ctx: HookContext) -> HookResult:
        stdin_bytes = json.dumps(
            {
                "event": ctx.event_type.value,
                "session_id": ctx.session_id,
                "run_id": ctx.run_id,
                "tenant_id": ctx.tenant_id,
                "actor_id": ctx.actor_id,
                "payload": ctx.payload,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=stdin_bytes), timeout=timeout_seconds
            )
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        code = proc.returncode or 0
        out_text = stdout.decode("utf-8", errors="replace").strip()
        err_text = stderr.decode("utf-8", errors="replace").strip()
        if code == 2:
            return HookResult(
                decision=HookDecision.BLOCK,
                permission_decision=HookPermissionDecision.DENY,
                reason_code="COMMAND_HOOK_EXIT_2",
                message=err_text or out_text or "Blocked by command hook (exit code 2)",
            )
        if code != 0:
            return HookResult(
                decision=HookDecision.CONTINUE,
                reason_code=f"COMMAND_HOOK_NONBLOCKING_EXIT_{code}",
                message=err_text or f"Command hook exited with non-blocking code {code}",
            )
        if out_text.startswith("{"):
            try:
                parsed = json.loads(out_text)
                if isinstance(parsed, dict):
                    return parse_structured_hook_json(parsed)
            except json.JSONDecodeError:
                pass
        return HookResult(
            decision=HookDecision.ADD_CONTEXT if out_text else HookDecision.CONTINUE,
            added_context=out_text or None,
        )

    return _run


def make_http_handler(
    url: str,
    *,
    allowed_hosts: Sequence[str] = (),
    headers: Mapping[str, str] | None = None,
    timeout_seconds: float = 5.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HookHandler:
    """Create an HTTP Hook handler enforcing HTTPS (or loopback) and explicit host allowlist."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    is_local = host in {"127.0.0.1", "localhost", "::1"}
    if not host or (parsed.scheme != "https" and not (is_local and parsed.scheme == "http")):
        raise ValueError(f"HTTP hook requires HTTPS endpoint (got {url})")
    allow_set = {h.lower() for h in allowed_hosts}
    if allow_set and host not in allow_set:
        raise PermissionError(f"HTTP hook host '{host}' not in allowlist")

    async def _run(ctx: HookContext) -> HookResult:
        body = {
            "event": ctx.event_type.value,
            "session_id": ctx.session_id,
            "run_id": ctx.run_id,
            "tenant_id": ctx.tenant_id,
            "actor_id": ctx.actor_id,
            "payload": ctx.payload,
        }
        async with httpx.AsyncClient(
            transport=transport, timeout=timeout_seconds, follow_redirects=False
        ) as client:
            resp = await client.post(url, json=body, headers=dict(headers or {}))
            if resp.status_code >= 400:
                return HookResult(
                    decision=HookDecision.CONTINUE,
                    reason_code=f"HTTP_HOOK_STATUS_{resp.status_code}",
                    message=f"HTTP hook returned {resp.status_code}",
                )
            data = resp.json()
            if isinstance(data, Mapping):
                return parse_structured_hook_json(data)
            return HookResult(decision=HookDecision.CONTINUE)

    return _run


def make_mcp_tool_handler(
    server_id: str,
    tool_name: str,
    invoker: Callable[[str, str, dict[str, Any]], Awaitable[Mapping[str, Any]]],
) -> HookHandler:
    """Create an MCP Tool Hook handler delegating to a connected MCP server tool."""

    async def _run(ctx: HookContext) -> HookResult:
        raw = await invoker(server_id, tool_name, {"event": ctx.event_type.value, **ctx.payload})
        return parse_structured_hook_json(raw)

    return _run


def make_prompt_handler(
    prompt_template: str,
    evaluator: Callable[[str, HookContext], Awaitable[Mapping[str, Any]]],
) -> HookHandler:
    """Create a single-turn LLM Prompt Hook handler (advisory/semantic check; not a hard sandbox)."""

    async def _run(ctx: HookContext) -> HookResult:
        raw = await evaluator(prompt_template, ctx)
        return parse_structured_hook_json(raw)

    return _run


def make_agent_handler(
    agent_id: str,
    verifier: Callable[[str, HookContext], Awaitable[Mapping[str, Any]]],
) -> HookHandler:
    """Create a read-only Subagent Verifier Hook handler."""

    async def _run(ctx: HookContext) -> HookResult:
        raw = await verifier(agent_id, ctx)
        return parse_structured_hook_json(raw)

    return _run


def resolve_event_type(name: str) -> HookEventType:
    if name in CC_EVENT_ALIASES:
        return CC_EVENT_ALIASES[name]
    return HookEventType(name)


def load_hooks_from_settings(
    settings: Mapping[str, Any],
    *,
    allowed_http_hosts: Sequence[str] = (),
    mcp_invoker: Callable[[str, str, dict[str, Any]], Awaitable[Mapping[str, Any]]] | None = None,
    prompt_evaluator: Callable[[str, HookContext], Awaitable[Mapping[str, Any]]] | None = None,
    agent_verifier: Callable[[str, HookContext], Awaitable[Mapping[str, Any]]] | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
) -> list[HookDefinition]:
    """Parse Event -> Matcher -> Handler settings JSON into executable HookDefinitions."""
    hooks_section = settings.get("hooks")
    if not isinstance(hooks_section, Mapping):
        return []
    definitions: list[HookDefinition] = []
    idx = 0
    for event_name, groups in hooks_section.items():
        ev_type = resolve_event_type(str(event_name))
        if not isinstance(groups, list):
            continue
        for grp in groups:
            if not isinstance(grp, Mapping):
                continue
            matcher = str(grp.get("matcher")) if grp.get("matcher") is not None else None
            entries = grp.get("hooks")
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, Mapping):
                    continue
                idx += 1
                htype = HookHandlerType(str(entry.get("type", "command")).lower())
                hook_id = str(entry.get("id") or f"settings:{ev_type.value}:{idx}")
                timeout_ms = int(entry.get("timeout_ms") or 5_000)
                async_mode = bool(entry.get("async", False))
                fail_closed = str(entry.get("failure_policy", "")).upper() == "FAIL_CLOSED"

                handler: HookHandler
                if htype is HookHandlerType.COMMAND:
                    handler = make_command_handler(
                        entry["command"], timeout_seconds=timeout_ms / 1000.0
                    )
                elif htype is HookHandlerType.HTTP:
                    handler = make_http_handler(
                        str(entry["url"]),
                        allowed_hosts=allowed_http_hosts,
                        headers=entry.get("headers"),
                        timeout_seconds=timeout_ms / 1000.0,
                        transport=http_transport,
                    )
                elif htype is HookHandlerType.MCP_TOOL:
                    if mcp_invoker is None:
                        raise ValueError("mcp_invoker required for mcp_tool hook")
                    handler = make_mcp_tool_handler(
                        str(entry["server"]), str(entry["tool"]), mcp_invoker
                    )
                elif htype is HookHandlerType.PROMPT:
                    if prompt_evaluator is None:
                        raise ValueError("prompt_evaluator required for prompt hook")
                    handler = make_prompt_handler(str(entry["prompt"]), prompt_evaluator)
                elif htype is HookHandlerType.AGENT:
                    if agent_verifier is None:
                        raise ValueError("agent_verifier required for agent hook")
                    handler = make_agent_handler(str(entry["agent"]), agent_verifier)
                else:
                    raise ValueError(f"Unsupported settings hook type: {htype}")

                definitions.append(
                    HookDefinition(
                        hook_id=hook_id,
                        name=str(entry.get("name") or hook_id),
                        event_types=(ev_type,),
                        handler=handler,
                        handler_type=htype,
                        matcher=matcher,
                        async_mode=async_mode,
                        trust_tier=HookTrustTier.PROJECT,
                        failure_policy=(
                            HookFailurePolicy.FAIL_CLOSED
                            if fail_closed
                            else HookFailurePolicy.FAIL_OPEN
                        ),
                        timeout_ms=timeout_ms,
                        source="settings.json",
                    )
                )
    return definitions
