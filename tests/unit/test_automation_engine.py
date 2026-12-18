"""P5.1 tests: Schedules, Events, Approval Continuation, Crash/Fencing, Auth/Stop, Overlap, REST API."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from nexus.agents import AgentRegistry
from nexus.automation import (
    AutomationAuthMode,
    AutomationBudgetPolicy,
    AutomationDefinition,
    AutomationJobStatus,
    AutomationRegistry,
    AutomationScheduler,
    AutomationSecurityError,
    AutomationStatus,
    AutomationStore,
    AutomationWorker,
    MisfirePolicy,
    OverlapPolicy,
    RunningAutomationAPI,
    TriggerConfig,
    TriggerType,
)
from nexus.core.messages import Role, TextBlock
from nexus.core.model import ModelRequest
from nexus.core.tools import EffectCertainty, EffectClass, ToolDefinition, ToolExecutionContext
from nexus.core.wire import JsonValue
from nexus.mcp import TransactionAwareMCPBridge
from nexus.runtime.demo import FixtureModel, Script, calls_reply, feedback, gateway_for, text_reply
from nexus.tools.registry import ToolRegistry
from nexus.tools.types import ExecutionPolicy, ToolOutcome

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILTIN_AGENTS_DIR = REPO_ROOT / "agents"
BUILTIN_AUTOMATIONS_DIR = REPO_ROOT / "automations"


def _make_tools(bridge: TransactionAwareMCPBridge) -> ToolRegistry:
    reg = ToolRegistry()

    class _QueryOrder:
        declared_effect = EffectClass.READ_ONLY

        async def execute(self, args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
            return ToolOutcome(
                content={"order_id": "ORD-1024", "total_minor": 69900, "headphones_minor": 29900},
                certainty=EffectCertainty.NONE,
                evidence_ref="ev-ord-1024",
            )

    class _ExecRefund:
        declared_effect = EffectClass.WRITE

        async def execute(self, args: dict[str, JsonValue], ctx: ToolExecutionContext) -> ToolOutcome:
            rec = bridge.record_native_refund_attempt(
                tenant_id=ctx.tenant_ref,
                order_id="ORD-1024",
                return_line_id="RL-1024-1",
                amount_minor=29900,
                response_lost=False,
            )
            return ToolOutcome(
                content={
                    "intent_id": rec.intent_id,
                    "effect_id": rec.effect_id,
                    "status": rec.state,
                    "amount_minor": rec.amount_minor,
                },
                certainty=EffectCertainty.CONFIRMED,
                evidence_ref=rec.effect_id,
            )

    reg.register(
        ToolDefinition(
            name="query_order",
            tool_version="1.0",
            description="Query order",
            effect=EffectClass.READ_ONLY,
            permission_ref="commerce.order.read",
            timeout_seconds=10.0,
            input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}},
        ),
        _QueryOrder(),
        policy=ExecutionPolicy(domain="commerce"),
    )
    reg.register(
        ToolDefinition(
            name="execute_refund",
            tool_version="1.0",
            description="Execute authorized refund",
            effect=EffectClass.WRITE,
            permission_ref="transaction.refund.execute",
            timeout_seconds=10.0,
            input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}},
        ),
        _ExecRefund(),
        policy=ExecutionPolicy(domain="commerce"),
    )
    return reg


def _automation_model_plan(request: ModelRequest) -> Script:
    prior = feedback(request)
    user_txt = " ".join(
        b.text for m in request.messages if m.role is Role.USER for b in m.blocks if isinstance(b, TextBlock)
    )
    if not prior:
        if "Mode=AUTHORIZED_EXECUTION" in user_txt:
            return calls_reply(("c-ref", "execute_refund", {"order_id": "ORD-1024"}))
        return calls_reply(("c-ord", "query_order", {"order_id": "ORD-1024"}))
    return text_reply(f"Automation completed step with evidence: {prior[-1].content}")


# ---------------------------------------------------------------------------
# Scenario 1: Scheduled Agent Auto-Execution + REST API (/v1/automations)
# ---------------------------------------------------------------------------


def test_scenario1_scheduled_automation_and_rest_api(tmp_path: Path) -> None:
    async def _run() -> None:
        store = AutomationStore(tmp_path / "auto1.sqlite3")
        registry = AutomationRegistry(store)
        loaded = registry.load_directory(BUILTIN_AUTOMATIONS_DIR)
        assert len(loaded) == 5
        assert all(a.status is AutomationStatus.DISABLED for a in loaded)

        # Grant & enable daily-after-sales-review (cron "0 9 * * *" Asia/Shanghai = 01:00 UTC)
        registry.grant("daily-after-sales-review", granted_by="admin-1")
        registry.enable("daily-after-sales-review")

        scheduler = AutomationScheduler(store, registry)
        scheduled_utc = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)
        jobs = scheduler.poll_schedules(now_utc=scheduled_utc)
        assert len(jobs) == 1
        job = jobs[0]
        assert job.automation_id == "daily-after-sales-review"

        agent_reg = AgentRegistry(builtin_dir=BUILTIN_AGENTS_DIR)
        agent_reg.discover()
        bridge = TransactionAwareMCPBridge()
        worker = AutomationWorker(
            worker_id="worker-1",
            store=store,
            registry=registry,
            agent_registry=agent_reg,
            gateway=gateway_for(FixtureModel(_automation_model_plan)),
            tool_registry=_make_tools(bridge),
            transaction_bridge=bridge,
        )
        done = await worker.process_one()
        assert done is not None
        assert done.status is AutomationJobStatus.WAITING_FOR_APPROVAL
        assert len(bridge.sandbox_refunds) == 0  # PROPOSAL_ONLY never pays!

        # Verify real HTTP REST API (/v1/automations & /v1/automation-jobs)
        with RunningAutomationAPI(store, registry, scheduler) as api:
            headers = {"X-Nexus-Tenant": "tenant-commerce", "X-Nexus-Actor": "system-operator"}
            async with httpx.AsyncClient() as client:
                r_list = await client.get(f"{api.base_url}/v1/automations", headers=headers)
                assert r_list.status_code == 200
                assert r_list.json()["count"] == 5

                r_rep = await client.get(
                    f"{api.base_url}/v1/automation-jobs/{job.job_id}/report", headers=headers
                )
                assert r_rep.status_code == 200
                assert r_rep.json()["awaiting_approval_cases"] == 1

                r_ev = await client.get(
                    f"{api.base_url}/v1/automation-jobs/{job.job_id}/events", headers=headers
                )
                assert r_ev.status_code == 200
                assert len(r_ev.json()["items"]) >= 3

                # Cross-tenant access blocked (404)
                r_x = await client.get(
                    f"{api.base_url}/v1/automation-jobs/{job.job_id}",
                    headers={"X-Nexus-Tenant": "other-tenant", "X-Nexus-Actor": "attacker"},
                )
                assert r_x.status_code == 404

                # Request-level idempotency on manual /run
                registry.grant("daily-operations-report", granted_by="admin-1")
                registry.enable("daily-operations-report")
                r_m1 = await client.post(
                    f"{api.base_url}/v1/automations/daily-operations-report/run",
                    headers={**headers, "Idempotency-Key": "idem-manual-1"},
                )
                assert r_m1.status_code == 201
                r_m2 = await client.post(
                    f"{api.base_url}/v1/automations/daily-operations-report/run",
                    headers={**headers, "Idempotency-Key": "idem-manual-1"},
                )
                assert r_m2.status_code == 200
                assert r_m2.json()["deduplicated"] is True
        store.close()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 2 & 3: Event-driven Proposal + Approval Continuation Refund (ORD-1024)
# ---------------------------------------------------------------------------


def test_scenario2_and_3_event_driven_and_approval_continuation(tmp_path: Path) -> None:
    async def _run() -> None:
        store = AutomationStore(tmp_path / "auto23.sqlite3")
        registry = AutomationRegistry(store)
        registry.load_directory(BUILTIN_AUTOMATIONS_DIR)
        registry.grant("warehouse-inspection-followup", granted_by="admin-1")
        registry.enable("warehouse-inspection-followup")
        registry.grant(
            "approved-refund-executor",
            granted_by="admin-1",
            auth_mode=AutomationAuthMode.AUTHORIZED_EXECUTION,
            amount_limit_minor=50000,
        )
        registry.enable("approved-refund-executor")

        scheduler = AutomationScheduler(store, registry)

        # Untrusted/forged event source MUST be rejected
        with pytest.raises(PermissionError, match="Untrusted event source"):
            scheduler.handle_business_event(
                event_id="evt-forged",
                event_type="REFUND_PROPOSAL_APPROVED",
                event_source="untrusted-webhook",
                tenant_id="tenant-commerce",
                payload={"order_id": "ORD-1024"},
            )

        # Scenario 2: Warehouse accepted event -> deduplicated on replay
        j1 = scheduler.handle_business_event(
            event_id="evt-wh-1024",
            event_type="WAREHOUSE_INSPECTION_COMPLETED",
            event_source="commerce-outbox",
            tenant_id="tenant-commerce",
            payload={"order_id": "ORD-1024", "case_id": "CASE-1024"},
        )
        assert len(j1) == 1
        j1_dup = scheduler.handle_business_event(
            event_id="evt-wh-1024",
            event_type="WAREHOUSE_INSPECTION_COMPLETED",
            event_source="commerce-outbox",
            tenant_id="tenant-commerce",
            payload={"order_id": "ORD-1024", "case_id": "CASE-1024"},
        )
        assert j1_dup == []

        agent_reg = AgentRegistry(builtin_dir=BUILTIN_AGENTS_DIR)
        agent_reg.discover()
        bridge = TransactionAwareMCPBridge()
        worker = AutomationWorker(
            worker_id="worker-evt",
            store=store,
            registry=registry,
            agent_registry=agent_reg,
            gateway=gateway_for(FixtureModel(_automation_model_plan)),
            tool_registry=_make_tools(bridge),
            transaction_bridge=bridge,
        )
        res_prop = await worker.process_one()
        assert res_prop is not None and res_prop.status is AutomationJobStatus.WAITING_FOR_APPROVAL
        assert len(bridge.sandbox_refunds) == 0

        # Scenario 3: Trusted approval event -> executes exactly 1 refund of 29900!
        j_app = scheduler.handle_business_event(
            event_id="evt-approve-1024",
            event_type="REFUND_PROPOSAL_APPROVED",
            event_source="approval-service",
            tenant_id="tenant-commerce",
            payload={"order_id": "ORD-1024", "intent_id": "intent-1024", "amount_minor": 29900},
        )
        assert len(j_app) == 1
        res_exec = await worker.process_one()
        assert res_exec is not None and res_exec.status is AutomationJobStatus.COMPLETED
        assert len(bridge.sandbox_refunds) == 1
        assert bridge.sandbox_refunds[0]["amount_minor"] == 29900

        # Duplicate approval event creates NO second job and NO second refund
        assert (
            scheduler.handle_business_event(
                event_id="evt-approve-1024",
                event_type="REFUND_PROPOSAL_APPROVED",
                event_source="approval-service",
                tenant_id="tenant-commerce",
                payload={"order_id": "ORD-1024"},
            )
            == []
        )
        assert len(bridge.sandbox_refunds) == 1
        store.close()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 4: Worker Crash Recovery (Expired Lease) + Fencing Token
# ---------------------------------------------------------------------------


def test_scenario4_worker_crash_recovery_preserves_unknown_and_fencing(tmp_path: Path) -> None:
    async def _run() -> None:
        db_path = tmp_path / "crash.sqlite3"
        store = AutomationStore(db_path)
        registry = AutomationRegistry(store)
        registry.load_directory(BUILTIN_AUTOMATIONS_DIR)
        registry.grant(
            "approved-refund-executor",
            granted_by="admin-1",
            auth_mode=AutomationAuthMode.AUTHORIZED_EXECUTION,
        )
        registry.enable("approved-refund-executor")
        scheduler = AutomationScheduler(store, registry)
        jobs = scheduler.handle_business_event(
            event_id="evt-crash-1024",
            event_type="REFUND_PROPOSAL_APPROVED",
            event_source="approval-service",
            tenant_id="tenant-commerce",
            payload={"order_id": "ORD-1024"},
        )
        assert len(jobs) == 1

        # Worker 1 claims job (epoch=1), payment hits sandbox with lost response -> UNKNOWN, then crashes!
        claimed_w1 = store.claim_next_job("worker-crashed", lease_seconds=60.0)
        assert claimed_w1 is not None and claimed_w1.ownership_epoch == 1
        bridge = TransactionAwareMCPBridge()
        bridge.record_native_refund_attempt(
            tenant_id="tenant-commerce",
            order_id="ORD-1024",
            return_line_id="RL-1024-1",
            amount_minor=29900,
            response_lost=True,
        )
        assert len(bridge.sandbox_refunds) == 1
        store.expire_lease_for_test(claimed_w1.job_id)

        # Worker 2 restarts and recovers expired lease (epoch=2) -> sees UNKNOWN effect -> MANUAL_REVIEW_REQUIRED
        agent_reg = AgentRegistry(builtin_dir=BUILTIN_AGENTS_DIR)
        agent_reg.discover()
        worker2 = AutomationWorker(
            worker_id="worker-restarted",
            store=store,
            registry=registry,
            agent_registry=agent_reg,
            gateway=gateway_for(FixtureModel(_automation_model_plan)),
            tool_registry=_make_tools(bridge),
            transaction_bridge=bridge,
        )
        recovered = await worker2.process_one()
        assert recovered is not None
        assert recovered.ownership_epoch == 2
        assert recovered.status is AutomationJobStatus.MANUAL_REVIEW_REQUIRED
        assert len(bridge.sandbox_refunds) == 1  # NO duplicate refund!

        # Stale Worker 1 trying to write with old epoch=1 is rejected by Fencing Token!
        stale_ok = store.fenced_update_job(
            claimed_w1.job_id,
            owner_id="worker-crashed",
            expected_epoch=1,
            new_status=AutomationJobStatus.COMPLETED,
        )
        assert stale_ok is False
        assert store.get_job(claimed_w1.job_id).status is AutomationJobStatus.MANUAL_REVIEW_REQUIRED  # type: ignore[union-attr]
        store.close()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 5: Grant Revocation/Expiry, Stop Switch, Daily Budget & Digest Guard
# ---------------------------------------------------------------------------


def test_scenario5_auth_revocation_stop_switch_and_daily_budget(tmp_path: Path) -> None:
    async def _run() -> None:
        store = AutomationStore(tmp_path / "sec.sqlite3")
        registry = AutomationRegistry(store)
        registry.load_directory(BUILTIN_AUTOMATIONS_DIR)

        # Expired grant blocks enable
        registry.grant(
            "daily-operations-report",
            granted_by="admin-1",
            expires_at=datetime.now(UTC) - timedelta(minutes=5),
        )
        with pytest.raises(AutomationSecurityError, match="expired"):
            registry.enable("daily-operations-report")

        # Valid grant -> enable -> revoke -> worker refuses execution
        g = registry.grant("daily-operations-report", granted_by="admin-1")
        registry.enable("daily-operations-report")
        scheduler = AutomationScheduler(store, registry)
        job = scheduler.trigger_manual("daily-operations-report", idempotency_key="k-rev")
        assert job is not None
        store.revoke_grant(g.grant_id)

        agent_reg = AgentRegistry(builtin_dir=BUILTIN_AGENTS_DIR)
        agent_reg.discover()
        bridge = TransactionAwareMCPBridge()
        worker = AutomationWorker(
            worker_id="w-sec",
            store=store,
            registry=registry,
            agent_registry=agent_reg,
            gateway=gateway_for(FixtureModel(_automation_model_plan)),
            tool_registry=_make_tools(bridge),
        )
        failed = await worker.process_one()
        assert failed is not None and failed.status is AutomationJobStatus.FAILED
        assert worker.metrics.auth_rejections == 1

        # Global Stop Switch blocks manual & scheduled triggers
        registry.grant("daily-operations-report", granted_by="admin-1")
        registry.enable("daily-operations-report")
        store.set_stop_switch("global", stopped=True, reason="emergency", updated_by="admin-1")
        with pytest.raises(AutomationSecurityError, match="Stop Switch"):
            scheduler.trigger_manual("daily-operations-report", idempotency_key="k-stop")
        store.set_stop_switch("global", stopped=False, reason="resumed", updated_by="admin-1")

        # Definition update invalidates old grant digest
        defn = registry.get("daily-operations-report")
        assert defn is not None
        registry.update(replace(defn, auth_mode=AutomationAuthMode.AUTHORIZED_EXECUTION))
        with pytest.raises(AutomationSecurityError, match="re-approval required"):
            registry.enable("daily-operations-report")

        # Daily budget cap blocks excess jobs
        tight = AutomationDefinition(
            automation_id="tight-auto",
            name="Tight",
            version="1.0.0",
            description="Daily cap 1",
            owner="op",
            tenant_id="tenant-commerce",
            agent_reference="result-reviewer",
            trigger=TriggerConfig(trigger_type=TriggerType.MANUAL),
            objective="Quick report",
            overlap_policy=OverlapPolicy.ALLOW_CONCURRENT,
            budget=AutomationBudgetPolicy(daily_max_jobs=1),
        )
        registry.create(tight)
        registry.grant("tight-auto", granted_by="admin-1")
        registry.enable("tight-auto")
        scheduler.trigger_manual("tight-auto", idempotency_key="b1")
        scheduler.trigger_manual("tight-auto", idempotency_key="b2")
        j_ok = await worker.process_one()
        j_cap = await worker.process_one()
        assert j_ok is not None and j_ok.status is AutomationJobStatus.COMPLETED
        assert j_cap is not None and j_cap.status is AutomationJobStatus.FAILED
        assert worker.metrics.budget_rejections == 1
        store.close()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 6: Dual-Scheduler Race, OverlapPolicy.SKIP, Misfire & Condition Cooldown
# ---------------------------------------------------------------------------


def test_scenario6_scheduling_conflicts_overlap_misfire_and_condition(tmp_path: Path) -> None:
    db_path = tmp_path / "sched.sqlite3"
    store1 = AutomationStore(db_path)
    store2 = AutomationStore(db_path)
    reg1 = AutomationRegistry(store1)
    reg2 = AutomationRegistry(store2)
    reg1.load_directory(BUILTIN_AUTOMATIONS_DIR)
    reg1.grant("daily-after-sales-review", granted_by="admin-1")
    reg1.enable("daily-after-sales-review")

    sched1 = AutomationScheduler(store1, reg1)
    sched2 = AutomationScheduler(store2, reg2)
    slot = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)

    # Two independent schedulers poll the exact same cron slot -> ONLY 1 job created!
    c1 = sched1.poll_schedules(now_utc=slot)
    c2 = sched2.poll_schedules(now_utc=slot)
    assert len(c1) == 1
    assert len(c2) == 0

    # OverlapPolicy.SKIP: while previous job is still PENDING, next slot is skipped!
    next_day = datetime(2026, 12, 19, 1, 0, tzinfo=UTC)
    c3 = sched1.poll_schedules(now_utc=next_day)
    assert c3 == []

    # Condition trigger fires once, then cooldown blocks immediate duplicate trigger
    reg1.grant("refund-reconciliation-monitor", granted_by="admin-1")
    reg1.enable("refund-reconciliation-monitor")
    sched1.condition_eval.register_condition(
        "pending_case_age",
        lambda tenant, threshold: {"stale_cases": ["CASE-99"], "threshold": threshold},
    )
    t0 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    cond1 = sched1.poll_conditions(now_utc=t0)
    cond2 = sched1.poll_conditions(now_utc=t0 + timedelta(seconds=30))
    assert len(cond1) == 1
    assert len(cond2) == 0

    # MisfirePolicy.BOUNDED_CATCH_UP bounds missed interval slots
    catchup = AutomationDefinition(
        automation_id="interval-catchup",
        name="Catchup",
        version="1.0.0",
        description="Bounded catchup",
        owner="op",
        tenant_id="tenant-commerce",
        agent_reference="result-reviewer",
        trigger=TriggerConfig(trigger_type=TriggerType.SCHEDULE, interval_seconds=60),
        objective="Check",
        overlap_policy=OverlapPolicy.ALLOW_CONCURRENT,
        misfire_policy=MisfirePolicy.BOUNDED_CATCH_UP,
    )
    reg1.create(catchup)
    reg1.grant("interval-catchup", granted_by="admin-1")
    reg1.enable("interval-catchup")
    missed = sched1.poll_schedules(
        now_utc=t0 + timedelta(minutes=10), last_checked_utc=t0
    )
    assert len(missed) == 3  # Bounded by max_catch_up=3!
    store1.close()
    store2.close()
