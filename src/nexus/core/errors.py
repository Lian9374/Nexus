"""Safe error envelopes and categorized structured diagnostics."""

from enum import StrEnum
from typing import Literal

from .wire import Identifier, RunContext, Versioned


class ErrorCategory(StrEnum):
    CONFIGURATION = "configuration"
    PROTOCOL = "protocol"
    VALIDATION = "validation"
    INVALID_TRANSITION = "invalid_transition"
    BUDGET = "budget"
    MODEL = "model"
    TOOL = "tool"
    PERMISSION = "permission"
    TIMEOUT = "timeout"
    CANCELLATION = "cancellation"
    EXTERNAL_OUTCOME_UNKNOWN = "external_outcome_unknown"


class RetryHint(StrEnum):
    UNKNOWN = "unknown"
    POSSIBLE = "possible"
    NEVER = "never"


_ERROR_MESSAGES = {
    ErrorCategory.CONFIGURATION: "Invalid configuration.",
    ErrorCategory.PROTOCOL: "The message did not satisfy the protocol.",
    ErrorCategory.VALIDATION: "Input validation failed.",
    ErrorCategory.INVALID_TRANSITION: "The run cannot make this state transition.",
    ErrorCategory.BUDGET: "Execution budget is exhausted or cannot be verified.",
    ErrorCategory.MODEL: "The model operation did not complete normally.",
    ErrorCategory.TOOL: "The tool operation did not complete normally.",
    ErrorCategory.PERMISSION: "Permission was denied.",
    ErrorCategory.TIMEOUT: "The operation timed out.",
    ErrorCategory.CANCELLATION: "The operation was cancelled.",
    ErrorCategory.EXTERNAL_OUTCOME_UNKNOWN: "The external outcome is unknown.",
}


class ErrorInfo(Versioned):
    category: ErrorCategory
    code: Identifier
    retry: RetryHint = RetryHint.UNKNOWN
    cause_ref: Identifier | None = None
    context: RunContext | None = None
    # Raw exception messages and request material are deliberately not accepted.
    message: str = ""

    def model_post_init(self, context: object) -> None:
        object.__setattr__(self, "message", _ERROR_MESSAGES[self.category])


class NexusError(ValueError):
    def __init__(self, info: ErrorInfo) -> None:
        self.info = info
        super().__init__(f"{info.code}: {info.message}")


def fail(category: ErrorCategory, code: str) -> NexusError:
    return NexusError(ErrorInfo(category=category, code=code))


type LogCategory = Literal[
    "system", "state_change", "protocol_error", "configuration_error", "security_error"
]


class LogRecord(Versioned):
    category: LogCategory
    code: Identifier
    context: RunContext | None = None
    message_id: Identifier | None = None
    tool_call_id: Identifier | None = None
    execution_id: Identifier | None = None
    intent_id: Identifier | None = None
    error: ErrorInfo | None = None
