"""Aggregate content-free execution metrics without high-cardinality metric labels."""

from collections.abc import Sequence

from nexus.core.tools import EffectCertainty

from .journal import ExecutionRecord

_TERMINAL = frozenset(
    {"success", "failed", "cancelled", "timeout", "denied", "invalid_arguments", "unknown"}
)


def metrics(
    records: Sequence[ExecutionRecord], *, active: int = 0, queued: int = 0
) -> dict[str, float]:
    finished = [row for row in records if row.state in _TERMINAL]
    started = [row for row in records if row.state == "starting"]
    outcome = [row for row in finished if row.attempted]
    requests = {(row.tenant, row.session_id, row.run_id, row.call_id) for row in finished}
    return {
        "tool_calls_total": len(requests),
        "tool_execution_attempts_total": len(started),
        "tool_execution_success_total": sum(row.state == "success" for row in outcome),
        "tool_execution_failed_total": sum(row.state == "failed" for row in outcome),
        "tool_permission_denied_total": sum(
            row.code
            in {"TOOL_PERMISSION_DENIED", "TOOL_CONTEXT_UNTRUSTED", "TOOL_APPROVAL_REQUIRED"}
            for row in finished
        ),
        "tool_schema_validation_failed_total": sum(
            row.code in {"TOOL_INPUT_SCHEMA", "TOOL_OUTPUT_SCHEMA"} for row in finished
        ),
        "tool_timeout_total": sum(row.state == "timeout" for row in finished),
        "tool_cancelled_total": sum(row.state == "cancelled" for row in finished),
        "tool_outcome_unknown_total": sum(
            row.certainty is EffectCertainty.UNKNOWN for row in finished
        ),
        "tool_execution_duration_seconds_sum": sum(row.elapsed_seconds for row in outcome),
        "tool_queue_wait_seconds_sum": sum(row.queue_seconds for row in finished),
        "tool_active_executions": active,
        "tool_scheduler_queue_size": queued,
        "tool_result_size_bytes_sum": sum(row.result_bytes for row in finished),
        "tool_result_truncated_total": sum(row.truncated for row in finished),
    }
