"""Budget bounds with explicit unknown token consumption."""

from typing import Self

from pydantic import model_validator

from .errors import ErrorCategory, fail
from .model import TokenUsage
from .wire import Count, Duration, PositiveCount, Seconds, Versioned


class BudgetLimit(Versioned):
    model_rounds: PositiveCount = 20
    tool_calls: PositiveCount = 60
    token_warning: PositiveCount = 30_000
    token_limit: PositiveCount = 60_000
    automatic_seconds: Seconds = 120
    no_progress_rounds: PositiveCount = 3

    @model_validator(mode="after")
    def thresholds(self) -> Self:
        if self.token_warning >= self.token_limit:
            raise fail(ErrorCategory.BUDGET, "INVALID_TOKEN_THRESHOLDS")
        return self


class BudgetUsage(Versioned):
    model_rounds: Count = 0
    tool_calls: Count = 0
    known_tokens: Count = 0
    unknown_usage_calls: Count = 0
    automatic_seconds: Duration = 0
    no_progress_rounds: Count = 0

    def record_model_usage(self, usage: TokenUsage) -> Self:
        return self.evolve(
            model_rounds=self.model_rounds + 1,
            known_tokens=self.known_tokens
            + (
                usage.total_tokens
                if usage.total_tokens is not None
                else (usage.input_tokens or 0) + (usage.output_tokens or 0)
            ),
            unknown_usage_calls=self.unknown_usage_calls + int(usage.total_tokens is None),
        )


class BudgetStatus(Versioned):
    model_rounds_left: Count
    tool_calls_left: Count
    tokens_left: Count | None
    automatic_seconds_left: Duration
    no_progress_rounds_left: Count
    warning: bool
    exhausted: bool
    token_usage_indeterminate: bool


def assess_budget(limit: BudgetLimit, usage: BudgetUsage) -> BudgetStatus:
    remaining = (
        max(0, limit.model_rounds - usage.model_rounds),
        max(0, limit.tool_calls - usage.tool_calls),
        max(0, limit.token_limit - usage.known_tokens),
        max(0.0, limit.automatic_seconds - usage.automatic_seconds),
        max(0, limit.no_progress_rounds - usage.no_progress_rounds),
    )
    unknown = usage.unknown_usage_calls > 0
    return BudgetStatus(
        model_rounds_left=remaining[0],
        tool_calls_left=remaining[1],
        tokens_left=None if unknown else remaining[2],
        automatic_seconds_left=remaining[3],
        no_progress_rounds_left=remaining[4],
        warning=usage.known_tokens >= limit.token_warning,
        exhausted=0 in remaining,
        token_usage_indeterminate=unknown,
    )
