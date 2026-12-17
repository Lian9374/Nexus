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
from nexus.integrations.transactions import TransactionMiddleware, verify_transaction
from nexus.runtime.policy import AgentConfig, TrustedActor
from nexus.tools.builtins import definition
from nexus.tools.dispatcher import RunBinding, ToolBudget, ToolDispatcher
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
