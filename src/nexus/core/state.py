"""Immutable snapshots of a run and its containing session."""

from datetime import datetime
from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from .errors import ErrorCategory, fail
from .messages import Message, validate_transcript
from .wire import Duration, Identifier, JsonObject, RunContext, Timestamp, Versioned


class RunState(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    WAITING_FOR_MODEL = "waiting_for_model"
    WAITING_FOR_TOOL = "waiting_for_tool"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    WAITING_FOR_USER = "waiting_for_user"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = frozenset({RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED})
_AUTOMATIC = frozenset({RunState.RUNNING, RunState.WAITING_FOR_MODEL, RunState.WAITING_FOR_TOOL})
_ABORT = {RunState.FAILED, RunState.CANCELLED}
_TRANSITIONS = {
    RunState.CREATED: {RunState.RUNNING, *_ABORT},
    RunState.RUNNING: {
        RunState.WAITING_FOR_MODEL,
        RunState.WAITING_FOR_TOOL,
        RunState.WAITING_FOR_APPROVAL,
        RunState.WAITING_FOR_USER,
        RunState.PAUSED,
        RunState.COMPLETED,
        *_ABORT,
    },
    RunState.WAITING_FOR_MODEL: {RunState.RUNNING, RunState.PAUSED, *_ABORT},
    RunState.WAITING_FOR_TOOL: {RunState.RUNNING, RunState.PAUSED, *_ABORT},
    RunState.WAITING_FOR_APPROVAL: {RunState.RUNNING, RunState.PAUSED, *_ABORT},
    RunState.WAITING_FOR_USER: {RunState.RUNNING, RunState.PAUSED, *_ABORT},
    RunState.PAUSED: {RunState.RUNNING, *_ABORT},
}


class Run(Versioned):
    context: RunContext
    created_at: Timestamp
    updated_at: Timestamp
    state: RunState = RunState.CREATED
    reason: Identifier | None = None
    automatic_seconds: Duration = 0
    resumed_from_run_id: Identifier | None = None

    @model_validator(mode="after")
    def snapshot(self) -> Self:
        if self.updated_at < self.created_at or self.resumed_from_run_id == self.context.run_id:
            raise fail(ErrorCategory.VALIDATION, "INVALID_RUN_SNAPSHOT")
        if self.state is not RunState.CREATED and self.reason is None:
            raise fail(ErrorCategory.VALIDATION, "RUN_REASON_REQUIRED")
        return self

    def transition(self, state: RunState, *, reason: str, at: datetime) -> Self:
        if self.state is RunState.CANCELLED and state is RunState.CANCELLED:
            return self
        if state not in _TRANSITIONS.get(self.state, set()):
            raise fail(ErrorCategory.INVALID_TRANSITION, "ILLEGAL_RUN_TRANSITION")
        if at.utcoffset() is None or at < self.updated_at:
            raise fail(ErrorCategory.VALIDATION, "RUN_TIME_REGRESSION")
        elapsed = (at - self.updated_at).total_seconds() if self.state in _AUTOMATIC else 0
        return self.evolve(
            state=state,
            reason=reason,
            updated_at=at,
            automatic_seconds=self.automatic_seconds + elapsed,
        )


class Session(Versioned):
    session_id: Identifier
    actor_ref: Identifier
    tenant_ref: Identifier
    created_at: Timestamp
    updated_at: Timestamp
    messages: tuple[Message, ...] = ()
    run_refs: tuple[Identifier, ...] = ()
    metadata: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def history(self) -> Self:
        if self.updated_at < self.created_at or len(set(self.run_refs)) != len(self.run_refs):
            raise fail(ErrorCategory.VALIDATION, "INVALID_SESSION_SNAPSHOT")
        if any(
            message.session_id != self.session_id
            or message.run_id not in self.run_refs
            or not self.created_at <= message.created_at <= self.updated_at
            for message in self.messages
        ):
            raise fail(ErrorCategory.PROTOCOL, "SESSION_HISTORY_REFERENCE")
        validate_transcript(self.messages)
        return self

    def add_run(self, run: Run) -> Self:
        if run.context.session_id != self.session_id or run.created_at < self.updated_at:
            raise fail(ErrorCategory.PROTOCOL, "SESSION_RUN_REFERENCE")
        return self.evolve(run_refs=(*self.run_refs, run.context.run_id), updated_at=run.created_at)

    def append(self, message: Message) -> Self:
        if message.created_at < self.updated_at:
            raise fail(ErrorCategory.PROTOCOL, "SESSION_TIME_REGRESSION")
        return self.evolve(messages=(*self.messages, message), updated_at=message.created_at)
