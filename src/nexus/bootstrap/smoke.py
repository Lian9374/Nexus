"""Deterministic P1.1 protocol smoke, with synthetic messages and effects."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..config import load_settings
from ..core.budget import BudgetUsage, assess_budget
from ..core.events import Event, EventType
from ..core.messages import (
    FinishReason,
    Message,
    Role,
    TextBlock,
    ToolResultBlock,
    validate_transcript,
)
from ..core.model import Availability, ModelRequest, ModelResponse, TokenUsage
from ..core.state import Run, RunState, Session
from ..core.stream import (
    MessageComplete,
    MessageStart,
    StreamAssembler,
    StreamEvent,
    StreamPayload,
    TextDelta,
    ToolArgumentsDelta,
    ToolCallComplete,
    ToolCallStart,
    UsageUpdate,
)
from ..core.tools import EffectCertainty, EffectClass, ToolDefinition, ToolResult, ToolStatus
from ..core.wire import JsonObject, RunContext, TraceContext
from . import bootstrap


def run_smoke(output: Path) -> Run:
    settings = load_settings(environ={}, explicit={"environment": "test"})
    deps = bootstrap(settings=settings)
    now = datetime(2026, 12, 16, tzinfo=UTC)
    trace = TraceContext(trace_id="a" * 32, span_id="b" * 16)
    context = RunContext(session_id="session-fixture", run_id="run-fixture", trace=trace)
    run = Run(context=context, created_at=now, updated_at=now)
    session = Session(
        session_id=context.session_id,
        actor_ref="actor-fixture",
        tenant_ref="tenant-fixture",
        created_at=now,
        updated_at=now,
    )
    deps.sessions.save(session)
    with_run = session.add_run(run)
    deps.sessions.save(with_run, previous=session)
    session = with_run

    def emit(kind: EventType, payload: JsonObject, *, message_id: str | None = None) -> None:
        seq = len(deps.events.for_run(context.run_id))
        deps.events.emit(
            Event(
                event_id=f"event-{seq:02d}",
                type=kind,
                timestamp=now + timedelta(seconds=seq),
                source="foundation-smoke",
                session_id=context.session_id,
                run_id=context.run_id,
                correlation_id="request-fixture",
                trace=trace,
                sequence=seq,
                message_id=message_id,
                payload=payload,
            )
        )

    def transition(target: RunState, reason: str) -> None:
        nonlocal run
        prior = run.state
        run = run.transition(target, reason=reason, at=run.updated_at + timedelta(seconds=1))
        kind = (
            EventType.RUN_COMPLETED if target is RunState.COMPLETED else EventType.RUN_STATE_CHANGED
        )
        emit(kind, {"from": prior.value, "to": target.value, "reason": reason})

    def append(message: Message) -> None:
        nonlocal session
        updated = session.append(message)
        deps.sessions.save(updated, previous=session)
        session = updated
        emit(
            EventType.MESSAGE_APPENDED,
            {"role": message.role.value},
            message_id=message.message_id,
        )

    emit(EventType.RUN_CREATED, {"state": run.state.value})
    transition(RunState.RUNNING, "started")
    append(
        Message(
            role=Role.USER,
            message_id="message-0",
            sequence=0,
            session_id=context.session_id,
            run_id=context.run_id,
            source="fixture",
            created_at=now,
            blocks=(TextBlock(text="Check a synthetic record."),),
        )
    )
    request = ModelRequest(
        request_id="request-fixture",
        model_id=settings.model_id,
        context=context,
        messages=session.messages,
        max_output_tokens=settings.max_output_tokens,
        timeout_seconds=settings.model_timeout_seconds,
        tools=(
            ToolDefinition(
                name="lookup",
                description="Read a synthetic record",
                input_schema={"type": "object"},
                tool_version="1",
                effect=EffectClass.READ_ONLY,
                permission_ref="fixture-read",
                timeout_seconds=5,
            ),
        ),
    )

    transition(RunState.WAITING_FOR_MODEL, "request_prepared")
    usage = TokenUsage(
        availability=Availability.KNOWN,
        input_tokens=11,
        cached_input_tokens=2,
        output_tokens=5,
        total_tokens=16,
    )
    payloads: tuple[StreamPayload, ...] = (
        MessageStart(context=context, message_sequence=1, timestamp=now, source="fixture"),
        TextDelta(index=0, text="Checking."),
        ToolCallStart(index=1, call_id="call-1", name="lookup"),
        ToolArgumentsDelta(index=1, call_id="call-1", fragment='{"record":'),
        ToolArgumentsDelta(index=1, call_id="call-1", fragment='"synthetic"}'),
        ToolCallComplete(index=1, call_id="call-1"),
        UsageUpdate(usage=usage),
        MessageComplete(reason=FinishReason.TOOL_CALLS),
    )
    events = tuple(
        StreamEvent(
            request_id=request.request_id, message_id="message-1", sequence=index, payload=payload
        )
        for index, payload in enumerate(payloads)
    )
    assembly = StreamAssembler()
    message = None
    for event in events:
        message = assembly.push(StreamEvent.from_json(event.model_dump_json()))
    if message is None:
        raise RuntimeError("Fixture did not finish")
    response = ModelResponse(
        message=message,
        finish_reason=FinishReason.TOOL_CALLS,
        model_id=request.model_id,
        usage=assembly.usage,
        duration_seconds=1,
    )
    append(response.message)
    transition(RunState.RUNNING, "response_received")
    transition(RunState.WAITING_FOR_TOOL, "fixture_result_expected")
    call = response.message.tool_calls[0].require_complete()
    result = ToolResult(
        call_id=call.call_id,
        execution_id="attempt-1",
        run_id=context.run_id,
        status=ToolStatus.SUCCESS,
        duration_seconds=1,
        certainty=EffectCertainty.NONE,
        content={"found": True},
    )
    append(
        Message(
            role=Role.TOOL,
            message_id="message-2",
            sequence=2,
            session_id=context.session_id,
            run_id=context.run_id,
            source="fixture",
            created_at=now,
            blocks=(ToolResultBlock(result=result),),
        )
    )
    validate_transcript(session.messages, complete_run=context.run_id)
    transition(RunState.RUNNING, "fixture_result_received")
    transition(RunState.COMPLETED, "fixture_verified")
    spent = BudgetUsage(tool_calls=1, automatic_seconds=run.automatic_seconds).record_model_usage(
        usage
    )
    status = assess_budget(settings.budget, spent)
    if status.exhausted or status.token_usage_indeterminate:
        raise RuntimeError("Fixture exceeded its budget")
    emit(EventType.BUDGET_UPDATED, status.model_dump(mode="json"))

    output.mkdir(parents=True, exist_ok=True)
    (output / "P1_1_SMOKE_TRACE.jsonl").write_text(
        "".join(event.model_dump_json() + "\n" for event in deps.events.for_run(context.run_id)),
        encoding="utf-8",
        newline="\n",
    )
    (output / "P1_1_STREAM_FIXTURE.jsonl").write_text(
        "".join(event.model_dump_json() + "\n" for event in events),
        encoding="utf-8",
        newline="\n",
    )
    (output / "P1_1_MESSAGES.json").write_text(
        json.dumps(
            {
                "request": request.model_dump(mode="json"),
                "response": response.model_dump(mode="json"),
                "messages": [item.model_dump(mode="json") for item in session.messages],
                "run": run.model_dump(mode="json"),
                "budget": status.model_dump(mode="json"),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run = run_smoke(args.output)
    print(f"Foundation smoke: {run.context.run_id} {run.state.value}")


if __name__ == "__main__":
    main()
