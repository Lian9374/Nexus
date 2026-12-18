import asyncio

import pytest

from nexus.core.tools import (
    CancellationContext,
    EffectCertainty,
    EffectClass,
    ToolCall,
    ToolExecutionContext,
    ToolStatus,
)
from nexus.core.wire import RunContext
from nexus.integrations.transactions import (
    TransactionMiddleware,
    verify_cross_tool_refund,
    verify_reconciliation,
    verify_transaction,
)
from nexus.runtime.policy import AgentConfig, TrustedActor
from nexus.tools.builtins import definition
from nexus.tools.dispatcher import RunBinding, RunWriteFence, ToolBudget, ToolDispatcher
from nexus.tools.fixtures import FakeTool
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler
from nexus.tools.types import ExecutionPolicy, ToolFault


def test_unbound_execution_context_cannot_supply_own_intent():
    async def run():
        context = RunContext(session_id="session", run_id="run")
        names = frozenset({"execute_refund"})
        config = AgentConfig("agent", "fixture", names)
        actor = TrustedActor("alice", "demo", names, effects=frozenset({EffectClass.WRITE}))
        grant = actor.grant(context, config)
        tools = ToolRegistry()
        tool = FakeTool()
        spec = definition(
            "execute_refund", "Fixture", {"intent_id": {"type": "string"}}, effect=EffectClass.WRITE
        )
        tools.register(
            spec.evolve(tool_version="transaction-1"),
            tool,
            policy=ExecutionPolicy(trusted_intent_required=True),
        )
        policies = PermissionEngine()
        dispatcher = ToolDispatcher(
            tools,
            policies,
            ToolScheduler(),
            MemoryJournal(),
            middleware=(TransactionMiddleware(tools),),
        )
        dispatcher.bind(
            RunBinding(grant, policies.discover(tools, grant), ToolBudget(config.budget), "cancel")
        )
        call = ToolCall(
            call_id="call",
            run_id="run",
            message_id="m",
            name="execute_refund",
            arguments={"intent_id": "intent-fake"},
            complete=True,
        )
        result = await dispatcher.dispatch(
            call,
            ToolExecutionContext(
                actor_ref="alice",
                tenant_ref="demo",
                run=context,
                call_id="call",
                cancellation=CancellationContext(token_ref="cancel"),
                intent_ref="intent-fake",
            ),
        )
        assert result.status is ToolStatus.DENIED
        assert result.error and result.error.code == "TRUSTED_INTENT_REQUIRED"
        assert tool.calls == 0

    asyncio.run(run())


def test_receipt_requires_exact_trusted_intent_and_preserves_unknown():
    ctx = ToolExecutionContext(
        actor_ref="alice",
        tenant_ref="demo",
        run=RunContext(session_id="session", run_id="r"),
        call_id="call",
        cancellation=CancellationContext(token_ref="cancel"),
        intent_ref="intent-one",
    )
    result = {
        "intent_id": "intent-one",
        "effect_id": "effect-one",
        "status": "UNKNOWN",
        "external_effect_certainty": "UNKNOWN",
        "retry_allowed": False,
    }
    outcome = asyncio.run(verify_transaction(result, ctx))
    assert outcome.certainty is EffectCertainty.UNKNOWN and outcome.evidence_ref == "effect-one"
    with pytest.raises(ToolFault, match="INVALID_TRANSACTION_RECEIPT"):
        asyncio.run(verify_transaction({**result, "intent_id": "intent-two"}, ctx))
    with pytest.raises(ToolFault, match="INVALID_TRANSACTION_RECEIPT"):
        asyncio.run(verify_transaction({**result, "status": "COMMITTED"}, ctx))


def test_durable_states_preserve_fence_until_local_finalization_completes():
    ctx = ToolExecutionContext(
        actor_ref="alice",
        tenant_ref="demo",
        run=RunContext(session_id="session", run_id="r"),
        call_id="call",
        cancellation=CancellationContext(token_ref="cancel"),
        intent_ref="intent-one",
    )
    base = {
        "intent_id": "intent-one",
        "effect_id": "effect-one",
        "retry_allowed": False,
        "amount_minor": 29900,
        "currency": "CNY",
    }
    for pending_state in ("EXTERNAL_CONFIRMED", "FINALIZING", "FINALIZATION_PENDING"):
        outcome = asyncio.run(
            verify_transaction(
                {
                    **base,
                    "status": pending_state,
                    "external_effect_certainty": "EFFECT_CONFIRMED",
                    "local_finalization_state": "PENDING",
                    "external_refund_id": "00000000-0000-4000-8000-000000000001",
                },
                ctx,
            )
        )
        assert outcome.certainty is EffectCertainty.UNKNOWN
        assert outcome.evidence_ref == "effect-one"

    recon = asyncio.run(
        verify_transaction(
            {
                **base,
                "status": "RECONCILIATION_REQUIRED",
                "external_effect_certainty": "UNKNOWN",
            },
            ctx,
        )
    )
    assert recon.certainty is EffectCertainty.UNKNOWN

    no_effect = asyncio.run(
        verify_transaction(
            {
                **base,
                "status": "NO_EFFECT_CONFIRMED",
                "external_effect_certainty": "NO_EFFECT_CONFIRMED",
            },
            ctx,
        )
    )
    assert no_effect.certainty is EffectCertainty.NONE

    with pytest.raises(ToolFault, match="INVALID_TRANSACTION_RECEIPT"):
        asyncio.run(
            verify_transaction(
                {
                    **base,
                    "status": "COMMITTED",
                    "external_effect_certainty": "EFFECT_CONFIRMED",
                    "local_finalization_state": "PENDING",
                    "external_refund_id": "00000000-0000-4000-8000-000000000001",
                },
                ctx,
            )
        )

    committed = asyncio.run(
        verify_transaction(
            {
                **base,
                "status": "COMMITTED",
                "external_effect_certainty": "EFFECT_CONFIRMED",
                "local_finalization_state": "COMPLETED",
                "external_refund_id": "00000000-0000-4000-8000-000000000001",
            },
            ctx,
        )
    )
    assert committed.certainty is EffectCertainty.CONFIRMED
    assert committed.external_transaction_id == "00000000-0000-4000-8000-000000000001"


