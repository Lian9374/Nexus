"""Low-cardinality run metrics derived from the shared event and usage contracts."""

from collections.abc import Iterable, Sequence

from nexus.core.events import Event, EventType
from nexus.core.state import RunState
from nexus.core.wire import JsonObject

from .policy import Outcome, Reason, RunResult

_BUDGET_REASONS = frozenset(
    {
        Reason.MAX_MODEL_TURNS,
        Reason.MAX_MODEL_ATTEMPTS,
        Reason.MAX_TOOL_CALLS,
        Reason.MAX_TOOL_ATTEMPTS,
        Reason.TOKEN_BUDGET_EXCEEDED,
        Reason.COST_BUDGET_EXCEEDED,
        Reason.TIME_BUDGET_EXCEEDED,
        Reason.CONTEXT_LIMIT_EXCEEDED,
    }
)
_PAUSED = frozenset({RunState.PAUSED, RunState.WAITING_FOR_APPROVAL, RunState.WAITING_FOR_USER})


def metrics(results: Sequence[RunResult], events: Iterable[Event]) -> JsonObject:
    rows = tuple(events)
    count = len(results)
    completed = sum(row.run.state is RunState.COMPLETED for row in results)
    verified = sum(row.outcome is Outcome.VERIFIED for row in results)
    paused = sum(row.run.state in _PAUSED for row in results)
    budget = sum(row.reason in _BUDGET_REASONS for row in results)
    unknown = sum(bool(row.unresolved) for row in results)
    available_costs = [
        row.estimated_cost_microusd for row in results if row.estimated_cost_microusd is not None
    ]
    usage = [sample for row in results for sample in row.usage]
    return {
        "agent_runs_total": count,
        "agent_run_duration_seconds": [row.duration_seconds for row in results],
        "agent_run_completed_total": completed,
        "agent_run_failed_total": sum(row.run.state is RunState.FAILED for row in results),
        "agent_run_cancelled_total": sum(row.run.state is RunState.CANCELLED for row in results),
        "agent_run_paused_total": paused,
        "agent_verified_task_success_total": verified,
        "agent_iterations_total": sum(row.model_calls for row in results),
        "agent_model_calls_total": sum(row.model_attempts for row in results),
        "agent_tool_calls_total": sum(row.tool_calls for row in results),
        "agent_replanning_total": sum(
            e.type is EventType.RUNTIME_PROGRESS and e.payload.get("replanning") is True
            for e in rows
        ),
        "agent_no_progress_total": sum(row.reason is Reason.NO_PROGRESS for row in results),
        "agent_loop_detected_total": sum(row.reason is Reason.LOOP_DETECTED for row in results),
        "agent_budget_exceeded_total": budget,
        "agent_external_outcome_unknown_total": unknown,
        "agent_reliability_block_total": sum(
            e.type is EventType.RUNTIME_RELIABILITY_BLOCKED for e in rows
        ),
        "agent_input_tokens_known_total": sum(sample.input_tokens or 0 for sample in usage),
        "agent_output_tokens_known_total": sum(sample.output_tokens or 0 for sample in usage),
        "agent_usage_unknown_total": sum(sample.total_tokens is None for sample in usage),
        "agent_estimated_cost_microusd": sum(available_costs)
        if count and len(available_costs) == count
        else None,
        "completion_rate": completed / count if count else None,
        "verified_rate": verified / count if count else None,
        "handoff_or_pause_rate": paused / count if count else None,
        "budget_stop_rate": budget / count if count else None,
        "unknown_effect_rate": unknown / count if count else None,
    }
