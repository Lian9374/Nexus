from datetime import datetime, timedelta
from io import StringIO

import pytest
from pydantic import ValidationError

from nexus.bootstrap import bootstrap
from nexus.bootstrap.memory import InMemoryEventSink
from nexus.config import load_settings
from nexus.core.budget import BudgetLimit, BudgetUsage, assess_budget
from nexus.core.errors import ErrorCategory, ErrorInfo, LogRecord, NexusError
from nexus.core.events import Event, EventType
from nexus.core.messages import Role
from nexus.core.model import TokenUsage
from nexus.core.state import Run, RunState, Session
from nexus.core.wire import TraceContext


@pytest.fixture
def run(now, context):
    return Run(context=context, created_at=now, updated_at=now)


def move(run, state, seconds=1):
    return run.transition(state, reason="test", at=run.updated_at + timedelta(seconds=seconds))


def test_STATE_01_normal_lifecycle(run):
    for phase in (
        RunState.RUNNING,
        RunState.WAITING_FOR_MODEL,
        RunState.RUNNING,
        RunState.WAITING_FOR_TOOL,
        RunState.RUNNING,
        RunState.COMPLETED,
    ):
        run = move(run, phase)
    assert run.state is RunState.COMPLETED
    assert run.automatic_seconds == 5


def test_STATE_02_illegal_transitions(run):
    with pytest.raises(NexusError, match="ILLEGAL_RUN_TRANSITION"):
        move(run, RunState.COMPLETED)
    with pytest.raises(NexusError, match="RUN_TIME_REGRESSION"):
        move(run, RunState.RUNNING, -1)
    with pytest.raises(NexusError, match="RUN_TIME_REGRESSION"):
        run.transition(RunState.RUNNING, reason="test", at=datetime(2000, 1, 1))
    with pytest.raises(ValidationError, match="INVALID_RUN_SNAPSHOT"):
        run.evolve(updated_at=run.created_at - timedelta(seconds=1))
    with pytest.raises(ValidationError, match="RUN_REASON_REQUIRED"):
        run.evolve(state=RunState.RUNNING)


@pytest.mark.parametrize(
    "terminal",
    [
        pytest.param(RunState.COMPLETED, id="STATE-03"),
        pytest.param(RunState.CANCELLED, id="STATE-04"),
        pytest.param(RunState.FAILED, id="STATE-06"),
    ],
)
def test_terminal(run, terminal):
    snapshot = move(move(run, RunState.RUNNING), terminal)
    with pytest.raises(NexusError, match="ILLEGAL_RUN_TRANSITION"):
        move(snapshot, RunState.RUNNING)
    if terminal is RunState.CANCELLED:
        assert move(snapshot, RunState.CANCELLED) is snapshot


def test_STATE_05_and_07_pause_approval_time_and_roundtrip(run):
    for phase, seconds in [
        (RunState.RUNNING, 1),
        (RunState.WAITING_FOR_APPROVAL, 2),
        (RunState.PAUSED, 100),
        (RunState.RUNNING, 100),
    ]:
        run = move(run, phase, seconds)
    assert run.automatic_seconds == 2
    assert Run.from_json(run.model_dump_json()) == run


@pytest.fixture
def event(now, context):
    return Event(
        event_id="event",
        type=EventType.RUN_CREATED,
        timestamp=now,
        source="test",
        session_id=context.session_id,
        run_id=context.run_id,
        correlation_id="request",
        trace=context.trace,
        sequence=0,
        payload={"details": {"secret": "never-log"}},
    )


def test_EVENT_01_02_03_unique_order_and_correlation(event):
    sink = InMemoryEventSink()
    sink.emit(event)
    for changes, code in [
        ({"run_id": "other"}, "DUPLICATE_EVENT_ID"),
        ({"event_id": "two", "sequence": 2}, "EVENT_SEQUENCE_GAP"),
        ({"event_id": "two", "sequence": 1, "session_id": "other"}, "EVENT_RUN_MISMATCH"),
        (
            {"event_id": "two", "sequence": 1, "timestamp": event.timestamp - timedelta(seconds=1)},
            "EVENT_RUN_MISMATCH",
        ),
    ]:
        with pytest.raises(NexusError, match=code):
            sink.emit(event.evolve(**changes))
    second = event.evolve(event_id="two", sequence=1, type=EventType.RUN_COMPLETED)
    sink.emit(second)
    assert sink.for_run(event.run_id) == (event, second)
    assert sink.for_run("other") == ()


def test_EVENT_04_05_trace_wire_and_log(event, context):
    assert Event.from_json(event.model_dump_json()) == event
    assert event.as_log().context == context
    assert "never-log" not in event.as_log().model_dump_json()
    assert event.evolve(type=EventType.RUN_STATE_CHANGED).as_log().category == "state_change"
    with pytest.raises(ValidationError):
        TraceContext(trace_id="0" * 32, span_id="1" * 16)