def test_reconciliation_receipt_and_per_effect_write_fence():
    ctx = ToolExecutionContext(
        actor_ref="alice",
        tenant_ref="demo",
        run=RunContext(session_id="session", run_id="r"),
        call_id="call",
        cancellation=CancellationContext(token_ref="cancel"),
    )
    resolved = asyncio.run(
        verify_reconciliation(
            {
                "effect_id": "effect-one",
                "business_status": "COMMITTED",
                "external_effect_certainty": "EFFECT_CONFIRMED",
                "external_refund_id": "00000000-0000-4000-8000-000000000002",
            },
            ctx,
        )
    )
    assert resolved.certainty is EffectCertainty.CONFIRMED
    assert resolved.external_transaction_id == "00000000-0000-4000-8000-000000000002"

    pending = asyncio.run(
        verify_reconciliation(
            {
                "effect_id": "effect-two",
                "business_status": "MANUAL_REVIEW_REQUIRED",
                "external_effect_certainty": "UNKNOWN",
            },
            ctx,
        )
    )
    assert pending.certainty is EffectCertainty.UNKNOWN

    # Per-effect fence: resolving effect-one MUST NOT unblock unresolved effect-two
    fence = RunWriteFence()
    fence.latch("effect-one")
    fence.latch("effect-two")
    assert fence.blocked is True
    assert fence.resolve("effect-one") is True
    assert fence.blocked is True
    assert fence.resolve("effect-unknown") is False
    assert fence.blocked is True
    assert fence.resolve("effect-two") is True
    assert fence.blocked is False


def test_cross_tool_refund_receipt_verification():
    ctx = ToolExecutionContext(
        actor_ref="alice",
        tenant_ref="demo",
        run=RunContext(session_id="session", run_id="r"),
        call_id="call",
        cancellation=CancellationContext(token_ref="cancel"),
    )
    committed = asyncio.run(
        verify_cross_tool_refund(
            {
                "resolution_type": "EXISTING_INTENT",
                "effect_id": "effect-1",
                "business_status": "COMMITTED",
                "external_effect_certainty": "EFFECT_CONFIRMED",
                "external_refund_id": "00000000-0000-4000-8000-000000000003",
            },
            ctx,
        )
    )
    assert committed.certainty is EffectCertainty.CONFIRMED
    assert committed.external_transaction_id == "00000000-0000-4000-8000-000000000003"

    conflict = asyncio.run(
        verify_cross_tool_refund(
            {
                "resolution_type": "INTENT_CONFLICT",
                "business_status": "UNKNOWN",
            },
            ctx,
        )
    )
    assert conflict.certainty is EffectCertainty.NONE

    unresolved = asyncio.run(
        verify_cross_tool_refund(
            {
                "resolution_type": "UNRESOLVED_EXISTING_EFFECT",
                "effect_id": "effect-2",
                "business_status": "MANUAL_REVIEW_REQUIRED",
                "external_effect_certainty": "UNKNOWN",
            },
            ctx,
        )
    )
    assert unresolved.certainty is EffectCertainty.UNKNOWN
    assert unresolved.evidence_ref == "effect-2"


def test_multi_agent_profiles_isolate_write_permissions():
    from nexus.integrations.commerce_agent import (
        AUTOMATION_WORKER_ID,
        FINANCE_AGENT_ID,
        automation_configuration,
        finance_configuration,
    )

    base = AgentConfig("base", "v1", frozenset())
    finance = finance_configuration(base)
    automation = automation_configuration(base)
    assert finance.agent_id == FINANCE_AGENT_ID
    assert "reconcile_transaction" in finance.allowed_tools
    assert "execute_refund" not in finance.allowed_tools
    assert "process_approved_refund" not in finance.allowed_tools

    assert automation.agent_id == AUTOMATION_WORKER_ID
    assert "process_approved_refund" in automation.allowed_tools
    assert "reconcile_transaction" in automation.allowed_tools
    assert "execute_refund" not in automation.allowed_tools
