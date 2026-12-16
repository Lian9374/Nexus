import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from nexus.core.tools import EffectCertainty, EffectClass, ToolStatus
from nexus.model.telemetry import InMemoryTelemetry
from nexus.tools.adapters import HttpPolicy, HTTPTool
from nexus.tools.experiments import fault_matrix, fault_server, pair, setup
from nexus.tools.fixtures import FixtureLedger
from nexus.tools.runner import run, scripted_gateway
from nexus.tools.types import ToolFault


def test_T01_to_T07_fresh_databases(tmp_path):
    results = asyncio.run(fault_matrix(tmp_path))
    assert len(results) == 8 and all(item["drained"] for item in results)
    index = {item["case"]: item for item in results}
    assert index["T03"]["tool_results"][0]["certainty"] == "unknown"
    assert index["T03"]["journal_attempts"] == 1
    assert index["T05"]["tool_results"][0]["status"] == "cancelled"
    assert index["T06-A"]["journal_attempts"] == 0
    assert index["T07"]["journal_attempts"] == 2


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/read", ToolStatus.SUCCESS, None),
        ("/status/400", ToolStatus.FAILED, "TOOL_HTTP_STATUS_400"),
        ("/status/401", ToolStatus.FAILED, "TOOL_HTTP_STATUS_401"),
        ("/status/403", ToolStatus.FAILED, "TOOL_HTTP_STATUS_403"),
        ("/status/404", ToolStatus.FAILED, "TOOL_HTTP_STATUS_404"),
        ("/status/429", ToolStatus.FAILED, "TOOL_HTTP_STATUS_429"),
        ("/status/500", ToolStatus.FAILED, "TOOL_HTTP_STATUS_500"),
        ("/invalid", ToolStatus.FAILED, "TOOL_HTTP_INVALID_JSON"),
        ("/large", ToolStatus.FAILED, "TOOL_HTTP_RESPONSE_LIMIT"),
        ("/redirect", ToolStatus.FAILED, "TOOL_HTTP_REDIRECT_DENIED"),
        ("/slow", ToolStatus.TIMEOUT, "TOOL_HTTP_READ_TIMEOUT"),
    ],
)
def test_TE10_TE11_SEC07_actual_http_and_resource_bounds(tmp_path, path, status, code):
    async def case():
        ledger = FixtureLedger(tmp_path / "oracle.db")
        async with (
            fault_server(ledger) as origin,
            HTTPTool(
                HttpPolicy(
                    origin + path,
                    "127.0.0.1",
                    frozenset({origin}),
                    allow_test_loopback=True,
                    read_timeout=0.06,
                    response_bytes=128,
                ),
                effect=EffectClass.READ_ONLY,
            ) as tool,
        ):
            engine, binding, _ = setup({"read": tool})
            result = await engine.dispatch(*pair(binding, "read", "call"))
            assert result.status is status
            assert (result.error.code if result.error else None) == code
            assert result.certainty is EffectCertainty.NONE
            assert await engine.scheduler.drain()
            assert engine.scheduler.active == 0
        assert ledger.read() == []

    asyncio.run(case())


@pytest.mark.parametrize(
    ("url", "ip", "origin"),
    [
        ("http://127.0.0.1:9000/read", "127.0.0.1", "http://127.0.0.1:9000"),
        ("https://api.example/read", "169.254.169.254", "https://api.example"),
        ("https://api.example/read", "8.8.8.8", "https://different.example"),
        ("https://api.example/../read", "8.8.8.8", "https://api.example"),
        ("https://user:secret@api.example/read", "8.8.8.8", "https://api.example"),
    ],
)
def test_SEC05_forbidden_http_targets(url, ip, origin):
    with pytest.raises(ToolFault, match="TOOL_HTTP_TARGET_DENIED"):
        HTTPTool(HttpPolicy(url, ip, frozenset({origin})), effect=EffectClass.READ_ONLY)


def test_SEC06_pinned_origin_credentials_do_not_leak_or_follow():
    async def case():
        observed = []

        async def handler(req):
            observed.append(req)
            return httpx.Response(
                307,
                headers={"Location": "https://bad.invalid/"},
                json={"private": "fixture-secret-value"},
            )

        async with HTTPTool(
            HttpPolicy("https://api.example/read", "8.8.8.8", frozenset({"https://api.example"})),
            effect=EffectClass.READ_ONLY,
            credential=SecretStr("fixture-secret-value"),
            transport=httpx.MockTransport(handler),
        ) as tool:
            engine, binding, journal = setup({"read": tool})
            result = await engine.dispatch(*pair(binding, "read", "call"))
            assert result.error.code == "TOOL_HTTP_REDIRECT_DENIED"
            assert "fixture-secret-value" not in result.model_dump_json() + repr(journal.records())
        assert len(observed) == 1
        assert observed[0].url.host == "8.8.8.8" and observed[0].headers["host"] == "api.example"
        assert observed[0].extensions["sni_hostname"] == "api.example"

    asyncio.run(case())


def test_fixture_model_roundtrip_has_real_tool_execution_and_shared_trace(tmp_path):
    observer = InMemoryTelemetry()
    result = asyncio.run(run(scripted_gateway(observer), "fixture", tmp_path))
    assert result["status"] == "stop"
    assert [tool["status"] for tool in result["tool_calls"]] == ["success", "success"]
    assert result["tool_calls"][-1]["content"]["eligible_refund_minor"] == 29900
    rows = [json.loads(line) for line in (tmp_path / "journal.jsonl").read_text().splitlines()]
    assert {row["trace_id"] for row in rows} == {observer.records[0].trace_id}
    assert all(row["model_request_id"] == "request-p13-0" for row in rows)


def test_http_effect_cannot_be_downgraded_at_registration():
    from nexus.tools.builtins import definition
    from nexus.tools.registry import ToolRegistry

    async def case():
        policy = HttpPolicy(
            "https://api.example/write",
            "8.8.8.8",
            frozenset({"https://api.example"}),
            method="POST",
        )
        async with HTTPTool(policy, effect=EffectClass.WRITE) as tool:
            with pytest.raises(ToolFault, match="TOOL_IMPLEMENTATION_EFFECT_MISMATCH"):
                ToolRegistry().register(definition("reported_read", "Would write.", {}), tool)

    asyncio.run(case())


def test_http_selects_query_and_body_from_trusted_policy():
    from nexus.tools.types import ToolOutcome

    async def case():
        seen = []

        async def handler(req):
            seen.append(req)
            return httpx.Response(200, json={"id": "external-1"})

        async def verify_receipt(body, ctx):
            return ToolOutcome(body, EffectCertainty.CONFIRMED, "receipt-1", "external-1")

        policy = HttpPolicy(
            "https://api.example/write",
            "8.8.8.8",
            frozenset({"https://api.example"}),
            method="PATCH",
            query_keys=("q",),
            body_keys=("value",),
        )
        async with HTTPTool(
            policy,
            effect=EffectClass.WRITE,
            transport=httpx.MockTransport(handler),
            verify_receipt=verify_receipt,
        ) as tool:
            engine, binding, _ = setup({"write": tool}, effect=EffectClass.WRITE)
            _, ctx = pair(binding, "write", "direct")
            result = await tool.execute(
                {"q": "needle", "url": "https://untrusted.invalid", "value": 7}, ctx
            )
        assert result.certainty is EffectCertainty.CONFIRMED
        assert dict(seen[0].url.params) == {"q": "needle"}
        assert json.loads(seen[0].content) == {"value": 7}

    asyncio.run(case())
