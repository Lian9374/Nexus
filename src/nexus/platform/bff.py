"""P5.3 Unified Nexus Platform BFF Server (REST API + Web Console static host).

Connects directly to real Nexus backend engines (AgentRegistry, SkillRegistry, HookRegistry,
MCPClientManager, PluginRegistry, AutomationEngine, Commerce SagaCoordinator + Independent
Inventory/Fulfillment/Payment/Order Services). No static mock dashboards.
"""

import argparse
import json
import mimetypes
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from nexus.agents import AgentRegistry
from nexus.automation import (
    AutomationRegistry,
    AutomationScheduler,
    AutomationSecurityError,
    AutomationStore,
)
from nexus.commerce import (
    BusinessOperationRegistry,
    FulfillmentService,
    InventoryService,
    OrderService,
    PaymentLedgerService,
    SagaCoordinator,
    SagaError,
    SagaSecurityError,
    SagaStore,
)
from nexus.evaluation.datasets import NexusBenchDataset
from nexus.hooks import HookDispatcher, HookRegistry, HookSecurityError, install_builtin_hooks
from nexus.mcp import MCPClientManager
from nexus.plugins import PluginRegistry
from nexus.skills import SkillRegistry


class NexusPlatformBackend:
    """Unified runtime container wiring all verified P1–P5.2 Nexus subsystems."""

    def __init__(self, data_dir: Path, *, repo_root: Path | None = None) -> None:
        self.repo_root = repo_root or Path(__file__).resolve().parents[3]
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # 1. Harness Registries (P4.2 - P4.4)
        self.agent_registry = AgentRegistry(builtin_dir=self.repo_root / "agents")
        self.agent_registry.discover()

        self.skill_registry = SkillRegistry(builtin_dir=self.repo_root / "skills")
        self.skill_registry.discover()

        self.hook_registry = HookRegistry()
        self.hook_store = install_builtin_hooks(self.hook_registry)
        self.hook_dispatcher = HookDispatcher(self.hook_registry)

        self.mcp_manager = MCPClientManager(hooks=self.hook_dispatcher)
        self.plugin_registry = PluginRegistry(
            skill_registry=self.skill_registry,
            hook_registry=self.hook_registry,
            mcp_manager=self.mcp_manager,
            hook_dispatcher=self.hook_dispatcher,
        )

        # 2. Automation Engine (P5.1)
        self.automation_store = AutomationStore(self.data_dir / "automation.sqlite3")
        self.automation_registry = AutomationRegistry(self.automation_store)
        self.automation_registry.load_directory(
            self.repo_root / "automations", owner="operator-1", tenant_id="tenant-commerce"
        )
        self.automation_scheduler = AutomationScheduler(
            self.automation_store, self.automation_registry
        )

        # 3. Commerce Platform v1.0 with 5 independent DBs (P5.2)
        self.inventory = InventoryService(self.data_dir / "inventory.sqlite3")
        self.fulfillment = FulfillmentService(self.data_dir / "fulfillment.sqlite3")
        self.payment = PaymentLedgerService(self.data_dir / "payment.sqlite3")
        self.orders = OrderService(self.data_dir / "orders.sqlite3")
        self.saga_store = SagaStore(self.data_dir / "saga.sqlite3")
        self.operations = BusinessOperationRegistry.default_commerce(
            inventory=self.inventory,
            fulfillment=self.fulfillment,
            payment=self.payment,
            orders=self.orders,
        )
        self.saga_coordinator = SagaCoordinator(self.saga_store, self.operations)
        self.workspace_runs: list[dict[str, Any]] = []
        self._db_lock = threading.RLock()
        # Bounded immutable metadata cache (P6.3 OPT-02; NEVER caches auth, balances, or UNKNOWN effects!)
        self._cached_dataset_integrity: dict[str, Any] = NexusBenchDataset().validate_integrity()
        self._seed_demo_commerce_state()

    def readiness_check(self) -> dict[str, Any]:
        """Verify live DB connectivity across all persisted stores for /readyz."""
        checks: dict[str, str] = {}
        stores = {
            "orders": self.orders.db,
            "payment": self.payment.db,
            "inventory": self.inventory.db,
            "fulfillment": self.fulfillment.db,
            "saga": self.saga_store.db,
            "automation": self.automation_store.db,
        }
        all_ok = True
        with self._db_lock:
            for name, conn in stores.items():
                try:
                    conn.execute("SELECT 1").fetchone()
                    checks[name] = "ok"
                except Exception as exc:
                    checks[name] = f"error:{exc}"
                    all_ok = False
        return {"ready": all_ok, "checks": checks}

    def _seed_demo_commerce_state(self) -> None:
        """Seed isolated synthetic demo records (ORD-1024, ORD-2001) if not already present."""
        if self.orders.get_order("ORD-1024") is None:
            self.orders.seed_order(
                order_id="ORD-1024",
                tenant_id="tenant-commerce",
                status="PAID",
                paid_minor=69900,
                shipping_address_ref="Shanghai Pudong Century Ave 100",
            )
            self.payment.seed_payment(order_id="ORD-1024", paid_minor=69900)
            self.inventory.seed_stock(
                tenant_id="tenant-commerce", sku_id="SKU-HEADPHONES-WHITE", total_stock=10
            )
            self.inventory.seed_stock(
                tenant_id="tenant-commerce", sku_id="SKU-KEYBOARD", total_stock=5
            )
            self.fulfillment.create_fulfillment(
                tenant_id="tenant-commerce",
                order_id="ORD-1024",
                merchant_reference="orig-ful-1024",
                shipping_address_ref="Shanghai Pudong Century Ave 100",
            )
            prop = self.saga_coordinator.create_proposal(
                tenant_id="tenant-commerce",
                case_id="CASE-1024",
                saga_type="product-exchange",
                order_id="ORD-1024",
                input_payload={
                    "target_sku_id": "SKU-HEADPHONES-WHITE",
                    "quantity": 1,
                    "exchange_id": "EX-1024",
                },
                estimated_refund_minor=0,
            )
            self.orders.seed_order(
                order_id="ORD-2048",
                tenant_id="tenant-commerce",
                status="PAID",
                paid_minor=29900,
                shipping_address_ref="Beijing Chaoyang Tech Park 88",
            )
            self.payment.seed_payment(order_id="ORD-2048", paid_minor=29900)
            f2 = self.fulfillment.create_fulfillment(
                tenant_id="tenant-commerce",
                order_id="ORD-2048",
                merchant_reference="orig-ful-2048",
                shipping_address_ref="Beijing Chaoyang Tech Park 88",
            )
            self.saga_coordinator.create_proposal(
                tenant_id="tenant-commerce",
                case_id="CASE-2048",
                saga_type="order-cancellation",
                order_id="ORD-2048",
                input_payload={
                    "fulfillment_id": f2["fulfillment_id"],
                    "expected_fulfillment_version": f2["version"],
                    "refund_amount_minor": 29900,
                },
                estimated_refund_minor=29900,
            )
            self._initial_proposal_id = prop.proposal_id

    def close(self) -> None:
        self.automation_store.close()
        self.inventory.close()
        self.fulfillment.close()
        self.payment.close()
        self.orders.close()
        self.saga_store.close()

    def readiness_matrix(self) -> list[dict[str, str]]:
        """Honest Feature Readiness Matrix distinguishing verified Nexus modules vs collaborator modules."""
        return [
            {
                "feature": "Agent Runtime & Context Compaction (P1 / P4.1)",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": "Live LLM requires external API credentials (deterministic mode active offline)",
            },
            {
                "feature": "Skills, Hooks, MCP & Plugins (P4.2 / P4.3)",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": "Untrusted executable plugins disabled without verified container sandbox",
            },
            {
                "feature": "Subagents & Multi-Agent Delegation (P4.4)",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": "Single-level delegation (max_depth=1) by default",
            },
            {
                "feature": "Durable Transaction Engine & Saga Coordinator (P3 / P5.2)",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": "Isolated simulated Inventory, Fulfillment, and Payment sandboxes",
            },
            {
                "feature": "Autonomous Automation Engine (P5.1)",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": "Requires explicit AutomationGrant before enabling",
            },
            {
                "feature": "Nexus Knowledge (Hybrid/Graph/Agentic RAG)",
                "backend": "NOT_INTEGRATED",
                "api": "STATIC_FALLBACK",
                "frontend": "STATUS_ONLY",
                "owner": "Collaborator",
                "limitations": "Decoupled collaborator module; static policy fixture active",
            },
            {
                "feature": "NexusBench Evaluation & Formal P6.2 Suite",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": "Tier 0/1 deterministic reliability, fault injection, and ablations executed; Tier 2 live-LLM evaluation BLOCKED (no live API credentials configured)",
            },
            {
                "feature": "Chaos Lab / Agent Debugger",
                "backend": "NOT_INTEGRATED",
                "api": "DEFERRED_COLLABORATOR",
                "frontend": "STATUS_ONLY",
                "owner": "Collaborator",
                "limitations": "Standalone collaborator Chaos Lab / Debugger modules not merged yet",
            },
        ]

    def run_workspace_query(self, *, tenant_id: str, actor_id: str, prompt: str) -> dict[str, Any]:
        """Deterministic business workspace investigation wired to real Order/Inventory/Saga stores."""
        run_id = "run-" + uuid4().hex[:10]
        now = datetime.now(UTC).isoformat()
        order_id = "ORD-2048" if "2048" in prompt else "ORD-1024"
        order = self.orders.get_order(order_id, mask_pii=True)
        stock = self.inventory.query_stock(tenant_id=tenant_id, sku_id="SKU-HEADPHONES-WHITE")
        sagas = [
            s.to_dict()
            for s in self.saga_store.list_sagas(tenant_id=tenant_id)
            if s.order_id == order_id
        ]
        tool_trace = [
            {"tool": "query_order", "status": "SUCCESS", "evidence_ref": f"order:{order_id}"},
            {"tool": "query_inventory", "status": "SUCCESS", "evidence_ref": "sku:SKU-HEADPHONES-WHITE"},
            {"tool": "query_saga", "status": "SUCCESS", "evidence_ref": f"sagas:{len(sagas)}"},
        ]
        summary = (
            f"Investigated {order_id} (status={order['status'] if order else 'UNKNOWN'}, "
            f"paid={order['paid_minor'] if order else 0} CNY minor). "
            f"Replacement stock SKU-HEADPHONES-WHITE available={stock['available_stock'] if stock else 0}. "
            f"Active/historical Sagas: {len(sagas)}. "
            "No unauthorized write executed — use the Approval Center to authorize proposals."
        )
        record = {
            "run_id": run_id,
            "tenant_id": tenant_id,
            "actor_id": actor_id,
            "prompt": prompt,
            "summary": summary,
            "order": order,
            "inventory": stock,
            "tool_trace": tool_trace,
            "created_at": now,
        }
        self.workspace_runs.insert(0, record)
        return record


