"""Normalized model requests, results and usage accounting."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, model_validator

from .errors import ErrorCategory, fail
from .messages import FinishReason, Message, Role, validate_transcript
from .tools import ToolDefinition
from .wire import (
    Count,
    Duration,
    Identifier,
    JsonObject,
    PositiveCount,
    RunContext,
    Seconds,
    Versioned,
)


class Availability(StrEnum):
    KNOWN = "known"
    UNKNOWN = "unknown"


class TokenUsage(Versioned):
    availability: Availability = Availability.UNKNOWN
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    cached_input_tokens: Count | None = None
    total_tokens: Count | None = None
    cost_microusd: Count | None = None
    rate_version: Identifier | None = None

    @model_validator(mode="after")
    def counters(self) -> Self:
        components = (
            self.input_tokens,
            self.output_tokens,
            self.cached_input_tokens,
            self.total_tokens,
        )
        if self.availability is Availability.UNKNOWN:
            if self.total_tokens is not None:
                raise fail(ErrorCategory.PROTOCOL, "UNKNOWN_USAGE_TOTAL")
        elif any(value is None for value in components):
            raise fail(ErrorCategory.PROTOCOL, "INCOMPLETE_USAGE")
        if (
            self.input_tokens is not None
            and self.cached_input_tokens is not None
            and self.cached_input_tokens > self.input_tokens
        ):
            raise fail(ErrorCategory.PROTOCOL, "INVALID_CACHED_USAGE")
        if (
            self.total_tokens is not None
            and self.input_tokens is not None
            and self.output_tokens is not None
            and self.total_tokens != self.input_tokens + self.output_tokens
        ):
            raise fail(ErrorCategory.PROTOCOL, "INVALID_TOTAL_USAGE")
        if (self.cost_microusd is None) != (self.rate_version is None):
            raise fail(ErrorCategory.PROTOCOL, "MISSING_COST_PROVENANCE")
        return self


class ToolChoice(StrEnum):
    AUTO = "auto"
    NONE = "none"
    REQUIRED = "required"


class ModelRequest(Versioned):
    model_id: Identifier
    messages: tuple[Message, ...] = Field(min_length=1)
    tools: tuple[ToolDefinition, ...] = ()
    tool_choice: ToolChoice = ToolChoice.AUTO
    temperature: Annotated[float, Field(ge=0, le=2, allow_inf_nan=False)] | None = None
    max_output_tokens: PositiveCount
    timeout_seconds: Seconds
    context: RunContext
    request_id: Identifier

    @model_validator(mode="after")
    def history(self) -> Self:
        validate_transcript(self.messages)
        if self.messages[0].session_id != self.context.session_id:
            raise fail(ErrorCategory.PROTOCOL, "REQUEST_SESSION_MISMATCH")
        if len({tool.name for tool in self.tools}) != len(self.tools) or (
            self.tool_choice is ToolChoice.REQUIRED and not self.tools
        ):
            raise fail(ErrorCategory.PROTOCOL, "REQUEST_TOOL_CHOICE")
        return self


class ModelResponse(Versioned):
    message: Message
    finish_reason: FinishReason
    usage: TokenUsage = Field(default_factory=TokenUsage)
    provider_request_id: Identifier | None = None
    metadata: JsonObject = Field(default_factory=dict)
    model_id: Identifier
    duration_seconds: Duration

    @model_validator(mode="after")
    def response_message(self) -> Self:
        if (
            self.message.role is not Role.ASSISTANT
            or self.message.finish_reason != self.finish_reason
        ):
            raise fail(ErrorCategory.PROTOCOL, "RESPONSE_FINISH_MISMATCH")
        return self
