"""Unit tests for 4-level Context Compaction (Snip, Micro, Auto, Reactive) & Context Collapse/Drain."""

import asyncio
from datetime import UTC, datetime

from nexus.bootstrap.memory import InMemoryEventSink, InMemorySessionStore
from nexus.context import (
    CompactionLevel,
    ContextBudgetConfig,
    ContextCompactor,
    TokenBudgetManager,
    micro_compact,
    snip_compact,
)
from nexus.core.messages import (
    FinishReason,
    Message,
    Role,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from nexus.core.stream import MessageComplete, TextDelta
from nexus.core.tools import (
    EffectCertainty,
    ToolCall,
    ToolResult,
    ToolStatus,
)
from nexus.core.wire import RunContext
from nexus.model.errors import GatewayError
from nexus.model.gateway import Capabilities, ModelGateway, ModelRouter, ProviderRegistry, Support
from nexus.model.providers import ScriptedModel
from nexus.runtime.context import ContextBuilder, PromptRegistry
from nexus.runtime.engine import AgentRuntime, RuntimeDependencies
from nexus.runtime.policy import AgentConfig, Outcome, RunRequest, TrustedActor
from nexus.tools.dispatcher import ToolDispatcher
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler


def _msg(
    role: Role,
    seq: int,
    run_id: str,
    text: str,
    *,
    session_id: str = "sess-1",
) -> Message:
    return Message(
        message_id=f"m-{seq}",
        role=role,
        sequence=seq,
        session_id=session_id,
        run_id=run_id,
        source="test",
        created_at=datetime.now(UTC),
        blocks=(TextBlock(text=text),),
        finish_reason=FinishReason.STOP if role is Role.ASSISTANT else None,
    )


def _tool_pair(
    seq_start: int,
    run_id: str,
    call_id: str,
    content: dict[str, object],
    *,
    certainty: EffectCertainty = EffectCertainty.NONE,
    session_id: str = "sess-1",
) -> tuple[Message, Message]:
    call_msg = Message(
        message_id=f"m-{seq_start}",
        role=Role.ASSISTANT,
        sequence=seq_start,
        session_id=session_id,
        run_id=run_id,
        source="test",
        created_at=datetime.now(UTC),
        blocks=(
            ToolUseBlock(
                call=ToolCall(
                    call_id=call_id,
                    name="query_order",
                    arguments={"order_id": "ORD-1024"},
                    message_id=f"m-{seq_start}",
                    run_id=run_id,
                    complete=True,
                )
            ),
        ),
        finish_reason=FinishReason.TOOL_CALLS,
    )
    res_msg = Message(
        message_id=f"m-{seq_start + 1}",
        role=Role.TOOL,
        sequence=seq_start + 1,
        session_id=session_id,
        run_id=run_id,
        source="test",
        created_at=datetime.now(UTC),
        blocks=(
            ToolResultBlock(
                result=ToolResult(
                    call_id=call_id,
                    execution_id=f"exec-{call_id}",
                    run_id=run_id,
                    status=(
                        ToolStatus.UNKNOWN
                        if certainty is EffectCertainty.UNKNOWN
                        else ToolStatus.SUCCESS
                    ),
                    certainty=certainty,
                    duration_seconds=0.01,
                    content=content,
                    evidence_ref=f"ev:{call_id}",
                )
            ),
        ),
    )
    return call_msg, res_msg


def test_snip_compact_trims_old_runs_but_preserves_system_active_and_unknown() -> None:
    sys_msg = _msg(Role.SYSTEM, 0, "run-sys", "system policy")
    r1_u = _msg(Role.USER, 1, "run-1", "old question 1")
    r1_a = _msg(Role.ASSISTANT, 2, "run-1", "old answer 1")
    # run-2 has an UNKNOWN external effect -> MUST NEVER BE SNIPPED!
    r2_c, r2_t = _tool_pair(
        3,
        "run-2",
        "call-unk",
        {"order_id": "ORD-1024", "effect_id": "eff-99", "external_effect_certainty": "UNKNOWN"},
        certainty=EffectCertainty.UNKNOWN,
    )
    r3_u = _msg(Role.USER, 5, "run-3", "recent question")
    r3_a = _msg(Role.ASSISTANT, 6, "run-3", "recent answer")
    r4_u = _msg(Role.USER, 7, "run-active", "current question")

    all_msgs = (sys_msg, r1_u, r1_a, r2_c, r2_t, r3_u, r3_a, r4_u)
    snipped = snip_compact(all_msgs, active_run_id="run-active", keep_recent_runs=1)
    kept_runs = {m.run_id for m in snipped}
    assert "run-sys" in kept_runs
    assert "run-1" not in kept_runs  # old safe run trimmed
    assert "run-2" in kept_runs  # UNKNOWN external effect preserved!
    assert "run-3" in kept_runs  # most recent 1 completed run kept
    assert "run-active" in kept_runs


def test_micro_compact_enforces_tool_result_budget_and_keeps_artifact_ref() -> None:
    _, big_res = _tool_pair(
        1,
        "run-1",
        "call-big",
        {
            "order_id": "ORD-1024",
            "status": "PAID",
            "artifact_ref": "logs/maven-test-001.txt",
            "raw_log": "X" * 4000,
        },
    )
    out = micro_compact((big_res,), max_tool_result_chars=300)
    block = out[0].blocks[0]
    assert isinstance(block, ToolResultBlock)
    assert block.result.call_id == "call-big"
    assert block.result.content["compacted"] is True
    assert block.result.content["order_id"] == "ORD-1024"
    assert block.result.content["source_artifact"] == "logs/maven-test-001.txt"
    assert "raw_log" not in block.result.content


def test_context_collapse_and_drain_avoids_expensive_summarizer() -> None:
    summarizer_called = 0

    def expensive_summarizer(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal summarizer_called
        summarizer_called += 1
        raise AssertionError("Summarizer should not be called when staged collapse can be drained")

    compactor = ContextCompactor(summarizer=expensive_summarizer)
    msgs = (
        _msg(Role.USER, 1, "run-1", "investigate ORD-1024"),
        _msg(Role.ASSISTANT, 2, "run-1", "ORD-1024 is PAID"),
        _msg(Role.USER, 3, "run-active", "follow-up"),
    )
    staged = compactor.stage_collapse("sess-1", msgs, active_run_id="run-active")
    assert staged is not None

    drained = compactor.compact("sess-1", msgs, (), active_run_id="run-active", trigger="AUTO")
    assert drained.compacted is True
    assert drained.trigger == "CONTEXT_DRAIN"
    assert drained.drained_collapse_id == staged.collapse_id
    assert drained.compaction_model_tokens == 0
    assert summarizer_called == 0


def test_reactive_compact_and_attempt_ceiling() -> None:
    compactor = ContextCompactor(
        TokenBudgetManager(ContextBudgetConfig(max_tool_result_chars=600, max_reactive_attempts=2))
    )
    sys_msg = _msg(Role.SYSTEM, 0, "run-sys", "system")
    r1_u = _msg(Role.USER, 1, "run-1", "old prompt " + "A" * 500)
    r1_a = _msg(Role.ASSISTANT, 2, "run-1", "old reply " + "B" * 500)
    r2_u = _msg(Role.USER, 3, "run-active", "active prompt")
    msgs = (sys_msg, r1_u, r1_a, r2_u)

    res = compactor.reactive_compact("sess-1", msgs, (), active_run_id="run-active", attempt=1)
    assert res.compacted is True
    assert res.level == CompactionLevel.REACTIVE.value
    assert res.estimated_after < res.estimated_before

    capped = compactor.reactive_compact("sess-1", msgs, (), active_run_id="run-active", attempt=3)
    assert capped.compacted is False
    assert capped.error == "REACTIVE_ATTEMPT_LIMIT_EXCEEDED"


def test_agent_runtime_recovers_from_context_length_exceeded_via_reactive_compaction() -> None:
    class _OverflowOnceModel:
        def __init__(self) -> None:
            self.calls = 0

        async def stream(self, request):  # type: ignore[no-untyped-def]
            self.calls += 1
            if self.calls == 1:
                raise GatewayError("CONTEXT_LENGTH_EXCEEDED", stage="http", status=400)
            scripted = ScriptedModel(
                (
                    TextDelta(index=0, text="Recovered after reactive compaction."),
                    MessageComplete(reason=FinishReason.STOP),
                )
            )
            async for ev in scripted.stream(request):
                yield ev

        async def complete(self, request):  # type: ignore[no-untyped-def]
            raise NotImplementedError

    model = _OverflowOnceModel()
    registry = ProviderRegistry()
    registry.register(
        "overflow",
        model,  # type: ignore[arg-type]
        {"m1": Capabilities("fake", streaming=Support.SUPPORTED, context_window=32000)},
    )
    gateway = ModelGateway(ModelRouter(registry))
    events = InMemoryEventSink()
    sessions = InMemorySessionStore()
    dispatcher = ToolDispatcher(
        ToolRegistry(), PermissionEngine(), ToolScheduler(), MemoryJournal(), events=events
    )
    prompts = PromptRegistry()
    context_builder = ContextBuilder(
        prompts,
        budget_config=ContextBudgetConfig(auto_compaction=False, max_reactive_attempts=2),
    )
    runtime = AgentRuntime(
        RuntimeDependencies(
            gateway=gateway,
            dispatcher=dispatcher,
            sessions=sessions,
            events=events,
            context=context_builder,
        ),
        (AgentConfig(agent_id="a1", model_id="m1", prompt_version="0.1"),),
    )
    actor = TrustedActor(actor="op-1", tenant="t1")

    async def _run() -> None:
        # First create a prior completed run so reactive compaction has real history to shrink
        r1_model = ScriptedModel(
            (
                TextDelta(index=0, text="Long historical response " + ("Z" * 1200)),
                MessageComplete(reason=FinishReason.STOP),
            )
        )
        registry.register(
            "seed",
            r1_model,
            {"m-seed": Capabilities("fake", streaming=Support.SUPPORTED, context_window=32000)},
        )
        rt_seed = AgentRuntime(
            RuntimeDependencies(
                gateway=gateway,
                dispatcher=dispatcher,
                sessions=sessions,
                events=events,
                context=context_builder,
            ),
            (AgentConfig(agent_id="seed", model_id="m-seed", prompt_version="0.1"),),
        )
        seed_res = await rt_seed.run(
            RunRequest(
                context=RunContext(session_id="s-re", run_id="run-seed-1"),
                agent_id="seed",
                user_input="Seed turn " + ("Y" * 800),
                actor=actor,
            )
        )
        assert seed_res.outcome in {Outcome.VERIFIED, Outcome.UNVERIFIED}

        # Now run with _OverflowOnceModel: attempt 1 hits CONTEXT_LENGTH_EXCEEDED -> reactive_compact -> attempt 2 succeeds!
        res = await runtime.run(
            RunRequest(
                context=RunContext(session_id="s-re", run_id="run-re-2"),
                agent_id="a1",
                user_input="Trigger overflow recovery",
                actor=actor,
            )
        )
        assert res.outcome in {Outcome.VERIFIED, Outcome.UNVERIFIED}
        assert model.calls == 2

    asyncio.run(_run())
