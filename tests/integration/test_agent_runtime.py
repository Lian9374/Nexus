"""Fault oracles and protocol regressions for the production runtime path."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from nexus.core.budget import BudgetLimit
from nexus.core.events import EventType
from nexus.core.messages import FinishReason, ToolResultBlock
from nexus.core.state import RunState
from nexus.core.stream import MessageComplete, ToolCallStart
from nexus.core.tools import ToolStatus
from nexus.core.wire import RunContext
from nexus.model.errors import GatewayError
from nexus.model.gateway import RetryPolicy
from nexus.runtime.demo import (
    COMMERCE,
    FixtureModel,
    calls_reply,
    commerce_evidence,
    commerce_plan,
    feedback,
    gateway_for,
    request_for,
    setup,
    text_reply,
    unknown_tools,
)
from nexus.runtime.policy import (
    AgentConfig,
    Completion,
    Decision,
    EvidenceVerifier,
    Outcome,
    Reason,
    RunResult,
    StructuredVerifier,
)
from nexus.tools.builtins import definition
from nexus.tools.fixtures import FakeTool, FixtureLedger
from nexus.tools.registry import ToolRegistry
from nexus.tools.types import ExecutionPolicy


def test_normal_run_and_stream_share_one_execution():
    async def run():
        provider = FixtureModel(lambda _: text_reply("hello"))
        runtime, sessions, events, _ = setup(gateway_for(provider), AgentConfig("demo", "fixture"))
        request = request_for(frozenset())
        async with asyncio.TaskGroup() as group:
            result = group.create_task(runtime.run(request))

            async def stream():
                return [item async for item in runtime.stream(request)]

            stream_result = group.create_task(stream())
        rows = stream_result.result()
        assert rows[-1] == result.result()
        assert result.result().outcome is Outcome.UNVERIFIED
        assert result.result().run.state is RunState.COMPLETED
        assert len(provider.requests) == 1
        assert len(events.for_run(request.context.run_id)) == len(rows) - 1
        assert sessions.get(request.actor.tenant, request.context.session_id) is not None
        assert runtime.cancel(request.context.run_id, request.actor) is False

    asyncio.run(run())


def test_stream_text_is_ephemeral_and_session_history_is_scoped():
    async def run():
        model = FixtureModel(lambda _: text_reply("private wording"))
        rt, _, events, _ = setup(gateway_for(model), AgentConfig("demo", "fixture"))
        request = request_for(frozenset(), task="private question")
        rows = [row async for row in rt.stream(request)]
        assert any(
            row.payload.get("text") == "private wording"
            for row in rows
            if not isinstance(row, RunResult)
        )
        assert all(
            "private" not in row.model_dump_json() for row in events.for_run(request.context.run_id)
        )
        next_request = replace(request, context=request.context.evolve(run_id="next-owned"))
        await rt.run(next_request)
        assert len(model.requests[-1].messages) == 4
        foreign = replace(
            next_request,
            context=next_request.context.evolve(run_id="foreign-run"),
            actor=replace(request.actor, tenant="foreign-tenant"),
        )
        await rt.run(foreign)
        assert len(model.requests[-1].messages) == 2
        wrong_actor = replace(request.actor, actor="somebody-else")
        with pytest.raises(KeyError):
            await rt.run(
                replace(
                    next_request,
                    context=next_request.context.evolve(run_id="wrong-actor"),
                    actor=wrong_actor,
                )
            )

    asyncio.run(run())


def test_attempt_budget_and_unknown_usage_across_model_retries():
    async def run(limit):
        model = FixtureModel(
            lambda _: (
                (GatewayError("RETRY", retryable=True),)
                if len(model.requests) == 1
                else text_reply("recovered")
            )
        )
        gateway = gateway_for(model)
        gateway.retries = RetryPolicy(attempts=2, initial=0, maximum=0)
        rt, _, _, _ = setup(gateway, AgentConfig("demo", "fixture", model_attempts=limit))
        result = await rt.run(request_for(frozenset()))
        assert len(model.requests) == result.model_attempts == limit
        assert result.model_calls == 1
        assert result.estimated_tokens > 0
        assert all(usage.total_tokens is None for usage in result.usage)
        return result.reason

    assert asyncio.run(run(1)) is Reason.MAX_MODEL_ATTEMPTS
    assert asyncio.run(run(2)) is Reason.MODEL_FINAL_RESPONSE


def test_inflight_model_respects_run_time_budget():
    async def run():
        model = FixtureModel(lambda _: (1.0, *text_reply("late")))
        rt, _, _, _ = setup(
            gateway_for(model), AgentConfig("demo", "fixture", runtime_timeout=0.06)
        )
        result = await rt.run(request_for(frozenset()))
        assert result.reason is Reason.TIME_BUDGET_EXCEEDED
        assert result.duration_seconds < 0.8
        assert not rt.deps.gateway.active

    asyncio.run(run())


def test_context_can_prune_whole_old_run_and_preserve_tool_affinity():
    async def run():
        names = frozenset({"query_order"})

        def plan(request):
            if request.context.run_id == "fresh-run":
                return text_reply("fresh")
            if not feedback(request):
                return calls_reply(("a", "query_order", {"order_id": "ORD-1024"}))
            return text_reply("older answer")

        model = FixtureModel(plan)
        runtime, _, events, _ = setup(
            gateway_for(model), AgentConfig("demo", "fixture", names, context_messages=5)
        )
        old_request = request_for(names)
        assert (await runtime.run(old_request)).model_calls == 2
        fresh = replace(old_request, context=old_request.context.evolve(run_id="fresh-run"))
        result = await runtime.run(fresh)
        assert result.reason is Reason.MODEL_FINAL_RESPONSE
        assert len(model.requests[-1].messages) == 2
        row = next(
            e for e in events.for_run("fresh-run") if e.type is EventType.RUNTIME_CONTEXT_BUILT
        )
        assert row.payload["omitted_messages"] == 4

    asyncio.run(run())


def test_tool_tries_stop_at_lower_cap_than_call_reservation():
    async def run():
        names = frozenset({"read"})
        registry = ToolRegistry()
        tool = FakeTool(result={"safe": True})
        registry.register(definition("read", "fixture", {}), tool)
        rt, _, _, _ = setup(
            gateway_for(FixtureModel(lambda _: calls_reply(("a", "read", {}), ("b", "read", {})))),
            AgentConfig("demo", "fixture", names, tool_attempts=1),
            registry=registry,
        )
        result = await rt.run(request_for(names))
        assert result.reason is Reason.MAX_TOOL_ATTEMPTS
        assert result.tool_calls == 2 and result.execution_attempts == tool.calls == 1

    asyncio.run(run())


def test_commerce_dynamic_planning_uses_previous_results():
    async def run():
        provider = FixtureModel(commerce_plan)
        runtime, sessions, events, _ = setup(
            gateway_for(provider),
            AgentConfig("demo", "fixture", COMMERCE),
            verifier=EvidenceVerifier(commerce_evidence),
        )
        request = request_for(COMMERCE)
        result = await runtime.run(request)
        assert result.outcome is Outcome.VERIFIED
        assert result.model_calls == 3
        assert result.execution_attempts == result.tool_calls == 4
        assert len(result.completion.evidence_refs) == 4
        assert [len(feedback(r)) for r in provider.requests] == [0, 3, 4]
        trace = events.for_run(request.context.run_id)
        assert [row.sequence for row in trace] == list(range(len(trace)))
        assert {event.trace for event in trace} == {result.run.context.trace}
        assert all("ORD-1024" not in row.model_dump_json() for row in trace)
        session = sessions.get(request.actor.tenant, request.context.session_id)
        assert session and len(session.messages) == 6

    asyncio.run(run())


def test_validation_failure_partial_results_and_safe_replan():
    async def run():
        names = frozenset({"query_order", "get_return_policy"})

        def plan(req):
            results = feedback(req)
            if not results:
                return calls_reply(
                    ("wrong", "query_order", {}),
                    ("policy", "get_return_policy", {"order_id": "ORD-1024"}),
                )
            if len(results) == 2:
                assert [r.status for r in results] == [
                    ToolStatus.INVALID_ARGUMENTS,
                    ToolStatus.SUCCESS,
                ]
                return calls_reply(("corrected", "query_order", {"order_id": "ORD-1024"}))
            return text_reply("corrected")

        runtime, _, _, _ = setup(
            gateway_for(FixtureModel(plan)), AgentConfig("demo", "fixture", names)
        )
        result = await runtime.run(request_for(names))
        assert result.reason is Reason.MODEL_FINAL_RESPONSE
        assert result.model_calls == 3
        assert result.tool_calls == 3
        assert result.execution_attempts == 2

    asyncio.run(run())


def test_parallel_reads_are_bounded_and_results_are_paired():
    async def run():
        registry = ToolRegistry()
        reader = FakeTool(delay=0.015, result={"observed": True})
        registry.register(definition("read", "fixture", {}), reader)
        names = frozenset({"read"})
        model = FixtureModel(
            lambda req: text_reply("done")
            if feedback(req)
            else calls_reply(*((str(i), "read", {}) for i in range(5)))
        )
        rt, _, _, _ = setup(
            gateway_for(model),
            AgentConfig("demo", "fixture", names, parallel_tools=2),
            registry=registry,
        )
        result = await rt.run(request_for(names))
        assert result.execution_attempts == 5
        assert reader.peak == 2
        assert [r.call_id for r in feedback(model.requests[-1])] == list(map(str, range(5)))

    asyncio.run(run())


def test_unknown_write_blocks_other_tool_name_with_independent_oracle(tmp_path: Path):
    async def run():
        ledger = FixtureLedger(tmp_path / "ledger.sqlite")
        names = frozenset({"write_a", "write_b", "read_only_check"})
        registry = unknown_tools(ledger)
        reader = FakeTool(result={"safe_observation": True})
        registry.register(definition("read_only_check", "Read-only oracle fixture", {}), reader)
        gateway = gateway_for(
            FixtureModel(
                lambda _: calls_reply(
                    ("a", "write_a", {}), ("b", "write_b", {}), ("c", "read_only_check", {})
                )
            )
        )
        rt, sessions, events, _ = setup(
            gateway, AgentConfig("demo", "fixture", names), registry=registry
        )
        request = request_for(names, writing=True)
        result = await rt.run(request)
        assert result.reason is Reason.EXTERNAL_OUTCOME_UNKNOWN
        assert result.run.state is RunState.PAUSED
        assert result.outcome is Outcome.EXTERNAL_OUTCOME_UNKNOWN
        assert result.model_calls == len(ledger.read()) == reader.calls == 1
        assert result.execution_attempts == 2
        assert len(result.unresolved) == 1
        stored = sessions.get(request.actor.tenant, request.context.session_id)
        assert stored is not None
        rows = [
            b.result for m in stored.messages for b in m.blocks if isinstance(b, ToolResultBlock)
        ]
        assert rows[1].error and rows[1].error.code == "TOOL_UNRESOLVED_WRITE"
        assert rows[2].status is ToolStatus.SUCCESS
        assert EventType.RUNTIME_RELIABILITY_BLOCKED in {
            e.type for e in events.for_run(request.context.run_id)
        }

    asyncio.run(run())


def test_approval_revoked_after_exposure_pauses_and_never_dispatches(monkeypatch):
    async def run():
        registry = ToolRegistry()
        tool = FakeTool()
        registry.register(
            definition("read", "fixture", {}), tool, policy=ExecutionPolicy(approval=True)
        )
        names = frozenset({"read"})

        def plan(_):
            original = bindings[0]
            bind(replace(original, grant=replace(original.grant, approvals=frozenset())))
            return calls_reply(("a", "read", {}))

        model = FixtureModel(plan)
        rt, _, _, _ = setup(
            gateway_for(model), AgentConfig("demo", "fixture", names), registry=registry
        )
        dispatcher = rt.deps.dispatcher
        bind = dispatcher.bind
        bindings = []

        def capture(binding):
            bindings.append(binding)
            bind(binding)

        monkeypatch.setattr(dispatcher, "bind", capture)
        request = request_for(names)
        result = await rt.run(replace(request, actor=replace(request.actor, approved=names)))
        assert model.requests[0].tools
        assert result.reason is Reason.APPROVAL_REQUIRED
        assert result.run.state is RunState.WAITING_FOR_APPROVAL
        assert tool.calls == 0

    asyncio.run(run())


def test_cancel_owner_and_same_tenant_session_exclusion():
    async def run():
        model = FixtureModel(
            lambda req: (
                (1.0, *text_reply("late")) if "cancel" in req.context.run_id else text_reply("ok")
            )
        )
        rt, _, _, _ = setup(gateway_for(model), AgentConfig("demo", "fixture"))
        base = request_for(frozenset())
        request = replace(base, context=base.context.evolve(run_id="cancel-me"))
        async for item in rt.stream(request):
            if isinstance(item, RunResult):
                result = item
                break
            if item.payload.get("state") == "waiting_for_model":
                with pytest.raises(KeyError):
                    rt.cancel("cancel-me", replace(base.actor, tenant="other"))
                with pytest.raises(ValueError, match="active run"):
                    await rt.run(replace(base, context=base.context.evolve(run_id="overlap")))
                other = replace(
                    base, context=RunContext(run_id="independent", session_id="other-session")
                )
                assert (await rt.run(other)).run.state is RunState.COMPLETED
                assert rt.cancel("cancel-me", base.actor)
                assert not rt.cancel("cancel-me", base.actor)
        else:
            pytest.fail("No result")
        assert result.reason is Reason.USER_CANCELLED
        assert result.run.state is RunState.CANCELLED

    asyncio.run(run())


@pytest.mark.parametrize(
    ("tuning", "reason"),
    [
        ({"context_tokens": 64}, Reason.CONTEXT_LIMIT_EXCEEDED),
        ({"budget": BudgetLimit(token_limit=500, token_warning=250)}, Reason.TOKEN_BUDGET_EXCEEDED),
        ({"cost_limit_microusd": 10}, Reason.COST_BUDGET_EXCEEDED),
    ],
)
def test_preflight_sends_no_request(tuning, reason):
    async def run():
        model = FixtureModel(lambda _: text_reply("unreachable"))
        rt, _, _, _ = setup(gateway_for(model), AgentConfig("demo", "fixture", **tuning))
        result = await rt.run(request_for(frozenset()))
        assert result.reason is reason
        assert result.model_calls == result.model_attempts == 0
        assert not model.requests

    asyncio.run(run())


def test_whole_tool_batch_is_reserved_before_execution():
    async def run():
        names = frozenset({"query_order", "get_return_policy"})
        model = FixtureModel(
            lambda _: calls_reply(("a", "query_order", {}), ("b", "get_return_policy", {}))
        )
        rt, _, _, log = setup(
            gateway_for(model),
            AgentConfig("demo", "fixture", names, budget=BudgetLimit(tool_calls=1)),
        )
        result = await rt.run(request_for(names))
        assert result.reason is Reason.MAX_TOOL_CALLS
        assert result.execution_attempts == result.tool_calls == 0
        assert not log.records()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("max_turns", "attempts", "repeat", "reason"),
    [
        (8, 8, 2, Reason.LOOP_DETECTED),
        (2, 8, 10, Reason.MAX_MODEL_TURNS),
        (8, 2, 10, Reason.MAX_MODEL_ATTEMPTS),
    ],
)
def test_termination_of_repeated_reads(max_turns, attempts, repeat, reason):
    async def run():
        names = frozenset({"query_order"})
        model = FixtureModel(
            lambda req: calls_reply((req.request_id, "query_order", {"order_id": "ORD-1024"}))
        )
        rt, _, _, _ = setup(
            gateway_for(model),
            AgentConfig(
                "demo",
                "fixture",
                names,
                budget=BudgetLimit(model_rounds=max_turns, no_progress_rounds=8),
                model_attempts=attempts,
                repeated_calls=repeat,
            ),
        )
        result = await rt.run(request_for(names))
        assert result.reason is reason
        assert result.tool_calls == result.model_calls == 2

    asyncio.run(run())


@pytest.mark.parametrize(
    "script",
    [
        (
            ToolCallStart(index=0, call_id="partial", name="query_order"),
            GatewayError("FAILED_AFTER_PARTIAL"),
        ),
        (MessageComplete(reason=FinishReason.OUTPUT_LIMIT),),
    ],
)
def test_incomplete_model_response_never_dispatches(script):
    async def run():
        names = frozenset({"query_order"})
        rt, _, _, log = setup(
            gateway_for(FixtureModel(lambda _: script)), AgentConfig("demo", "fixture", names)
        )
        result = await rt.run(request_for(names))
        assert result.reason is Reason.MODEL_FAILURE
        assert not log.records()

    asyncio.run(run())


def test_structured_output_and_missing_information_are_distinct():
    async def run():
        model = FixtureModel(lambda _: text_reply('{"answer":42}'))
        structure = StructuredVerifier(
            {
                "type": "object",
                "properties": {"answer": {"type": "integer"}},
                "required": ["answer"],
            }
        )
        rt, _, _, _ = setup(gateway_for(model), AgentConfig("demo", "fixture"), verifier=structure)
        assert (await rt.run(request_for(frozenset()))).outcome is Outcome.VERIFIED

        class Ask:
            def evaluate(self, *_):
                return Completion(
                    Decision.PAUSE, Reason.USER_INPUT_REQUIRED, human_action="request_order"
                )

        rt, _, _, _ = setup(gateway_for(model), AgentConfig("demo", "fixture"), verifier=Ask())
        assert (await rt.run(request_for(frozenset()))).run.state is RunState.WAITING_FOR_USER

    asyncio.run(run())
