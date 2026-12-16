"""Boundary tests for budget settlement, prompt versioning and run metrics."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from nexus.core.budget import BudgetLimit
from nexus.core.events import EventType
from nexus.core.messages import Message, Role, TextBlock
from nexus.core.model import Availability, ModelRequest, TokenUsage
from nexus.core.wire import RunContext
from nexus.model.usage import Rates
from nexus.runtime.budget import RuntimeBudget, effective_limits
from nexus.runtime.context import PromptRegistry, RuntimeStop
from nexus.runtime.demo import FixtureModel, gateway_for, request_for, setup, text_reply
from nexus.runtime.metrics import metrics
from nexus.runtime.policy import AgentConfig, Reason
from nexus.runtime.progress import Progress


def model_request():
    context = RunContext(session_id="session", run_id="run")
    user = Message(
        role=Role.USER,
        message_id="user",
        sequence=1,
        session_id="session",
        run_id="run",
        source="fixture",
        created_at=datetime.now(UTC),
        blocks=(TextBlock(text="fixture"),),
    )
    return ModelRequest(
        context=context,
        request_id="req",
        model_id="fixture",
        messages=(user,),
        max_output_tokens=10,
        timeout_seconds=5,
    )


def test_cost_preflight_and_conservative_unknown_settlement():
    config = AgentConfig("demo", "fixture", cost_limit_microusd=25)
    rates = Rates("fixture-price", Decimal(1), Decimal(2), Decimal(".2"), Decimal(1))
    budget = RuntimeBudget(config.budget, config, rates)
    budget.estimated_input = 2
    request = model_request()
    budget.preflight(request)
    budget.record(None, seconds=0.02)
    assert budget.cost == 24 and budget.charged_tokens == 12
    with pytest.raises(RuntimeStop) as blocked:
        budget.preflight(request)
    assert blocked.value.reason is Reason.COST_BUDGET_EXCEEDED
    assert budget.attempts == 1


def test_provider_usage_can_make_the_settled_estimate_exceed_the_cap():
    config = AgentConfig("demo", "fixture", cost_limit_microusd=20)
    rates = Rates("fixture-price", Decimal(1), Decimal(1), Decimal(".2"), Decimal(1))
    budget = RuntimeBudget(config.budget, config, rates)
    budget.preflight(model_request())
    budget.record(
        TokenUsage(
            availability=Availability.KNOWN,
            input_tokens=30,
            output_tokens=3,
            cached_input_tokens=0,
            total_tokens=33,
            cost_microusd=33,
            rate_version="fixture-price",
        ),
        seconds=0.02,
    )
    with pytest.raises(RuntimeStop) as blocked:
        budget.check_settlement()
    assert blocked.value.reason is Reason.COST_BUDGET_EXCEEDED
    assert budget.charged_tokens == 33


def test_request_budget_can_only_shrink_the_trusted_budget():
    config = AgentConfig("demo", "fixture", budget=BudgetLimit(model_rounds=3, tool_calls=5))
    supplied = BudgetLimit(model_rounds=12, tool_calls=2, automatic_seconds=2)
    result = effective_limits(config, supplied)
    assert result.model_rounds == 3 and result.tool_calls == 2 and result.automatic_seconds == 2


def test_prompt_registry_keeps_versions_and_rejects_overwrites():
    registry = PromptRegistry()
    config = AgentConfig("demo", "fixture")
    core = registry.render(config)
    registry.register_domain("sample-0.1", "Read the synthetic fixture.")
    assert registry.render(replace(config, domain_prompt="sample-0.1")).startswith(core)
    with pytest.raises(ValueError):
        registry.register_domain("sample-0.1", "different")
    with pytest.raises(KeyError):
        registry.render(replace(config, domain_prompt="absent"))


def test_metrics_keep_completion_and_verification_separate():
    async def run():
        runtime, _, events, _ = setup(
            gateway_for(FixtureModel(lambda _: text_reply("ok"))),
            AgentConfig("demo", "fixture", budget=BudgetLimit(token_warning=1)),
        )
        result = await runtime.run(request_for(frozenset()))
        trace = events.for_run(result.run.context.run_id)
        aggregate = metrics((result,), trace)
        usage = next(row for row in trace if row.type is EventType.RUNTIME_MODEL_COMPLETED)
        assert usage.payload["token_warning"] is True
        assert aggregate["agent_run_completed_total"] == 1
        assert aggregate["agent_verified_task_success_total"] == 0
        assert aggregate["agent_usage_unknown_total"] == 1
        assert aggregate["agent_estimated_cost_microusd"] is None
        assert metrics((), ())["completion_rate"] is None

    asyncio.run(run())


def test_no_evidence_stagnation_triggers_a_distinct_stop():
    progress = Progress(no_progress_limit=2, repeat_limit=3)
    assert progress.observe((), ()) is None
    assert progress.observe((), ()) is Reason.NO_PROGRESS
