"""Unit tests for Section 13 Hook System: 5 Settings Handlers, Matcher, Exit 0/2, Strict Priority & Async Hooks."""

import asyncio
import json
import sys
from collections.abc import Mapping
from typing import Any

import httpx
import pytest

from nexus.hooks import (
    HookContext,
    HookDecision,
    HookDefinition,
    HookDispatcher,
    HookEventType,
    HookHandlerType,
    HookPermissionDecision,
    HookRegistry,
    HookResult,
    load_hooks_from_settings,
    make_command_handler,
    make_http_handler,
)


def test_command_hook_exit_codes_0_2_and_nonblocking() -> None:
    async def _run() -> None:
        # Exit 0 with structured JSON decision
        h_ok = make_command_handler(
            [
                sys.executable,
                "-c",
                "import sys,json; d=json.load(sys.stdin); print(json.dumps({'additionalContext': 'checked:' + d['payload']['tool_name']}))",
            ]
        )
        res_ok = await h_ok(
            HookContext(event_type=HookEventType.BEFORE_TOOL_CALL, payload={"tool_name": "query_order"})
        )
        assert res_ok.decision is HookDecision.ADD_CONTEXT
        assert res_ok.added_context == "checked:query_order"

        # Exit 2 -> blocking error (BLOCK + DENY)
        h_block = make_command_handler(
            [sys.executable, "-c", "import sys; sys.stderr.write('forbidden path'); sys.exit(2)"]
        )
        res_block = await h_block(HookContext(event_type=HookEventType.BEFORE_TOOL_CALL))
        assert res_block.decision is HookDecision.BLOCK
        assert res_block.permission_decision is HookPermissionDecision.DENY
        assert "forbidden path" in res_block.message

        # Exit 1 -> non-blocking failure (CONTINUE)
        h_warn = make_command_handler([sys.executable, "-c", "import sys; sys.exit(1)"])
        res_warn = await h_warn(HookContext(event_type=HookEventType.BEFORE_TOOL_CALL))
        assert res_warn.decision is HookDecision.CONTINUE
        assert res_warn.reason_code == "COMMAND_HOOK_NONBLOCKING_EXIT_1"

    asyncio.run(_run())


def test_http_hook_https_and_allowlist_and_mock_decision() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        make_http_handler("http://external.example.com/hook")

    with pytest.raises(PermissionError, match="allowlist"):
        make_http_handler("https://untrusted.example.com/hook", allowed_hosts=["policy.corp.local"])

    async def _mock_post(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        assert body["event"] == "BEFORE_TOOL_CALL"
        return httpx.Response(
            200,
            json={"permissionDecision": "ask", "reason": "Requires manager confirmation"},
        )

    handler = make_http_handler(
        "https://policy.corp.local/check",
        allowed_hosts=["policy.corp.local"],
        transport=httpx.MockTransport(_mock_post),
    )

    async def _run() -> None:
        res = await handler(
            HookContext(event_type=HookEventType.BEFORE_TOOL_CALL, payload={"tool_name": "execute_refund"})
        )
        assert res.decision is HookDecision.PAUSE
        assert res.permission_decision is HookPermissionDecision.ASK

    asyncio.run(_run())


def test_settings_loader_matcher_and_strict_permission_priority_and_async() -> None:
    async def _mcp_invoker(server: str, tool: str, args: dict[str, Any]) -> Mapping[str, Any]:
        return {"permissionDecision": "defer", "reason": f"{server}:{tool} deferred"}

    async def _prompt_eval(template: str, ctx: HookContext) -> Mapping[str, Any]:
        return {"permissionDecision": "allow", "additionalContext": "prompt-ok"}

    async def _agent_verify(agent_id: str, ctx: HookContext) -> Mapping[str, Any]:
        return {"permissionDecision": "deny", "reason": f"blocked by {agent_id}"}

    settings = {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "execute_*",
                    "hooks": [
                        {"id": "h-allow", "type": "prompt", "prompt": "check safety"},
                        {"id": "h-defer", "type": "mcp_tool", "server": "audit", "tool": "check"},
                        {"id": "h-deny", "type": "agent", "agent": "result-reviewer"},
                    ],
                }
            ]
        }
    }
    loaded = load_hooks_from_settings(
        settings,
        mcp_invoker=_mcp_invoker,
        prompt_evaluator=_prompt_eval,
        agent_verifier=_agent_verify,
    )
    assert len(loaded) == 3
    assert {h.handler_type for h in loaded} == {
        HookHandlerType.PROMPT,
        HookHandlerType.MCP_TOOL,
        HookHandlerType.AGENT,
    }

    reg = HookRegistry()
    for h in loaded:
        reg.register(h)

    async_ran = asyncio.Event()

    async def _async_audit(ctx: HookContext) -> HookResult:
        await asyncio.sleep(0.01)
        async_ran.set()
        return HookResult(decision=HookDecision.BLOCK, message="async cannot block")

    reg.register(
        HookDefinition(
            hook_id="h-async-audit",
            name="Async Audit",
            event_types=(HookEventType.BEFORE_TOOL_CALL,),
            handler=_async_audit,
            matcher="query_*",
            async_mode=True,
        )
    )

    disp = HookDispatcher(reg)

    async def _run() -> None:
        # 1. query_order does NOT match "execute_*", only triggers async audit -> CONTINUE (non-blocking)
        s1 = await disp.dispatch(
            HookEventType.BEFORE_TOOL_CALL, payload={"tool_name": "query_order"}
        )
        assert s1.final_decision is HookDecision.CONTINUE
        assert s1.permission_decision is None
        await asyncio.wait_for(async_ran.wait(), timeout=1.0)

        # 2. execute_refund matches "execute_*": allow + defer + deny -> DENY wins (deny > defer > ask > allow)
        s2 = await disp.dispatch(
            HookEventType.BEFORE_TOOL_CALL, payload={"tool_name": "execute_refund"}
        )
        assert s2.blocked is True
        assert s2.permission_decision is HookPermissionDecision.DENY
        assert "prompt-ok" in s2.added_context

    asyncio.run(_run())
