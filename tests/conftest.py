from datetime import UTC, datetime

import pytest

from nexus.core.messages import (
    FinishReason,
    Message,
    Role,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from nexus.core.tools import EffectCertainty, ToolCall, ToolResult, ToolStatus
from nexus.core.wire import RunContext, TraceContext


@pytest.fixture
def now():
    return datetime(2026, 12, 16, tzinfo=UTC)


@pytest.fixture
def context():
    return RunContext(
        session_id="session",
        run_id="run",
        trace=TraceContext(trace_id="a" * 32, span_id="b" * 16),
    )


@pytest.fixture
def make_message(now, context):
    def make(role, sequence, *, blocks=None, reason=None, run=None, **fields):
        return Message(
            role=role,
            sequence=sequence,
            message_id=fields.pop("message_id", f"m-{sequence}"),
            session_id=fields.pop("session_id", context.session_id),
            run_id=run or context.run_id,
            created_at=now,
            source="test",
            blocks=(TextBlock(text=""),) if blocks is None else blocks,
            finish_reason=reason,
            **fields,
        )

    return make


@pytest.fixture
def assistant(make_message):
    def make(*calls, run="run", prefix=()):
        return make_message(
            Role.ASSISTANT,
            1,
            run=run,
            reason=FinishReason.TOOL_CALLS,
            blocks=(
                *prefix,
                *(
                    ToolUseBlock(
                        call=ToolCall(
                            call_id=name,
                            name="lookup",
                            arguments={"nested": {"values": [1, None]}},
                            message_id="m-1",
                            run_id=run,
                            complete=True,
                        )
                    )
                    for name in calls
                ),
            ),
        )

    return make


@pytest.fixture
def tool_message(make_message):
    def make(call_id="call", run="run", seq=2, **overrides):
        fields = dict(
            call_id=call_id,
            run_id=run,
            execution_id="execution",
            status=ToolStatus.SUCCESS,
            duration_seconds=1,
            certainty=EffectCertainty.NONE,
        )
        fields.update(overrides)
        return make_message(
            Role.TOOL, seq, run=run, blocks=(ToolResultBlock(result=ToolResult(**fields)),)
        )

    return make
