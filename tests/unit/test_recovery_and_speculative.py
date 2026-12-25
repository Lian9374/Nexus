"""Unit tests for 7-Layer Recovery (Layer 3 Output Recovery, Layer 6 Model Fallback) & Speculative Execution."""

import asyncio

import pytest

from nexus.bootstrap.memory import InMemoryEventSink, InMemorySessionStore
from nexus.context import ContextBudgetConfig
from nexus.core.messages import FinishReason
from nexus.core.stream import MessageComplete, TextDelta
from nexus.core.tools import EffectClass
from nexus.core.wire import RunContext
from nexus.model.errors import GatewayError
from nexus.model.gateway import Capabilities, ModelGateway, ModelRouter, ProviderRegistry, Support
from nexus.model.providers import ScriptedModel
from nexus.runtime.context import ContextBuilder, PromptRegistry
from nexus.runtime.engine import AgentRuntime, RuntimeDependencies
from nexus.runtime.policy import AgentConfig, Outcome, RunRequest, TrustedActor
from nexus.runtime.speculative import (
    CopyOnWriteOverlay,
    PromptSuggestionEngine,
    SpeculativeExecutor,
    SpeculativePolicy,
    SpeculativeSecurityError,
)
from nexus.tools.dispatcher import ToolDispatcher
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler


def _make_runtime(registry: ProviderRegistry, config: AgentConfig) -> AgentRuntime:
    gateway = ModelGateway(ModelRouter(registry))
    events = InMemoryEventSink()
    sessions = InMemorySessionStore()
    dispatcher = ToolDispatcher(
        ToolRegistry(), PermissionEngine(), ToolScheduler(), MemoryJournal(), events=events
    )
    context_builder = ContextBuilder(
        PromptRegistry(),
        budget_config=ContextBudgetConfig(auto_compaction=False, max_reactive_attempts=2),
    )
    return AgentRuntime(
        RuntimeDependencies(
            gateway=gateway,
            dispatcher=dispatcher,
            sessions=sessions,
            events=events,
            context=context_builder,
        ),
        (config,),
    )


def test_layer3_output_token_escalation_and_continuation_recovery() -> None:
    class _TruncatingModel:
        def __init__(self) -> None:
            self.seen_max_tokens: list[int] = []

        async def stream(self, request):  # type: ignore[no-untyped-def]
            self.seen_max_tokens.append(request.max_output_tokens)
            call_idx = len(self.seen_max_tokens)
            if call_idx == 1:
                # Truncated at 128 -> triggers escalation to 256
                script = (
                    TextDelta(index=0, text="Truncated draft"),
                    MessageComplete(reason=FinishReason.OUTPUT_LIMIT),
                )
            elif call_idx == 2:
                # Truncated at cap (256) -> triggers continuation
                script = (
                    TextDelta(index=0, text="Part 1 "),
                    MessageComplete(reason=FinishReason.OUTPUT_LIMIT),
                )
            else:
                # Continuation completes cleanly
                script = (
                    TextDelta(index=0, text="Part 2 complete."),
                    MessageComplete(reason=FinishReason.STOP),
                )
            async for ev in ScriptedModel(script).stream(request):
                yield ev

        async def complete(self, request):  # type: ignore[no-untyped-def]
            raise NotImplementedError

    model = _TruncatingModel()
    registry = ProviderRegistry()
    registry.register(
        "trunc",
        model,  # type: ignore[arg-type]
        {
            "m-trunc": Capabilities(
                "fake", streaming=Support.SUPPORTED, context_window=16000, max_output_tokens=256
            )
        },
    )
    rt = _make_runtime(
        registry,
        AgentConfig(
            agent_id="a-trunc",
            model_id="m-trunc",
            prompt_version="0.1",
            output_tokens=128,
            max_escalated_output_tokens=256,
            max_output_escalations=1,
            max_output_continuations=2,
        ),
    )
    actor = TrustedActor(actor="op-1", tenant="t1")

    async def _run() -> None:
        res = await rt.run(
            RunRequest(
                context=RunContext(session_id="s-l3", run_id="run-l3"),
                agent_id="a-trunc",
                user_input="Write detailed report",
                actor=actor,
            )
        )
        assert res.outcome in {Outcome.VERIFIED, Outcome.UNVERIFIED}
        assert model.seen_max_tokens == [128, 256, 256]
        assert res.final_message is not None
        final_text = "".join(b.text for b in res.final_message.blocks if hasattr(b, "text"))
        assert final_text == "Part 1 Part 2 complete."

    asyncio.run(_run())


