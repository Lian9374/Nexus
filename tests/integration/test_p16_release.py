"""Release gates for durable write protection, configuration, and replay."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from nexus.bootstrap.local import load_launch, provider_config
from nexus.cli.main import replay
from nexus.core.budget import BudgetLimit
from nexus.core.events import EventType
from nexus.core.tools import CancellationContext, EffectClass, ToolCall, ToolExecutionContext
from nexus.model.errors import GatewayError
from nexus.persistence.sqlite import SQLiteStore
from nexus.runtime.context import ContextBuilder, PromptRegistry
from nexus.runtime.demo import FixtureModel, calls_reply, gateway_for, request_for, unknown_tools
from nexus.runtime.engine import AgentRuntime, RuntimeDependencies
from nexus.runtime.policy import AgentConfig, Reason
from nexus.tools.dispatcher import RunBinding, ToolBudget, ToolDispatcher
from nexus.tools.fixtures import FixtureLedger
from nexus.tools.permissions import PermissionEngine
from nexus.tools.scheduler import ToolScheduler


@pytest.mark.parametrize("journal_failure", [False, True])
def test_durable_write_gate_survives_reopen(tmp_path: Path, journal_failure: bool):
    path = tmp_path / "harness.sqlite"
    ledger = FixtureLedger(tmp_path / "external.sqlite")
    names = frozenset({"write_a", "write_b"})
    request = request_for(names, writing=True)

    async def run():
        with SQLiteStore(path, request.actor.tenant, request.actor.actor) as store:
            store.create(request.context.session_id, title="fixture", agent="demo")
            store.reserve(request.context.run_id, request.context.session_id, "demo")
            if journal_failure:
                store.db.execute("""CREATE TRIGGER simulate_failed_start BEFORE INSERT ON journal
                    WHEN json_extract(NEW.body,'$.state')='starting'
                    BEGIN SELECT RAISE(ABORT,'fixture unavailable'); END""")

            def plan(_):
                assert not ledger.read()
                return calls_reply(("a", "write_a", {}), ("b", "write_b", {}))

            model = FixtureModel(plan)
            dispatcher = ToolDispatcher(
                unknown_tools(ledger), PermissionEngine(), ToolScheduler(), store, events=store
            )
            runtime = AgentRuntime(
                RuntimeDependencies(
                    gateway_for(model),
                    dispatcher,
                    store,
                    store,
                    ContextBuilder(PromptRegistry()),
                ),
                (AgentConfig("demo", "fixture", names, budget=BudgetLimit(model_rounds=1)),),
            )
            result = await runtime.run(request)
            assert len(model.requests) == 1
            if journal_failure:
                assert len(ledger.read()) == 0
            else:
                assert result.reason is Reason.EXTERNAL_OUTCOME_UNKNOWN
                assert len(ledger.read()) == len(result.unresolved) == 1
            events = store.for_run(request.context.run_id)
            target = tmp_path / "trace.jsonl"
            target.write_text("".join(e.model_dump_json() + "\n" for e in events), encoding="utf8")
            assert replay(target)["events"] == len(events)
            assert len(model.requests) == 1
            assert (
                bool(EventType.TOOL_OUTCOME_UNKNOWN in {e.type for e in events}) != journal_failure
            )

    asyncio.run(run())
    with SQLiteStore(path, request.actor.tenant, request.actor.actor) as reopened:
        status = reopened.inspect(request.context.run_id)
        if journal_failure:
            assert not status["unresolved_execution_ids"]
            assert len(ledger.read()) == 0
        else:
            assert status["state"] == "paused"
            assert status["unresolved_execution_ids"]
            assert any(
                r["state"] == "starting" and r["effect"] == EffectClass.WRITE
                for r in reopened.journal(request.context.run_id)
            )
            with pytest.raises(ValueError, match="unresolved external operation"):
                reopened.reserve("replacement", request.context.session_id, "demo")
            assert len(ledger.read()) == 1


def test_precedence_and_real_configuration_never_falls_back(tmp_path):
    path = tmp_path / "example.toml"
    path.write_text(
        'model_provider="anthropic"\nmodel_id="file-model"\n'
        'model_base_url="https://api.example"\n[budget]\nmodel_rounds=4\ntool_calls=5\n',
        encoding="utf8",
    )
    env = {
        "NEXUS_MODEL_ID": "env-model",
        "NEXUS_BUDGET_MODEL_ROUNDS": "3",
        "NEXUS_DB": "local.sqlite",
    }
    launch = load_launch(path, environ=env, explicit={"model_id": "flag-model"})
    assert launch.settings.model_id == "flag-model"
    assert launch.settings.budget.model_rounds == 3
    assert launch.settings.budget.tool_calls == 5
    assert launch.database == Path("local.sqlite")
    with pytest.raises(GatewayError, match="LIVE_CONFIGURATION_MISSING"):
        provider_config(launch, env)
    provider = provider_config(launch, {**env, "ANTHROPIC_AUTH_TOKEN": "synthetic-test-token"})
    assert provider is not None
    assert provider.options.models[provider.alias] == "flag-model"
    enlarged = replace(
        launch, settings=launch.settings.model_copy(update={"max_output_tokens": 640})
    )
    configured = provider_config(enlarged, {**env, "ANTHROPIC_AUTH_TOKEN": "synthetic-test-token"})
    assert configured is not None and configured.capabilities.max_output_tokens == 640
    assert "synthetic-test-token" not in repr(provider)


def test_unauthorized_and_invalid_external_write_have_zero_effects(tmp_path):
    async def run():
        ledger = FixtureLedger(tmp_path / "oracle.sqlite")
        names = frozenset({"write_a"})
        request = request_for(names, writing=True)
        config = AgentConfig("demo", "fixture", names)
        grant = request.actor.grant(request.context, config)
        with SQLiteStore(tmp_path / "harness.sqlite", grant.tenant, grant.actor) as store:
            store.create(grant.context.session_id, title="fixture", agent="demo")
            store.reserve(grant.context.run_id, grant.context.session_id, "demo")
            registry = unknown_tools(ledger)
            permission = PermissionEngine()
            dispatcher = ToolDispatcher(registry, permission, ToolScheduler(), store)
            binding = RunBinding(
                grant, permission.discover(registry, grant), ToolBudget(config.budget), "cancel"
            )
            for name, args, updated, expected in (
                ("unauthorized", {}, replace(grant, deny=names), "TOOL_PERMISSION_DENIED"),
                ("invalid", {"unexpected": True}, grant, "TOOL_INPUT_SCHEMA"),
            ):
                dispatcher.bind(replace(binding, grant=updated))
                result = await dispatcher.dispatch(
                    ToolCall(
                        call_id=name,
                        name="write_a",
                        message_id="assistant",
                        run_id=grant.context.run_id,
                        arguments=args,
                        complete=True,
                    ),
                    ToolExecutionContext(
                        actor_ref=grant.actor,
                        tenant_ref=grant.tenant,
                        run=grant.context,
                        call_id=name,
                        cancellation=CancellationContext(token_ref="cancel"),
                    ),
                )
                assert result.error and result.error.code == expected
            assert not ledger.read()
            assert all(row["state"] != "starting" for row in store.journal(grant.context.run_id))

    asyncio.run(run())
