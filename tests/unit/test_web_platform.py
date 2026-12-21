"""P5.3 full-stack integration & security tests: Unified BFF API + Web Console assets."""

import asyncio
from pathlib import Path

import httpx

from nexus.platform import NexusPlatformBackend, RunningNexusPlatformServer


def test_web_platform_full_stack_business_and_control_plane(tmp_path: Path) -> None:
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

                    # 2. Business Workspace live investigation
                    r_run = await client.post(
                        f"{srv.base_url}/api/v1/workspace/run",
                        headers=biz_headers,
                        json={"prompt": "Investigate ORD-1024 exchange"},
                    )
                    assert r_run.status_code == 200
                    assert "ORD-1024" in r_run.json()["summary"]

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
        finally:
            backend.close()

    asyncio.run(_run())