def test_layer6_model_fallback_on_529_overloaded() -> None:
    class _OverloadedPrimary:
        async def stream(self, request):  # type: ignore[no-untyped-def]
            raise GatewayError("OVERLOADED", stage="http", status=529)
            yield  # pragma: no cover

        async def complete(self, request):  # type: ignore[no-untyped-def]
            raise NotImplementedError

    backup = ScriptedModel(
        (
            TextDelta(index=0, text="Served cleanly by fallback model."),
            MessageComplete(reason=FinishReason.STOP),
        )
    )
    registry = ProviderRegistry()
    registry.register(
        "primary",
        _OverloadedPrimary(),  # type: ignore[arg-type]
        {"m-primary": Capabilities("fake", streaming=Support.SUPPORTED, context_window=16000)},
    )
    registry.register(
        "backup",
        backup,
        {"m-backup": Capabilities("fake", streaming=Support.SUPPORTED, context_window=16000)},
    )
    rt = _make_runtime(
        registry,
        AgentConfig(
            agent_id="a-fb",
            model_id="m-primary",
            fallback_models=("m-backup",),
            prompt_version="0.1",
        ),
    )
    actor = TrustedActor(actor="op-1", tenant="t1")

    async def _run() -> None:
        res = await rt.run(
            RunRequest(
                context=RunContext(session_id="s-l6", run_id="run-l6"),
                agent_id="a-fb",
                user_input="Check order status",
                actor=actor,
            )
        )
        assert res.outcome in {Outcome.VERIFIED, Outcome.UNVERIFIED}
        assert res.final_message is not None
        final_text = "".join(b.text for b in res.final_message.blocks if hasattr(b, "text"))
        assert "fallback model" in final_text

    asyncio.run(_run())


def test_speculative_execution_policy_promote_conflict_and_discard() -> None:
    # 1. Policy enforces read-only boundary
    SpeculativePolicy.assert_tool_allowed("query_order", EffectClass.READ_ONLY)
    with pytest.raises(SpeculativeSecurityError):
        SpeculativePolicy.assert_tool_allowed("execute_refund", EffectClass.WRITE)
    with pytest.raises(SpeculativeSecurityError):
        SpeculativePolicy.assert_tool_allowed("delete_order", EffectClass.READ_ONLY)

    # 2. Prompt suggestion predicts read-only follow-up
    predictor = PromptSuggestionEngine()
    sug = predictor.predict("查询 ORD-1024 状态", "ORD-1024 状态为 PAID")
    assert sug is not None and sug.target_order_id == "ORD-1024"

    async def _run() -> None:
        executor = SpeculativeExecutor(max_concurrent=2)

        async def _prefetch_stock(overlay: CopyOnWriteOverlay) -> tuple[dict[str, object], int]:
            await asyncio.sleep(0.01)
            overlay.write("prefetched_sku", {"sku": "SKU-HEADPHONES-WHITE", "available": 10})
            return {"sku": "SKU-HEADPHONES-WHITE", "available": 10}, 120

        # Case A: Accepted & version matches -> Promote succeeds
        await executor.start("sess-a", sug, _prefetch_stock, base_version=1)
        workspace_a: dict[str, object] = {}
        promoted = await executor.promote("sess-a", workspace_a, current_version=1)
        assert promoted == {"sku": "SKU-HEADPHONES-WHITE", "available": 10}
        assert workspace_a["prefetched_sku"] == {"sku": "SKU-HEADPHONES-WHITE", "available": 10}

        # Case B: Version changed while speculating -> Conflict blocks promote & discards
        await executor.start("sess-b", sug, _prefetch_stock, base_version=1)
        workspace_b: dict[str, object] = {}
        conflict = await executor.promote("sess-b", workspace_b, current_version=2)
        assert conflict is None
        assert workspace_b == {}

        # Case C: User rejects in-flight background task -> Immediate Discard & cleanup
        async def _slow_work(overlay: CopyOnWriteOverlay) -> tuple[dict[str, object], int]:
            overlay.write("partial", True)
            await asyncio.sleep(5.0)
            return {"never": True}, 500

        await executor.start("sess-c", sug, _slow_work, base_version=1)
        await asyncio.sleep(0.01)
        discarded = await executor.discard("sess-c")
        assert discarded is True

        m = executor.metrics.to_dict()
        assert m["promoted_count"] == 1
        assert m["discarded_count"] == 2
        assert m["useful_completion_rate"] == 1.0
        assert m["total_time_saved_ms"] > 0

    asyncio.run(_run())
