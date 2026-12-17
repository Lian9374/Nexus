"""Model calls, trusted dispatch context, and external outcome protocol."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from .errors import ErrorCategory, ErrorInfo, RetryHint, fail
from .wire import Duration, Identifier, JsonObject, RunContext, Seconds, Timestamp, Versioned


class EffectClass(StrEnum):
    READ_ONLY = "read_only"
    WRITE = "write"
    UNKNOWN = "unknown"


class EffectCertainty(StrEnum):
    NONE = "none"
    CONFIRMED = "confirmed"
    UNKNOWN = "unknown"


class ToolStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    DENIED = "denied"
    INVALID_ARGUMENTS = "invalid_arguments"
    UNKNOWN = "unknown"


class ToolDefinition(Versioned):
    name: Identifier
    description: str = Field(min_length=1)
    input_schema: JsonObject
    output_schema: JsonObject | None = None
    tool_version: Identifier
    effect: EffectClass
    permission_ref: Identifier
    timeout_seconds: Seconds
    capabilities: JsonObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def schema_shape(self) -> Self:
        if self.input_schema.get("type") != "object" or not self.description.strip():
            raise fail(ErrorCategory.VALIDATION, "INVALID_TOOL_DEFINITION")
        return self


class ToolCall(Versioned):
    call_id: Identifier
    name: Identifier
    arguments: JsonObject | None = None
    message_id: Identifier
    run_id: Identifier
    complete: bool
    intent_ref: Identifier | None = None

    @model_validator(mode="after")
    def argument_state(self) -> Self:
        if self.complete != (self.arguments is not None):
            raise fail(ErrorCategory.PROTOCOL, "TOOL_ARGUMENT_STATE")
        return self

    def require_complete(self) -> Self:
        if not self.complete:
            raise fail(ErrorCategory.PROTOCOL, "INCOMPLETE_TOOL_CALL")
        return self


class ToolResult(Versioned):
    call_id: Identifier
    execution_id: Identifier
    run_id: Identifier
    status: ToolStatus
    content: JsonObject = Field(default_factory=dict)
    error: ErrorInfo | None = None
    duration_seconds: Duration
    retry: RetryHint = RetryHint.UNKNOWN
    certainty: EffectCertainty
    evidence_ref: Identifier | None = None
    intent_ref: Identifier | None = None
    external_transaction_id: Identifier | None = None
    tool_name: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    tool_version: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def effect_state(self) -> Self:
        if self.status is ToolStatus.UNKNOWN and self.certainty is not EffectCertainty.UNKNOWN:
            raise fail(ErrorCategory.PROTOCOL, "UNKNOWN_EFFECT_REQUIRED")
        if self.status in {ToolStatus.FAILED, ToolStatus.SUCCESS} and (
            self.certainty is EffectCertainty.UNKNOWN
        ):
            raise fail(ErrorCategory.PROTOCOL, "AMBIGUOUS_FINAL_RESULT")
        if self.status in {ToolStatus.DENIED, ToolStatus.INVALID_ARGUMENTS} and (
            self.certainty is not EffectCertainty.NONE
        ):
            raise fail(ErrorCategory.PROTOCOL, "PRE_DISPATCH_EFFECT")
        if self.external_transaction_id and self.certainty is not EffectCertainty.CONFIRMED:
            raise fail(ErrorCategory.PROTOCOL, "UNCONFIRMED_TRANSACTION_ID")
        return self

    @property
    def settled(self) -> bool:
        return self.certainty is not EffectCertainty.UNKNOWN


class CancellationContext(Versioned):
    token_ref: Identifier
    deadline: Timestamp | None = None


class ToolExecutionContext(Versioned):
    actor_ref: Identifier
    tenant_ref: Identifier
    run: RunContext
    call_id: Identifier
    cancellation: CancellationContext
    intent_ref: Identifier | None = None
    execution_ref: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)

    def validate_call(self, call: ToolCall) -> None:
        call.require_complete()
        if (
            call.call_id != self.call_id
            or call.run_id != self.run.run_id
            or (call.intent_ref is not None and call.intent_ref != self.intent_ref)
        ):
            raise fail(ErrorCategory.PROTOCOL, "TOOL_CONTEXT_MISMATCH")