@pytest.mark.parametrize(
    ("usage", "warning", "exhausted"),
    [
        pytest.param({"model_rounds": 20}, False, True, id="BUDGET-01"),
        pytest.param({"tool_calls": 60}, False, True, id="BUDGET-02"),
        pytest.param({"known_tokens": 30_000}, True, False, id="BUDGET-03"),
        pytest.param({"known_tokens": 60_000}, True, True, id="BUDGET-04"),
        pytest.param({"automatic_seconds": 120}, False, True, id="BUDGET-05"),
        pytest.param({"no_progress_rounds": 3}, False, True, id="BUDGET-NO-PROGRESS"),
    ],
)
def test_budget_limits(usage, warning, exhausted):
    spent = BudgetUsage(**usage)
    result = assess_budget(BudgetLimit(), spent)
    assert (result.warning, result.exhausted) == (warning, exhausted)
    assert BudgetUsage.from_json(spent.model_dump_json()) == spent


def test_BUDGET_06_unknown_usage_does_not_report_remaining_tokens():
    spent = BudgetUsage().record_model_usage(TokenUsage(input_tokens=7))
    assert spent.known_tokens == 7
    result = assess_budget(BudgetLimit(), spent)
    assert result.tokens_left is None
    assert result.token_usage_indeterminate
    assert not result.exhausted
    with pytest.raises(ValidationError, match="INVALID_TOKEN_THRESHOLDS"):
        BudgetLimit(token_warning=60_000)
    with pytest.raises(ValidationError):
        BudgetUsage(tool_calls=-1)


def test_CFG_01_defaults_and_isolation(monkeypatch):
    monkeypatch.setenv("NEXUS_MODEL_ID", "ambient")
    settings = load_settings(environ={}, explicit={"environment": "test"})
    assert settings.model_id == "foundation-fixture"
    assert settings.environment == "test"
    assert settings.budget == BudgetLimit()


def test_CFG_02_explicit_and_environment():
    settings = load_settings(
        environ={
            "NEXUS_LOG_LEVEL": "DEBUG",
            "NEXUS_BUDGET_TOOL_CALLS": "9",
            "NEXUS_BUDGET_MODEL_ROUNDS": "bad-but-overridden",
        },
        explicit={"log_level": "WARNING", "budget": {"model_rounds": 8}},
    )
    assert settings.log_level == "WARNING"
    assert (settings.budget.model_rounds, settings.budget.tool_calls) == (8, 9)


@pytest.mark.parametrize(
    ("environ", "explicit"),
    [
        ({"NEXUS_BUDGET_MODEL_ROUNDS": "invalid"}, {}),
        ({}, {"budget": "bad"}),
        ({"NEXUS_MODEL_TIMEOUT_SECONDS": "nan"}, {}),
        ({}, {"secret_key": "synthetic"}),
    ],
)
def test_CFG_03_invalid_settings(environ, explicit):
    with pytest.raises(NexusError) as error:
        load_settings(environ=environ, explicit=explicit)
    assert error.value.info.category is ErrorCategory.CONFIGURATION


@pytest.mark.parametrize(
    "value",
    [
        "Authorization: Bearer synthetic-secret",
        "API_KEY=synthetic-key",
        "payment_token=synthetic-card",
        "hidden reasoning: sensitive phrase",
        "name, address and personal phone",
    ],
)
def test_SEC_01_safe_errors_and_structured_logs(value, context):
    error = ErrorInfo(
        category=ErrorCategory.PROTOCOL, code="BAD_INPUT", message=value, context=context
    )
    record = LogRecord(category="protocol_error", code="BAD_INPUT", context=context, error=error)
    target = StringIO()
    target.write(record.model_dump_json())
    assert value not in str(NexusError(error))
    assert value not in target.getvalue()
    assert ErrorInfo.from_json(error.model_dump_json()) == error
    with pytest.raises(ValidationError) as details:
        LogRecord.model_validate({"category": "system", "code": "LOG", "raw": value})
    assert value not in str(details.value)


def test_session_store_integrity(now, run, make_message):
    store = bootstrap().sessions
    session = Session(
        session_id="session", tenant_ref="tenant", actor_ref="actor", created_at=now, updated_at=now
    )
    store.save(session)
    assert store.get("other", "session") is None
    active = session.add_run(run)
    updated = active.append(make_message(Role.USER, 1))
    store.save(updated, previous=session)
    assert Session.from_json(updated.model_dump_json()) == updated == store.get("tenant", "session")
    with pytest.raises(NexusError, match="SESSION_WRITE_CONFLICT"):
        store.save(active, previous=session)
    with pytest.raises(NexusError, match="SESSION_HISTORY_REWRITE"):
        store.save(active, previous=updated)
    with pytest.raises(ValidationError, match="SESSION_HISTORY_REFERENCE"):
        session.append(make_message(Role.USER, 1))
    with pytest.raises(NexusError, match="SESSION_RUN_REFERENCE"):
        active.add_run(run.evolve(context=run.context.evolve(session_id="other")))
    with pytest.raises(NexusError, match="SESSION_TIME_REGRESSION"):
        updated.append(make_message(Role.USER, 1).evolve(created_at=now - timedelta(seconds=1)))


def test_log_sink_failure_is_observable_without_external_side_effects(event):
    from nexus.bootstrap.diagnostics import write_log

    class ShortWriter(StringIO):
        def write(self, line):
            return len(line) - 1

    record = event.evolve(
        message_id="message", tool_call_id="call", execution_id="attempt", intent_id="intent"
    ).as_log()
    target = StringIO()
    write_log(target, record)
    assert LogRecord.from_json(target.getvalue()).intent_id == "intent"
    with pytest.raises(OSError, match="Incomplete Nexus log write"):
        write_log(ShortWriter(), record)
