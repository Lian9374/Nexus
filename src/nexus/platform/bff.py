"""P5.3 Unified Nexus Platform BFF Server (REST API + Web Console static host).

Connects directly to real Nexus backend engines (AgentRegistry, SkillRegistry, HookRegistry,
MCPClientManager, PluginRegistry, AutomationEngine, Commerce SagaCoordinator + Independent
Inventory/Fulfillment/Payment/Order Services). No static mock dashboards.
"""

import argparse
import asyncio
import json
import mimetypes
import threading
from collections.abc import Callable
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
from nexus.core.messages import FinishReason, Message, Role, TextBlock, ToolResultBlock
from nexus.core.model import ModelRequest, ToolChoice
from nexus.core.stream import StreamEvent, TextDelta
from nexus.core.tools import EffectCertainty, EffectClass, ToolDefinition, ToolResult, ToolStatus
from nexus.core.wire import JsonValue, RunContext, TraceContext
from nexus.evaluation.datasets import NexusBenchDataset
from nexus.hooks import HookDispatcher, HookRegistry, HookSecurityError, install_builtin_hooks
from nexus.mcp import MCPClientManager
from nexus.model.config import (
    ProviderSelection,
    compose_gateway,
    detect_live_selection,
    load_provider,
    resolve_environ,
)
from nexus.model.errors import GatewayError
from nexus.model.gateway import RetryPolicy, collect_stream
from nexus.model.transport import HttpTransport, Limits
from nexus.plugins import PluginRegistry
from nexus.runtime.context import PromptCompositionSpec, PromptRegistry
from nexus.skills import SkillRegistry, split_frontmatter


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
                shipping_address_ref="上海市浦东新区世纪大道100号",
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
                shipping_address_ref="上海市浦东新区世纪大道100号",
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
                shipping_address_ref="北京市朝阳区科技园88号",
            )
            self.payment.seed_payment(order_id="ORD-2048", paid_minor=29900)
            f2 = self.fulfillment.create_fulfillment(
                tenant_id="tenant-commerce",
                order_id="ORD-2048",
                merchant_reference="orig-ful-2048",
                shipping_address_ref="北京市朝阳区科技园88号",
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

    def llm_status(self, *, environ: dict[str, str] | None = None) -> dict[str, Any]:
        """Inspect live LLM configuration (DeepSeek / Anthropic / OpenAI) from .env & environment."""
        env = resolve_environ(environ, dotenv_path=self.repo_root / ".env")
        selection = detect_live_selection(env)
        if selection is None:
            return {
                "mode": "offline",
                "provider": "offline",
                "model": "deterministic-sandbox",
                "base_url": None,
            }
        try:
            settings = load_provider(selection, environ=env)
            native_model = next(iter(settings.options.models.values()))
            return {
                "mode": "live",
                "provider": selection,
                "model": native_model,
                "base_url": settings.options.base_url,
            }
        except GatewayError:
            return {
                "mode": "offline",
                "provider": "offline",
                "model": "deterministic-sandbox",
                "base_url": None,
            }

    def readiness_matrix(self) -> list[dict[str, str]]:
        """Honest Feature Readiness Matrix distinguishing verified Nexus modules vs collaborator modules."""
        llm = self.llm_status()
        llm_note = (
            f"Live LLM active: {llm['provider']} ({llm['model']})"
            if llm["mode"] == "live"
            else "Live LLM requires external API credentials in .env (deterministic mode active offline)"
        )
        return [
            {
                "feature": "Agent Runtime & Context Compaction (P1 / P4.1)",
                "backend": "READY",
                "api": "READY",
                "frontend": "READY",
                "owner": "Nexus Core",
                "limitations": llm_note,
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

    def _workspace_tools(self) -> tuple[ToolDefinition, ...]:
        agent_ids: list[JsonValue] = [a.agent_id for a in self.agent_registry.list()]
        skill_names: list[JsonValue] = [s.name for s in self.skill_registry.list()]
        return (
            ToolDefinition(
                name="delegate_agent",
                description="Autonomously switch/delegate to the most suitable specialist agent persona during ReAct execution.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "agent_id": {
                            "type": "string",
                            "enum": agent_ids or ["commerce-supervisor"],
                            "description": "Specialist agent ID to activate",
                        },
                        "reason": {
                            "type": "string",
                            "description": "Concise reason for choosing this agent",
                        },
                    },
                    "required": ["agent_id", "reason"],
                    "additionalProperties": False,
                },
                tool_version="1",
                effect=EffectClass.READ_ONLY,
                permission_ref="studio.agents.delegate",
                timeout_seconds=10,
            ),
            ToolDefinition(
                name="activate_skill",
                description="Autonomously activate a domain skill (Level-2 Progressive Disclosure) to load its standard operating procedure.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "skill_name": {
                            "type": "string",
                            "enum": skill_names or ["product-exchange"],
                            "description": "Domain skill name to activate",
                        },
                        "reason": {
                            "type": "string",
                            "description": "Concise reason for activating this skill",
                        },
                    },
                    "required": ["skill_name", "reason"],
                    "additionalProperties": False,
                },
                tool_version="1",
                effect=EffectClass.READ_ONLY,
                permission_ref="studio.skills.activate",
                timeout_seconds=10,
            ),
            ToolDefinition(
                name="query_order",
                description="Query masked order payment status and fulfillment records by order_id (or ALL).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "order_id": {
                            "type": "string",
                            "description": "Order ID such as ORD-1024 or ORD-2048, or ALL",
                        }
                    },
                    "required": ["order_id"],
                    "additionalProperties": False,
                },
                tool_version="1",
                effect=EffectClass.READ_ONLY,
                permission_ref="commerce.orders.read",
                timeout_seconds=10,
            ),
            ToolDefinition(
                name="query_inventory",
                description="Query warehouse SKU stock availability by sku_id (e.g. SKU-HEADPHONES-WHITE, SKU-KEYBOARD, or ALL).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "sku_id": {
                            "type": "string",
                            "description": "SKU identifier or ALL",
                        }
                    },
                    "required": ["sku_id"],
                    "additionalProperties": False,
                },
                tool_version="1",
                effect=EffectClass.READ_ONLY,
                permission_ref="commerce.inventory.read",
                timeout_seconds=10,
            ),
            ToolDefinition(
                name="query_sagas",
                description="Query active/completed distributed Sagas, pending human-approval proposals, and refunds for an order_id (or ALL).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "order_id": {
                            "type": "string",
                            "description": "Order ID such as ORD-1024 or ORD-2048, or ALL",
                        }
                    },
                    "required": ["order_id"],
                    "additionalProperties": False,
                },
                tool_version="1",
                effect=EffectClass.READ_ONLY,
                permission_ref="commerce.sagas.read",
                timeout_seconds=10,
            ),
            ToolDefinition(
                name="draft_proposal",
                description="Draft a WAITING_FOR_APPROVAL composite Saga proposal for human authorization (never executes funds/stock directly).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "order_id": {"type": "string", "description": "Order ID, e.g. ORD-1024"},
                        "saga_type": {
                            "type": "string",
                            "enum": ["product-exchange", "order-cancellation"],
                        },
                        "target_sku_id": {
                            "type": "string",
                            "description": "Replacement SKU for product-exchange",
                        },
                        "refund_amount_minor": {
                            "type": "integer",
                            "description": "Estimated refund in minor units (cents/fen)",
                        },
                    },
                    "required": ["order_id", "saga_type"],
                    "additionalProperties": False,
                },
                tool_version="1",
                effect=EffectClass.WRITE,
                permission_ref="commerce.proposals.draft",
                timeout_seconds=10,
            ),
        )

    @staticmethod
    def _summarize_observation(tool_name: str, output: dict[str, Any]) -> str:
        if "error" in output:
            return f"错误：{output['error']}"
        if tool_name == "delegate_agent":
            return f"已自主委派专家智能体 {output.get('agent_id')}（{output.get('reason', '')}）"
        if tool_name == "activate_skill":
            return f"已动态加载技能 {output.get('skill_name')} Level-2 操作规程"
        if tool_name == "query_order":
            if "orders" in output:
                return f"返回 {len(output['orders'])} 笔脱敏订单记录"
            order = output.get("order")
            if not order:
                return "未查到匹配订单"
            fuls = output.get("fulfillments") or []
            f_status = fuls[0].get("fulfillment_status", "NONE") if fuls else "NONE"
            yuan = int(order.get("paid_minor") or 0) / 100
            return f"{order.get('order_id')} 状态 {order.get('status')}，实付 ¥{yuan:.2f}，履约 {f_status}"
        if tool_name == "query_inventory":
            if "inventory" in output:
                return f"返回 {len(output['inventory'])} 个 SKU 实时库存"
            stock = output.get("stock")
            if not stock:
                return "未查到该 SKU 库存"
            return f"{stock.get('sku_id')} 可用 {stock.get('available_stock')} / 总库存 {stock.get('total_stock')}"
        if tool_name == "query_sagas":
            props = output.get("proposals") or []
            sagas = output.get("sagas") or []
            return f"查到待审/历史提案 {len(props)} 份，分布式 Saga {len(sagas)} 笔"
        if tool_name == "draft_proposal":
            prop = output.get("proposal") or {}
            tag = "复用已有提案" if output.get("reused") else "新建待审批提案"
            return f"{tag} {prop.get('proposal_id')}（{prop.get('saga_type')}）"
        return "工具执行完成"

    def _execute_workspace_tool(
        self, *, tenant_id: str, tool_name: str, args: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        if tool_name == "delegate_agent":
            aid = str(args.get("agent_id", "")).strip()
            reason = str(args.get("reason", "")).strip()
            agent_def = self.agent_registry.get(aid)
            if agent_def is None:
                return {"error": f"Unknown agent: {aid}"}, f"agent_missing:{aid}"
            return {
                "agent_id": agent_def.agent_id,
                "description": agent_def.description,
                "role_prompt": agent_def.role_prompt[:600],
                "reason": reason,
            }, f"agent:{agent_def.agent_id}"

        if tool_name == "activate_skill":
            sname = str(args.get("skill_name", "")).strip()
            reason = str(args.get("reason", "")).strip()
            matched = next(
                (s for s in self.skill_registry.list() if s.name == sname or s.skill_id == sname),
                None,
            )
            if matched is None:
                return {"error": f"Unknown skill: {sname}"}, f"skill_missing:{sname}"
            body = ""
            if matched.source_path.is_file():
                _, md_body = split_frontmatter(matched.source_path.read_text(encoding="utf-8-sig"))
                body = md_body.strip()[:700]
            return {
                "skill_name": matched.name,
                "description": matched.description,
                "instructions": body,
                "reason": reason,
            }, f"skill:{matched.name}"

        with self._db_lock:
            if tool_name == "query_order":
                oid = str(args.get("order_id", "ALL")).strip()
                if oid.upper() == "ALL":
                    rows = self.orders.db.execute(
                        "SELECT order_id FROM commerce_orders WHERE tenant_id=?", (tenant_id,)
                    ).fetchall()
                    items = [self.orders.get_order(r["order_id"], mask_pii=True) for r in rows]
                    return {"orders": items}, f"orders:{len(items)}"
                order = self.orders.get_order(oid, mask_pii=True)
                ful_rows = [
                    dict(r)
                    for r in self.fulfillment.db.execute(
                        "SELECT fulfillment_id, order_id, fulfillment_status, version FROM fulfillment_orders WHERE tenant_id=? AND order_id=?",
                        (tenant_id, oid),
                    ).fetchall()
                ]
                return {"order": order, "fulfillments": ful_rows}, f"order:{oid}"

            if tool_name == "query_inventory":
                sku = str(args.get("sku_id", "ALL")).strip()
                if sku.upper() == "ALL":
                    inv_rows = [
                        dict(r)
                        for r in self.inventory.db.execute(
                            "SELECT * FROM inventory_items WHERE tenant_id=?", (tenant_id,)
                        ).fetchall()
                    ]
                    return {"inventory": inv_rows}, f"skus:{len(inv_rows)}"
                stock = self.inventory.query_stock(tenant_id=tenant_id, sku_id=sku)
                return {"stock": stock}, f"sku:{sku}"

            if tool_name == "query_sagas":
                oid = str(args.get("order_id", "ALL")).strip()
                all_sagas = [s.to_dict() for s in self.saga_store.list_sagas(tenant_id=tenant_id)]
                prop_rows = self.saga_store.db.execute(
                    "SELECT proposal_id FROM composite_proposals WHERE tenant_id=? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
                all_props = []
                for pr in prop_rows:
                    p_obj = self.saga_store.get_proposal(pr["proposal_id"])
                    if p_obj is not None:
                        all_props.append(p_obj.to_dict(mask_pii=True))
                if oid.upper() != "ALL":
                    all_sagas = [s for s in all_sagas if s["order_id"] == oid]
                    all_props = [p for p in all_props if p["order_id"] == oid]
                return {
                    "proposals": all_props,
                    "sagas": all_sagas,
                    "refunds": self.payment.list_refunds(),
                }, f"sagas:{len(all_sagas)}/props:{len(all_props)}"

            if tool_name == "draft_proposal":
                oid = str(args.get("order_id", "")).strip()
                saga_type = str(args.get("saga_type", "")).strip()
                order = self.orders.get_order(oid, mask_pii=True)
                if order is None or order.get("tenant_id") != tenant_id:
                    return {"error": f"Order {oid} not found in tenant"}, f"order_missing:{oid}"
                existing = self.saga_store.db.execute(
                    "SELECT proposal_id FROM composite_proposals WHERE tenant_id=? AND order_id=? AND saga_type=? AND status NOT IN ('APPROVED', 'REJECTED')",
                    (tenant_id, oid, saga_type),
                ).fetchone()
                if existing is not None:
                    p_obj = self.saga_store.get_proposal(existing["proposal_id"])
                    assert p_obj is not None
                    return {"proposal": p_obj.to_dict(mask_pii=True), "reused": True}, f"proposal:{p_obj.proposal_id}"
                est_refund = int(args.get("refund_amount_minor") or 0)
                if saga_type == "product-exchange":
                    target_sku = str(args.get("target_sku_id") or "SKU-HEADPHONES-WHITE")
                    payload: dict[str, Any] = {
                        "target_sku_id": target_sku,
                        "quantity": 1,
                        "exchange_id": f"EX-{uuid4().hex[:6].upper()}",
                    }
                else:
                    ful = self.fulfillment.db.execute(
                        "SELECT fulfillment_id, version FROM fulfillment_orders WHERE tenant_id=? AND order_id=? LIMIT 1",
                        (tenant_id, oid),
                    ).fetchone()
                    if est_refund <= 0:
                        est_refund = int(order.get("paid_minor") or 0)
                    payload = {
                        "fulfillment_id": ful["fulfillment_id"] if ful else "",
                        "expected_fulfillment_version": ful["version"] if ful else 1,
                        "refund_amount_minor": est_refund,
                    }
                created = self.saga_coordinator.create_proposal(
                    tenant_id=tenant_id,
                    case_id=f"CASE-{oid}",
                    saga_type=saga_type,
                    order_id=oid,
                    input_payload=payload,
                    estimated_refund_minor=est_refund,
                )
                return {"proposal": created.to_dict(mask_pii=True), "reused": False}, f"proposal:{created.proposal_id}"

        return {"error": f"Unknown tool: {tool_name}"}, "unknown_tool"

    def _build_system_prompt(self, *, tenant_id: str, agent_id: str, skills: list[str]) -> str:
        is_auto = agent_id == "auto"
        agent_def = None if is_auto else self.agent_registry.get(agent_id)
        coordinator_prompt = (
            "You are the Nexus Autonomous Orchestrator (ReAct Router). "
            "Analyze the user request first, and autonomously call `delegate_agent` to pick the best specialist persona "
            "and `activate_skill` to load the relevant Level-2 domain skill(s) before or alongside querying live data."
        )
        agent_prompt = (
            f"You are Nexus Agent '{agent_def.agent_id}' ({agent_def.description}).\n{agent_def.role_prompt}"
            if agent_def is not None
            else (None if is_auto else f"You are Nexus Enterprise Agent '{agent_id}'.")
        )

        agent_catalog = "\n".join(
            f"- {a.agent_id}: {a.description}" for a in self.agent_registry.list()
        )
        skill_set = set(skills)
        l1_skill_lines: list[str] = []
        l2_snippets: list[str] = []
        for s in self.skill_registry.list():
            mounted_mark = " [ALREADY MOUNTED]" if (s.name in skill_set or s.skill_id in skill_set) else ""
            l1_skill_lines.append(f"- {s.name}: {s.description}{mounted_mark}")
            if mounted_mark:
                body = ""
                if s.source_path.is_file():
                    _, md_body = split_frontmatter(s.source_path.read_text(encoding="utf-8-sig"))
                    body = md_body.strip()[:600]
                l2_snippets.append(f"[Skill: {s.name}] {s.description}\n{body}".strip())

        appends: list[str] = [
            f"Active Tenant: {tenant_id}. Known demo orders include ORD-1024 and ORD-2048; SKUs include SKU-HEADPHONES-WHITE and SKU-KEYBOARD.",
            f"Available Specialist Agents (call `delegate_agent` if a specialist fits better):\n{agent_catalog}",
            "Available Domain Skills — Level-1 Index (call `activate_skill` on demand for unmounted skills):\n"
            + "\n".join(l1_skill_lines),
            "Rules:\n"
            "1. Follow explicit ReAct: before invoking tools in each round, output 1 concise sentence (in the user's language) explaining your current reasoning/plan, then invoke the tools.\n"
            "2. Always inspect live database state using tools (query_order, query_inventory, query_sagas) before stating facts.\n"
            "3. Never execute external funds or stock changes directly; use draft_proposal when a proposal is needed and instruct the operator to click 批准并执行 Saga / Approve & Execute Saga.\n"
            "4. Respond clearly and concisely in Simplified Chinese by default (or English if the user writes in English). Format CNY amounts cleanly (e.g. ¥699.00 / 69,900 分) and explain statuses in plain terms.",
        ]
        if l2_snippets:
            appends.append("Pre-Mounted Domain Skills (Level-2):\n" + "\n\n".join(l2_snippets))

        resolution = PromptRegistry().compose(
            PromptCompositionSpec(
                coordinator_mode=is_auto,
                coordinator_prompt=coordinator_prompt,
                agent_prompt=agent_prompt,
                append_prompts=tuple(appends),
            )
        )
        return resolution.effective_prompt

    async def _run_live_llm(
        self,
        *,
        selection: ProviderSelection,
        env: dict[str, str],
        run_id: str,
        tenant_id: str,
        prompt: str,
        agent_id: str,
        skills: list[str],
        transport: HttpTransport | None = None,
        on_stream_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> tuple[
        str,
        list[dict[str, str]],
        dict[str, Any],
        list[dict[str, Any]],
        str,
        list[str],
        list[dict[str, str]],
    ]:
        settings = load_provider(selection, environ=env)
        native_model = next(iter(settings.options.models.values()))
        ctx = RunContext(
            session_id=f"session-{run_id}",
            run_id=run_id,
            trace=TraceContext(trace_id=uuid4().hex, span_id=uuid4().hex[:16]),
        )
        tools = self._workspace_tools()
        sys_text = self._build_system_prompt(tenant_id=tenant_id, agent_id=agent_id, skills=skills)
        messages: list[Message] = [
            Message(
                message_id=f"sys-{uuid4().hex[:8]}",
                role=Role.SYSTEM,
                sequence=0,
                session_id=ctx.session_id,
                run_id=run_id,
                source="studio",
                created_at=datetime.now(UTC),
                blocks=(TextBlock(text=sys_text),),
            ),
            Message(
                message_id=f"usr-{uuid4().hex[:8]}",
                role=Role.USER,
                sequence=1,
                session_id=ctx.session_id,
                run_id=run_id,
                source="studio",
                created_at=datetime.now(UTC),
                blocks=(TextBlock(text=prompt),),
            ),
        ]
        tool_trace: list[dict[str, str]] = []
        react_steps: list[dict[str, Any]] = []
        effective_agent = "commerce-supervisor" if agent_id == "auto" else agent_id
        activated_skills: list[str] = list(skills)
        delegations: list[dict[str, str]] = []
        total_in = 0
        total_out = 0
        total_cached = 0
        seq = 2

        owns_transport = transport is None
        active_transport = transport or HttpTransport(
            Limits(connect=10, read=45, first_content=35, content_idle=35)
        )
        try:
            gateway = compose_gateway(
                settings, active_transport, retry=RetryPolicy(attempts=2)
            )
            if on_stream_event is not None:
                on_stream_event(
                    "meta",
                    {
                        "run_id": run_id,
                        "mode": "live",
                        "provider": selection,
                        "model": native_model,
                        "agent_id": effective_agent,
                    },
                )
            final_text = ""
            for round_idx in range(6):
                req = ModelRequest(
                    model_id=settings.alias,
                    messages=tuple(messages),
                    context=ctx,
                    tools=tools,
                    tool_choice=ToolChoice.AUTO,
                    max_output_tokens=min(settings.capabilities.max_output_tokens or 1024, 1024),
                    timeout_seconds=45,
                    request_id=f"req-{run_id}-{round_idx}",
                )

                def _forward_delta(
                    ev: StreamEvent, *, _round: int = round_idx + 1
                ) -> None:
                    if (
                        on_stream_event is not None
                        and isinstance(ev.payload, TextDelta)
                        and ev.payload.text
                    ):
                        on_stream_event(
                            "delta",
                            {"round": _round, "text": ev.payload.text},
                        )

                resp = await collect_stream(
                    gateway,
                    req,
                    on_event=_forward_delta if on_stream_event is not None else None,
                )
                total_in += resp.usage.input_tokens or 0
                total_out += resp.usage.output_tokens or 0
                total_cached += resp.usage.cached_input_tokens or 0

                assistant_msg = resp.message.evolve(sequence=seq)
                seq += 1
                messages.append(assistant_msg)

                thought_text = "".join(
                    b.text for b in assistant_msg.blocks if isinstance(b, TextBlock)
                ).strip()

                if resp.finish_reason is FinishReason.TOOL_CALLS and assistant_msg.tool_calls:
                    result_blocks: list[ToolResultBlock] = []
                    round_actions: list[dict[str, Any]] = []
                    reasons: list[str] = []
                    for call in assistant_msg.tool_calls:
                        raw_args = dict(call.arguments or {})
                        output, evidence_ref = self._execute_workspace_tool(
                            tenant_id=tenant_id, tool_name=call.name, args=raw_args
                        )
                        obs_summary = self._summarize_observation(call.name, output)
                        if call.name == "delegate_agent" and "agent_id" in output:
                            effective_agent = str(output["agent_id"])
                            delegations.append(
                                {
                                    "agent_id": effective_agent,
                                    "reason": str(output.get("reason", "")),
                                }
                            )
                            if output.get("reason"):
                                reasons.append(str(output["reason"]))
                        elif call.name == "activate_skill" and "skill_name" in output:
                            sname = str(output["skill_name"])
                            if sname not in activated_skills:
                                activated_skills.append(sname)
                            if output.get("reason"):
                                reasons.append(str(output["reason"]))

                        tool_trace.append(
                            {
                                "tool": call.name,
                                "status": "SUCCESS",
                                "evidence_ref": evidence_ref,
                            }
                        )
                        round_actions.append(
                            {
                                "tool": call.name,
                                "arguments": raw_args,
                                "status": "SUCCESS",
                                "evidence_ref": evidence_ref,
                                "observation": obs_summary,
                            }
                        )
                        result_blocks.append(
                            ToolResultBlock(
                                result=ToolResult(
                                    call_id=call.call_id,
                                    execution_id=f"exec-{uuid4().hex[:10]}",
                                    run_id=run_id,
                                    status=ToolStatus.SUCCESS,
                                    certainty=EffectCertainty.NONE,
                                    duration_seconds=0.0,
                                    content=output,
                                )
                            )
                        )
                    fallback_thought = (
                        "；".join(reasons)
                        if reasons
                        else f"调用 {', '.join(a['tool'] for a in round_actions)} 获取实时状态与能力上下文。"
                    )
                    step_record = {
                        "round": round_idx + 1,
                        "phase": "react_step",
                        "thought": thought_text or fallback_thought,
                        "actions": round_actions,
                    }
                    react_steps.append(step_record)
                    if on_stream_event is not None:
                        on_stream_event(
                            "react_step",
                            {
                                "step": step_record,
                                "agent_id": effective_agent,
                                "skills": list(activated_skills),
                            },
                        )
                    messages.append(
                        Message(
                            message_id=f"tool-{uuid4().hex[:8]}",
                            role=Role.TOOL,
                            sequence=seq,
                            session_id=ctx.session_id,
                            run_id=run_id,
                            source="dispatcher",
                            created_at=datetime.now(UTC),
                            blocks=tuple(result_blocks),
                        )
                    )
                    seq += 1
                    continue

                final_text = thought_text
                final_step = {
                    "round": round_idx + 1,
                    "phase": "final",
                    "thought": "已完成全部工具核查与综合推理，输出最终结论。",
                    "actions": [],
                }
                react_steps.append(final_step)
                if on_stream_event is not None:
                    on_stream_event(
                        "react_step",
                        {
                            "step": final_step,
                            "agent_id": effective_agent,
                            "skills": list(activated_skills),
                        },
                    )
                break

            cache_ratio = round(total_cached / total_in, 4) if total_in > 0 else 0.0
            meta = {
                "mode": "live",
                "provider": selection,
                "model": native_model,
                "input_tokens": total_in,
                "output_tokens": total_out,
                "cached_input_tokens": total_cached,
                "cache_read_ratio": cache_ratio,
                "rounds": len(react_steps),
            }
            return (
                final_text or "Completed live tool investigation.",
                tool_trace,
                meta,
                react_steps,
                effective_agent,
                activated_skills,
                delegations,
            )
        finally:
            if owns_transport:
                await active_transport.aclose()

    def run_workspace_query(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        prompt: str,
        agent_id: str = "commerce-supervisor",
        skills: list[str] | None = None,
        environ: dict[str, str] | None = None,
        transport: HttpTransport | None = None,
        on_stream_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Execute workspace investigation via Live LLM (DeepSeek/Anthropic/OpenAI) when configured, else deterministic sandbox."""
        run_id = "run-" + uuid4().hex[:10]
        now = datetime.now(UTC).isoformat()
        order_id = "ORD-2048" if "2048" in prompt else "ORD-1024"
        mounted_skills = list(skills or [])

        env = resolve_environ(environ, dotenv_path=self.repo_root / ".env")
        selection = detect_live_selection(env)

        if selection is not None:
            try:
                (
                    summary,
                    tool_trace,
                    llm_meta,
                    react_steps,
                    effective_agent,
                    activated_skills,
                    delegations,
                ) = asyncio.run(
                    self._run_live_llm(
                        selection=selection,
                        env=env,
                        run_id=run_id,
                        tenant_id=tenant_id,
                        prompt=prompt,
                        agent_id=agent_id,
                        skills=mounted_skills,
                        transport=transport,
                        on_stream_event=on_stream_event,
                    )
                )
            except GatewayError as exc:
                raise ValueError(
                    f"{selection} API error ({exc.info.code}, HTTP {exc.status or 'n/a'})"
                ) from None
            with self._db_lock:
                order = self.orders.get_order(order_id, mask_pii=True)
                stock = self.inventory.query_stock(
                    tenant_id=tenant_id, sku_id="SKU-HEADPHONES-WHITE"
                )
            record = {
                "run_id": run_id,
                "tenant_id": tenant_id,
                "actor_id": actor_id,
                "agent_id": effective_agent,
                "requested_agent_id": agent_id,
                "skills": activated_skills,
                "delegations": delegations,
                "prompt": prompt,
                "summary": summary,
                "order": order,
                "inventory": stock,
                "tool_trace": tool_trace,
                "react_steps": react_steps,
                "llm": llm_meta,
                "created_at": now,
            }
            self.workspace_runs.insert(0, record)
            return record

        with self._db_lock:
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
        effective_offline_agent = "commerce-supervisor" if agent_id == "auto" else agent_id
        offline_steps = [
            {
                "round": 1,
                "phase": "react_step",
                "thought": f"离线确定性模式：依次查询订单 {order_id}、库存与关联 Saga 状态。",
                "actions": [
                    {
                        "tool": "query_order",
                        "arguments": {"order_id": order_id},
                        "status": "SUCCESS",
                        "evidence_ref": f"order:{order_id}",
                        "observation": self._summarize_observation("query_order", {"order": order}),
                    },
                    {
                        "tool": "query_inventory",
                        "arguments": {"sku_id": "SKU-HEADPHONES-WHITE"},
                        "status": "SUCCESS",
                        "evidence_ref": "sku:SKU-HEADPHONES-WHITE",
                        "observation": self._summarize_observation(
                            "query_inventory", {"stock": stock}
                        ),
                    },
                ],
            },
            {
                "round": 2,
                "phase": "final",
                "thought": "已完成离线核查并生成汇总结论。",
                "actions": [],
            },
        ]
        summary = (
            f"Investigated {order_id} (status={order['status'] if order else 'UNKNOWN'}, "
            f"paid={order['paid_minor'] if order else 0} CNY minor). "
            f"Replacement stock SKU-HEADPHONES-WHITE available={stock['available_stock'] if stock else 0}. "
            f"Active/historical Sagas: {len(sagas)}. "
            "No unauthorized write executed — use the Approval Center to authorize proposals."
        )
        if on_stream_event is not None:
            on_stream_event(
                "meta",
                {
                    "run_id": run_id,
                    "mode": "offline",
                    "provider": "offline",
                    "model": "deterministic-sandbox",
                    "agent_id": effective_offline_agent,
                },
            )
            for st in offline_steps:
                on_stream_event(
                    "react_step",
                    {"step": st, "agent_id": effective_offline_agent, "skills": mounted_skills},
                )
            on_stream_event("delta", {"round": len(offline_steps), "text": summary})

        record = {
            "run_id": run_id,
            "tenant_id": tenant_id,
            "actor_id": actor_id,
            "agent_id": effective_offline_agent,
            "requested_agent_id": agent_id,
            "skills": mounted_skills,
            "delegations": [],
            "prompt": prompt,
            "summary": summary,
            "order": order,
            "inventory": stock,
            "tool_trace": tool_trace,
            "react_steps": offline_steps,
            "llm": {
                "mode": "offline",
                "provider": "offline",
                "model": "deterministic-sandbox",
                "rounds": len(offline_steps),
            },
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
                if parts == ["api", "v1", "studio", "llm"]:
                    self._send_json(200, backend.llm_status())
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
                    if parts == ["api", "v1", "workspace", "stream"]:
                        prompt = str(body.get("prompt", "")).strip()
                        if not prompt:
                            self._send_json(400, {"error": "EMPTY_PROMPT"})
                            return
                        agent_id = (
                            str(body.get("agent_id", "commerce-supervisor")).strip()
                            or "commerce-supervisor"
                        )
                        raw_skills = body.get("skills")
                        skills = (
                            [str(s) for s in raw_skills if isinstance(s, str)]
                            if isinstance(raw_skills, list)
                            else []
                        )
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("X-Accel-Buffering", "no")
                        self._send_security_headers()
                        self.end_headers()

                        def _emit_sse(event_name: str, payload: dict[str, Any]) -> None:
                            frame = (
                                f"event: {event_name}\n"
                                f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                            ).encode("utf8")
                            self.wfile.write(frame)
                            self.wfile.flush()

                        try:
                            rec = backend.run_workspace_query(
                                tenant_id=tenant,
                                actor_id=actor,
                                prompt=prompt,
                                agent_id=agent_id,
                                skills=skills,
                                on_stream_event=_emit_sse,
                            )
                            _emit_sse("done", rec)
                        except Exception as exc:
                            _emit_sse("error", {"message": str(exc)})
                        return

                    if parts == ["api", "v1", "workspace", "run"]:
                        prompt = str(body.get("prompt", "")).strip()
                        if not prompt:
                            self._send_json(400, {"error": "EMPTY_PROMPT"})
                            return
                        agent_id = str(body.get("agent_id", "commerce-supervisor")).strip() or "commerce-supervisor"
                        raw_skills = body.get("skills")
                        skills = (
                            [str(s) for s in raw_skills if isinstance(s, str)]
                            if isinstance(raw_skills, list)
                            else []
                        )
                        rec = backend.run_workspace_query(
                            tenant_id=tenant,
                            actor_id=actor,
                            prompt=prompt,
                            agent_id=agent_id,
                            skills=skills,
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