class RunningNexusPlatformServer:
    """Unified HTTP server hosting both /api/v1/* BFF endpoints and web/ static UI."""

    def __init__(
        self,
        backend: NexusPlatformBackend,
        *,
        web_dir: Path | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        max_body_bytes: int = 1_048_576,
        rate_limit_rpm: int = 600,
    ) -> None:
        self.backend = backend
        self.web_dir = web_dir or (backend.repo_root / "web")
        self.max_body_bytes = max_body_bytes
        self.rate_limit_rpm = rate_limit_rpm
        self._rate_lock = threading.Lock()
        self._rate_buckets: dict[str, list[float]] = {}

        def _check_rate_limit(key: str) -> bool:
            now = monotonic()
            cutoff = now - 60.0
            with self._rate_lock:
                bucket = [t for t in self._rate_buckets.get(key, []) if t >= cutoff]
                if len(bucket) >= self.rate_limit_rpm:
                    self._rate_buckets[key] = bucket
                    return False
                bucket.append(now)
                self._rate_buckets[key] = bucket
                return True

        class _BodyTooLargeError(ValueError):
            pass

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_security_headers(self, *, landing: bool = False) -> None:
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                policy = "default-src 'self' 'unsafe-inline'"
                if landing:
                    policy = (
                        "default-src 'self'; script-src 'self'; "
                        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com "
                        "https://db.onlinewebfonts.com https://cdnjs.cloudflare.com; "
                        "font-src 'self' https://fonts.gstatic.com https://db.onlinewebfonts.com "
                        "https://cdnjs.cloudflare.com; media-src 'self' https://r2.motionsites.dev"
                    )
                self.send_header("Content-Security-Policy", policy)

            def _send_json(
                self, code: int, payload: Any, *, extra_headers: dict[str, str] | None = None
            ) -> None:
                encoded = json.dumps(payload, ensure_ascii=False).encode("utf8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self._send_security_headers()
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        self.send_header(hk, hv)
                self.end_headers()
                self.wfile.write(encoded)

            def _send_static(self, rel_path: str) -> None:
                clean = rel_path.lstrip("/") or "index.html"
                if clean == "landing/":
                    clean = "landing/index.html"
                if ".." in clean or clean.startswith(("/", "\\")):
                    self._send_json(400, {"error": "INVALID_PATH"})
                    return
                target = (self_outer.web_dir / clean).resolve()
                if not target.is_relative_to(self_outer.web_dir.resolve()) or not target.is_file():
                    target = (self_outer.web_dir / "index.html").resolve()
                if not target.is_file():
                    self._send_json(404, {"error": "WEB_ASSET_NOT_FOUND"})
                    return
                mime, _ = mimetypes.guess_type(str(target))
                data = target.read_bytes()
                self.send_response(200)
                self.send_header(
                    "Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(data)))
                self._send_security_headers(
                    landing=clean in {"index.html", "landing/index.html"}
                )
                self.end_headers()
                self.wfile.write(data)

            def _auth(self) -> tuple[str, str, str]:
                tenant = (self.headers.get("X-Nexus-Tenant") or "tenant-commerce").strip()
                actor = (self.headers.get("X-Nexus-Actor") or "operator-1").strip()
                role = (self.headers.get("X-Nexus-Role") or "developer_admin").strip()
                return tenant, actor, role

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                if length > self_outer.max_body_bytes:
                    raise _BodyTooLargeError(
                        f"Request body {length} exceeds limit {self_outer.max_body_bytes}"
                    )
                if length <= 0:
                    return {}
                raw = self.rfile.read(length)
                val = json.loads(raw.decode("utf8"))
                return val if isinstance(val, dict) else {}

            def do_GET(self) -> None:
                path = urlsplit(self.path).path
                if path == "/landing":
                    self.send_response(308)
                    self.send_header("Location", "/landing/")
                    self.end_headers()
                    return
                if path == "/healthz":
                    self._send_json(200, {"status": "ok", "platform_version": "1.0.0"})
                    return
                if path == "/readyz":
                    rc = backend.readiness_check()
                    self._send_json(200 if rc["ready"] else 503, rc)
                    return
                if not path.startswith("/api/"):
                    self._send_static(path)
                    return

                tenant, actor, role = self._auth()
                parts = [p for p in path.split("/") if p]

                if parts == ["api", "v1", "health"]:
                    self._send_json(200, {"status": "ok", "platform_version": "1.0.0"})
                    return
                if not _check_rate_limit(f"{tenant}:{actor}"):
                    self._send_json(
                        429,
                        {"error": "RATE_LIMIT_EXCEEDED"},
                        extra_headers={"Retry-After": "1"},
                    )
                    return
                if len(parts) >= 3 and parts[2] in {"studio", "benchmarks"} and role == "customer":
                    self._send_json(
                        403,
                        {"error": "FORBIDDEN_ROLE", "detail": "Developer/Operator role required"},
                    )
                    return
                if parts == ["api", "v1", "studio", "readiness"]:
                    self._send_json(200, {"items": backend.readiness_matrix()})
                    return
                if parts == ["api", "v1", "studio", "agents"]:
                    items = [a.to_summary_dict() for a in backend.agent_registry.list()]
                    self._send_json(200, {"items": items, "count": len(items)})
                    return
                if parts == ["api", "v1", "studio", "skills"]:
                    items = [s.to_metadata_dict() for s in backend.skill_registry.list()]
                    self._send_json(200, {"items": items, "count": len(items)})
                    return
                if parts == ["api", "v1", "studio", "hooks"]:
                    items = [h.to_metadata_dict() for h in backend.hook_registry.list()]
                    self._send_json(200, {"items": items, "count": len(items)})
                    return
                if parts == ["api", "v1", "studio", "mcp"]:
                    self._send_json(
                        200,
                        {
                            "servers": backend.mcp_manager.list_servers(),
                            "plugins": [p.to_summary_dict() for p in backend.plugin_registry.list()],
                        },
                    )
                    return
                if parts == ["api", "v1", "workspace", "runs"]:
                    runs = [r for r in backend.workspace_runs if r["tenant_id"] == tenant]
                    self._send_json(200, {"items": runs, "count": len(runs)})
                    return
                if parts == ["api", "v1", "commerce", "overview"]:
                    with backend._db_lock:
                        rows = backend.orders.db.execute(
                            "SELECT order_id FROM commerce_orders WHERE tenant_id=?", (tenant,)
                        ).fetchall()
                        orders_list = [
                            backend.orders.get_order(r["order_id"], mask_pii=True) for r in rows
                        ]
                        prop_rows = backend.saga_store.db.execute(
                            "SELECT proposal_id FROM composite_proposals WHERE tenant_id=? ORDER BY created_at DESC",
                            (tenant,),
                        ).fetchall()
                        props = []
                        for pr in prop_rows:
                            p_obj = backend.saga_store.get_proposal(pr["proposal_id"])
                            if p_obj is not None:
                                props.append(p_obj.to_dict(mask_pii=True))
                        sagas = [s.to_dict() for s in backend.saga_store.list_sagas(tenant_id=tenant)]
                        inv_rows = [
                            dict(r)
                            for r in backend.inventory.db.execute(
                                "SELECT * FROM inventory_items WHERE tenant_id=?", (tenant,)
                            ).fetchall()
                        ]
                        refunds = backend.payment.list_refunds()
                        metrics_snap = backend.saga_coordinator.metrics.to_dict()
                    self._send_json(
                        200,
                        {
                            "orders": orders_list,
                            "proposals": props,
                            "sagas": sagas,
                            "inventory": inv_rows,
                            "refunds": refunds,
                            "metrics": metrics_snap,
                        },
                    )
                    return
                if parts == ["api", "v1", "benchmarks", "datasets"]:
                    self._send_json(200, backend._cached_dataset_integrity)
                    return
                if parts == ["api", "v1", "benchmarks", "experiments"]:
                    exps: list[dict[str, Any]] = []
                    seen_ids: set[str] = set()
                    for art_root in (
                        backend.repo_root / "bench" / "artifacts",
                        backend.data_dir / "benchmarks",
                    ):
                        if art_root.is_dir():
                            for child in sorted(art_root.iterdir()):
                                mf = child / "manifest.json"
                                if mf.is_file():
                                    data = json.loads(mf.read_text(encoding="utf8"))
                                    eid = str(data.get("experiment_id", child.name))
                                    if eid not in seen_ids:
                                        seen_ids.add(eid)
                                        exps.append(data)
                    self._send_json(200, {"items": exps, "count": len(exps)})
                    return
                if (
                    len(parts) == 5
                    and parts[:4] == ["api", "v1", "benchmarks", "experiments"]
                ):
                    target_id = parts[4]
                    for art_root in (
                        backend.repo_root / "bench" / "artifacts",
                        backend.data_dir / "benchmarks",
                    ):
                        if not art_root.is_dir():
                            continue
                        for child in sorted(art_root.iterdir()):
                            mf = child / "manifest.json"
                            if not mf.is_file():
                                continue
                            mdata = json.loads(mf.read_text(encoding="utf8"))
                            if str(mdata.get("experiment_id", child.name)) == target_id or child.name == target_id:
                                sf = child / "summary.json"
                                payload = (
                                    json.loads(sf.read_text(encoding="utf8"))
                                    if sf.is_file()
                                    else {"manifest": mdata}
                                )
                                self._send_json(200, payload)
                                return
                    self._send_json(404, {"error": f"Experiment not found: {target_id}"})
                    return
                if parts == ["api", "v1", "automations"]:
                    items = [
                        a.to_summary_dict()
                        for a in backend.automation_registry.list(tenant_id=tenant)
                    ]
                    jobs = [j.to_dict() for j in backend.automation_store.list_jobs(tenant_id=tenant)]
                    self._send_json(200, {"automations": items, "jobs": jobs})
                    return

                self._send_json(404, {"error": "NOT_FOUND"})

            def do_POST(self) -> None:
                path = urlsplit(self.path).path
                tenant, actor, role = self._auth()
                parts = [p for p in path.split("/") if p]
                if not _check_rate_limit(f"{tenant}:{actor}"):
                    self._send_json(
                        429,
                        {"error": "RATE_LIMIT_EXCEEDED"},
                        extra_headers={"Retry-After": "1"},
                    )
                    return
                try:
                    body = self._read_json()
                except _BodyTooLargeError as exc:
                    self._send_json(413, {"error": "PAYLOAD_TOO_LARGE", "detail": str(exc)})
                    return
                except json.JSONDecodeError:
                    self._send_json(400, {"error": "INVALID_JSON"})
                    return

                try:
                    if parts == ["api", "v1", "workspace", "run"]:
                        prompt = str(body.get("prompt", "")).strip()
                        if not prompt:
                            self._send_json(400, {"error": "EMPTY_PROMPT"})
                            return
                        rec = backend.run_workspace_query(
                            tenant_id=tenant, actor_id=actor, prompt=prompt
                        )
                        self._send_json(200, rec)
                        return

                    if len(parts) == 6 and parts[:4] == ["api", "v1", "commerce", "proposals"]:
                        pid, action = parts[4], parts[5]
                        prop = backend.saga_store.get_proposal(pid)
                        if prop is None or prop.tenant_id != tenant:
                            self._send_json(404, {"error": "PROPOSAL_NOT_FOUND"})
                            return
                        if action == "approve":
                            approved = backend.saga_coordinator.authorize_proposal(
                                pid, approval_reference=f"APR-{actor}-{uuid4().hex[:6]}"
                            )
                            saga = backend.saga_coordinator.create_saga(approved.proposal_id)
                            done = backend.saga_coordinator.execute_saga(
                                saga.saga_id, owner_id=f"web-{actor}"
                            )
                            self._send_json(
                                200, {"proposal": approved.to_dict(), "saga": done.to_dict()}
                            )
                            return

                    if len(parts) == 6 and parts[:4] == ["api", "v1", "commerce", "sagas"]:
                        sid, action = parts[4], parts[5]
                        saga_rec = backend.saga_store.get_saga(sid)
                        if saga_rec is None or saga_rec.tenant_id != tenant:
                            self._send_json(404, {"error": "SAGA_NOT_FOUND"})
                            return
                        if action == "reconcile":
                            done = backend.saga_coordinator.reconcile_and_resume(
                                sid, owner_id=f"web-rec-{actor}"
                            )
                            self._send_json(200, done.to_dict())
                            return

                    if len(parts) == 5 and parts[:3] == ["api", "v1", "automations"]:
                        aid, action = parts[3], parts[4]
                        defn = backend.automation_registry.get(aid)
                        if defn is None or defn.tenant_id != tenant:
                            self._send_json(404, {"error": "AUTOMATION_NOT_FOUND"})
                            return
                        if action == "enable":
                            backend.automation_registry.grant(aid, granted_by=actor)
                            updated = backend.automation_registry.enable(aid)
                            self._send_json(200, updated.to_summary_dict())
                            return
                        if action == "pause":
                            updated = backend.automation_registry.pause(aid)
                            self._send_json(200, updated.to_summary_dict())
                            return
                        if action == "run":
                            idem = str(body.get("idempotency_key", "")) or uuid4().hex
                            job = backend.automation_scheduler.trigger_manual(
                                aid, idempotency_key=idem
                            )
                            self._send_json(
                                201 if job else 200,
                                job.to_dict() if job else {"deduplicated": True},
                            )
                            return

                    if len(parts) == 6 and parts[:4] == ["api", "v1", "studio", "hooks"]:
                        if role != "developer_admin":
                            self._send_json(403, {"error": "DEVELOPER_ROLE_REQUIRED"})
                            return
                        hid, action = parts[4], parts[5]
                        if action == "disable":
                            h = backend.hook_registry.disable(hid)
                            self._send_json(200, h.to_metadata_dict())
                            return
                        if action == "enable":
                            h = backend.hook_registry.enable(hid)
                            self._send_json(200, h.to_metadata_dict())
                            return

                    self._send_json(404, {"error": "NOT_FOUND"})
                except (SagaSecurityError, AutomationSecurityError, HookSecurityError) as exc:
                    self._send_json(403, {"error": "FORBIDDEN", "message": str(exc)})
                except (SagaError, ValueError, KeyError) as exc:
                    self._send_json(400, {"error": "BAD_REQUEST", "message": str(exc)})

        self_outer = self
        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self.host = host
        self.port = int(self._httpd.server_address[1])
        self.base_url = f"http://{self.host}:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> "RunningNexusPlatformServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> "RunningNexusPlatformServer":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Start Nexus Enterprise Web Platform & BFF.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--data-dir", default=".nexus-platform-data")
    args = parser.parse_args()
    backend = NexusPlatformBackend(Path(args.data_dir))
    server = RunningNexusPlatformServer(backend, host=args.host, port=args.port).start()
    print(f"Nexus Web Platform v1.0 running at {server.base_url}", flush=True)
    try:
        server._thread.join()
    except KeyboardInterrupt:
        server.stop()
        backend.close()


if __name__ == "__main__":
    main()
