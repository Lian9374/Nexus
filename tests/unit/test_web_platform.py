"""P5.3 full-stack integration & security tests: Unified BFF API + Web Console assets."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from nexus.model.config import detect_live_selection, load_provider, parse_dotenv
from nexus.model.smoke import FixtureBytes
from nexus.model.transport import HttpTransport
from nexus.platform import NexusPlatformBackend, RunningNexusPlatformServer


def test_web_platform_full_stack_business_and_control_plane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEXUS_MODEL_PROVIDER", "offline")
    async def _run() -> None:
        backend = NexusPlatformBackend(tmp_path / "platform-data")
        try:
            with RunningNexusPlatformServer(backend) as srv:
                dev_headers = {
                    "X-Nexus-Tenant": "tenant-commerce",
                    "X-Nexus-Actor": "operator-1",
                    "X-Nexus-Role": "developer_admin",
                }
                biz_headers = {
                    "X-Nexus-Tenant": "tenant-commerce",
                    "X-Nexus-Actor": "cs-agent-1",
                    "X-Nexus-Role": "business_operator",
                }
                async with httpx.AsyncClient() as client:
                    # 1. Static Web Console assets served cleanly
                    r_html = await client.get(f"{srv.base_url}/")
                    assert r_html.status_code == 200
                    assert "Nexus Platform v1.0" in r_html.text

                    r_css = await client.get(f"{srv.base_url}/styles.css")
                    assert r_css.status_code == 200
                    assert "#0b101b" in r_css.text

                    r_js = await client.get(f"{srv.base_url}/app.js")
                    assert r_js.status_code == 200
                    assert "Business Workspace" in r_js.text

                    landing_redirect = await client.get(f"{srv.base_url}/landing")
                    assert landing_redirect.status_code == 308
                    assert landing_redirect.headers["Location"] == "/landing/"

                    landing = await client.get(f"{srv.base_url}/landing/")
                    assert landing.status_code == 200
                    assert "Intelligence Built For Certainty" in landing.text
                    assert (
                        "media-src 'self' https://r2.motionsites.dev"
                        in landing.headers["Content-Security-Policy"]
                    )
                    assert (
                        "media-src 'self' https://r2.motionsites.dev"
                        in r_html.headers["Content-Security-Policy"]
                    )
                    r_health = await client.get(f"{srv.base_url}/healthz")
                    assert "r2.motionsites.dev" not in r_health.headers["Content-Security-Policy"]

                    # 2. Business Workspace live investigation + SSE streaming endpoint
                    r_run = await client.post(
                        f"{srv.base_url}/api/v1/workspace/run",
                        headers=biz_headers,
                        json={"prompt": "Investigate ORD-1024 exchange"},
                    )
                    assert r_run.status_code == 200
                    assert "ORD-1024" in r_run.json()["summary"]

                    r_stream = await client.post(
                        f"{srv.base_url}/api/v1/workspace/stream",
                        headers=biz_headers,
                        json={"prompt": "Investigate ORD-1024 exchange", "agent_id": "auto"},
                    )
                    assert r_stream.status_code == 200
                    assert "text/event-stream" in r_stream.headers["content-type"]
                    assert "event: meta" in r_stream.text
                    assert "event: react_step" in r_stream.text
                    assert "event: delta" in r_stream.text
                    assert "event: done" in r_stream.text

                    # 3. Commerce Overview (PII-masked addresses) + Approve & Execute Exchange Saga
                    r_ov = await client.get(
                        f"{srv.base_url}/api/v1/commerce/overview", headers=biz_headers
                    )
                    assert r_ov.status_code == 200
                    ov = r_ov.json()
                    assert len(ov["orders"]) == 2
                    assert all("****" in o["shipping_address_ref"] for o in ov["orders"])
                    ex_prop = next(p for p in ov["proposals"] if p["saga_type"] == "product-exchange")

                    # Cross-tenant approval rejected (404)
                    r_xt = await client.post(
                        f"{srv.base_url}/api/v1/commerce/proposals/{ex_prop['proposal_id']}/approve",
                        headers={"X-Nexus-Tenant": "attacker", "X-Nexus-Actor": "evil"},
                    )
                    assert r_xt.status_code == 404

                    # Legitimate approval executes Saga across independent Inventory/Fulfillment/Order DBs
                    r_app = await client.post(
                        f"{srv.base_url}/api/v1/commerce/proposals/{ex_prop['proposal_id']}/approve",
                        headers=biz_headers,
                    )
                    assert r_app.status_code == 200
                    assert r_app.json()["saga"]["execution_status"] == "COMPLETED"

                    # Verify stock decremented & order EXCHANGED via live overview
                    ov2 = (
                        await client.get(
                            f"{srv.base_url}/api/v1/commerce/overview", headers=biz_headers
                        )
                    ).json()
                    sku = next(i for i in ov2["inventory"] if i["sku_id"] == "SKU-HEADPHONES-WHITE")
                    assert sku["available_stock"] == 9
                    assert sku["allocated_stock"] == 1

                    # 4. Automation Center: Enable -> Manual Run (idempotent) -> Pause
                    r_en = await client.post(
                        f"{srv.base_url}/api/v1/automations/daily-operations-report/enable",
                        headers=biz_headers,
                    )
                    assert r_en.status_code == 200
                    assert r_en.json()["status"] == "ENABLED"

                    r_m1 = await client.post(
                        f"{srv.base_url}/api/v1/automations/daily-operations-report/run",
                        headers=biz_headers,
                        json={"idempotency_key": "web-idem-1"},
                    )
                    assert r_m1.status_code == 201
                    r_m2 = await client.post(
                        f"{srv.base_url}/api/v1/automations/daily-operations-report/run",
                        headers=biz_headers,
                        json={"idempotency_key": "web-idem-1"},
                    )
                    assert r_m2.status_code == 200 and r_m2.json()["deduplicated"] is True

                    # 5. Developer Control Plane: Agents, Skills, Hooks RBAC & Core Lock, Readiness Matrix
                    assert (
                        await client.get(f"{srv.base_url}/api/v1/studio/agents", headers=dev_headers)
                    ).json()["count"] == 5
                    assert (
                        await client.get(f"{srv.base_url}/api/v1/studio/skills", headers=dev_headers)
                    ).json()["count"] >= 8

                    # Business operator cannot disable hooks (403)
                    r_rbac = await client.post(
                        f"{srv.base_url}/api/v1/studio/hooks/core:tool-audit/disable",
                        headers=biz_headers,
                    )
                    assert r_rbac.status_code == 403

                    # Even developer_admin cannot disable non-disableable core security hook (403)
                    r_core = await client.post(
                        f"{srv.base_url}/api/v1/studio/hooks/core:tool-risk/disable",
                        headers=dev_headers,
                    )
                    assert r_core.status_code == 403

                    # Honest Readiness Matrix reports collaborator modules as NOT_INTEGRATED
                    ready = (
                        await client.get(
                            f"{srv.base_url}/api/v1/studio/readiness", headers=dev_headers
                        )
                    ).json()["items"]
                    assert any(r["backend"] == "NOT_INTEGRATED" for r in ready)

                    llm_info = (
                        await client.get(f"{srv.base_url}/api/v1/studio/llm", headers=dev_headers)
                    ).json()
                    assert llm_info["mode"] == "offline"
        finally:
            backend.close()

    asyncio.run(_run())


def test_deepseek_provider_config_and_multi_turn_workspace_tool_calling(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "NEXUS_MODEL_PROVIDER=deepseek\n"
        "DEEPSEEK_API_KEY=sk-synthetic-deepseek-key\n"
        "DEEPSEEK_MODEL=deepseek-chat\n"
        "DEEPSEEK_BASE_URL=https://api.deepseek.com\n",
        encoding="utf-8",
    )
    parsed = parse_dotenv(env_file)
    assert detect_live_selection(parsed) == "deepseek"
    settings = load_provider("deepseek", environ=parsed)
    assert settings.options.base_url == "https://api.deepseek.com/v1"
    assert settings.options.max_token_field == "max_tokens"
    assert settings.options.models[settings.alias] == "deepseek-chat"

    call_count = 0
    captured_payloads: list[dict[str, object]] = []

    async def mock_deepseek(req: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert str(req.url) == "https://api.deepseek.com/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer sk-synthetic-deepseek-key"
        body = json.loads(req.content.decode("utf-8"))
        assert "max_tokens" in body and "max_completion_tokens" not in body
        captured_payloads.append(body)

        if call_count == 1:
            sse = (
                'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"","tool_calls":[{"index":0,"id":"call_ds_1","type":"function","function":{"name":"query_order","arguments":""}}]}}]}\n\n'
                'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"order_id\\":\\"ORD-1024\\"}"}}]},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":180,"completion_tokens":20,"total_tokens":200,"prompt_cache_hit_tokens":64}}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
        else:
            sse = (
                'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"已通过 DeepSeek 核查 ORD-1024（状态 PAID，实付 69900 分），请在审批栏授权换货 Saga。"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":260,"completion_tokens":32,"total_tokens":292,"prompt_cache_hit_tokens":128}}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=FixtureBytes(sse, size=64),
        )

    backend = NexusPlatformBackend(tmp_path / "ds-data")
    transport = HttpTransport(transport=httpx.MockTransport(mock_deepseek))
    try:
        status = backend.llm_status(environ=parsed)
        assert status == {
            "mode": "live",
            "provider": "deepseek",
            "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
        }
        assert "sk-synthetic" not in json.dumps(status)

        rec = backend.run_workspace_query(
            tenant_id="tenant-commerce",
            actor_id="operator-1",
            prompt="核查 ORD-1024 换货资格",
            agent_id="commerce-supervisor",
            skills=["product-exchange"],
            environ=parsed,
            transport=transport,
        )
        assert call_count == 2
        assert rec["llm"]["mode"] == "live"
        assert rec["llm"]["provider"] == "deepseek"
        assert rec["llm"]["model"] == "deepseek-chat"
        assert rec["llm"]["input_tokens"] == 440
        assert rec["llm"]["output_tokens"] == 52
        assert rec["llm"]["cached_input_tokens"] == 192
        assert rec["tool_trace"] == [
            {"tool": "query_order", "status": "SUCCESS", "evidence_ref": "order:ORD-1024"}
        ]
        assert len(rec["react_steps"]) == 2
        assert rec["react_steps"][0]["phase"] == "react_step"
        assert rec["react_steps"][1]["phase"] == "final"
        assert "DeepSeek" in rec["summary"]
    finally:
        asyncio.run(transport.aclose())
        backend.close()


def test_autonomous_agent_delegation_and_skill_activation_react(tmp_path: Path) -> None:
    env = {
        "NEXUS_MODEL_PROVIDER": "deepseek",
        "DEEPSEEK_API_KEY": "sk-synthetic-auto-key",
        "DEEPSEEK_MODEL": "deepseek-chat",
    }
    round_num = 0

    async def mock_auto_react(req: httpx.Request) -> httpx.Response:
        nonlocal round_num
        round_num += 1
        if round_num == 1:
            sse = (
                'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"先自主委派财务核查员并激活订单取消技能，再核查订单 ORD-2048。","tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"delegate_agent","arguments":""}},{"index":1,"id":"call_2","type":"function","function":{"name":"activate_skill","arguments":""}}]}}]}\n\n'
                'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"agent_id\\":\\"finance-investigator\\",\\"reason\\":\\"涉及退款资金安全核查\\"}"}},{"index":1,"function":{"arguments":"{\\"skill_name\\":\\"order-cancellation\\",\\"reason\\":\\"加载订单取消标准规程\\"}"}}]},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":200,"completion_tokens":35,"total_tokens":235,"prompt_cache_hit_tokens":0}}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
        elif round_num == 2:
            sse = (
                'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"已切换专家与技能，现在查询 ORD-2048 实时状态。","tool_calls":[{"index":0,"id":"call_3","type":"function","function":{"name":"query_order","arguments":""}}]}}]}\n\n'
                'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{\\"order_id\\":\\"ORD-2048\\"}"}}]},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":320,"completion_tokens":25,"total_tokens":345,"prompt_cache_hit_tokens":180}}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
        else:
            sse = (
                'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"**核查完成**：ORD-2048 尚未发货，可走审批取消。"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":400,"completion_tokens":20,"total_tokens":420,"prompt_cache_hit_tokens":280}}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=FixtureBytes(sse, size=64),
        )

    backend = NexusPlatformBackend(tmp_path / "auto-data")
    transport = HttpTransport(transport=httpx.MockTransport(mock_auto_react))
    try:
        rec = backend.run_workspace_query(
            tenant_id="tenant-commerce",
            actor_id="operator-1",
            prompt="核查 ORD-2048 能否取消退款",
            agent_id="auto",
            skills=[],
            environ=env,
            transport=transport,
        )
        assert round_num == 3
        assert rec["agent_id"] == "finance-investigator"
        assert "order-cancellation" in rec["skills"]
        assert len(rec["delegations"]) == 1
        assert len(rec["react_steps"]) == 3
        assert "自主委派财务核查员" in rec["react_steps"][0]["thought"]
        assert rec["react_steps"][1]["actions"][0]["tool"] == "query_order"
        assert rec["react_steps"][2]["phase"] == "final"
    finally:
        asyncio.run(transport.aclose())
        backend.close()
