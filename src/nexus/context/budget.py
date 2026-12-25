"""Token budget management and conservative token estimation (P4.1.02)."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from nexus.core.messages import Message
from nexus.core.tools import ToolDefinition
from nexus.core.wire import JsonValue
from nexus.tools.schema import encode


class TokenUsageSource(StrEnum):
    PROVIDER_ACTUAL = "PROVIDER_ACTUAL"
    LOCAL_ESTIMATE = "LOCAL_ESTIMATE"
    CONSERVATIVE = "CONSERVATIVE"
    UNKNOWN = "UNKNOWN"


class CompactionTrigger(StrEnum):
    NONE = "NONE"
    SOFT_THRESHOLD = "SOFT_THRESHOLD"
    HARD_THRESHOLD = "HARD_THRESHOLD"
    MANUAL = "MANUAL"
    REACTIVE_OVERFLOW = "REACTIVE_OVERFLOW"


@dataclass(frozen=True, slots=True)
class TokenCount:
    tokens: int | None
    source: TokenUsageSource

    @property
    def conservative_value(self) -> int:
        # Never treat unknown token usage as 0!
        if self.tokens is None:
            return 1
        return max(1, self.tokens)


class TokenCounter(Protocol):
    def count_text(self, text: str) -> TokenCount: ...
    def count_request(
        self, messages: tuple[Message, ...], tools: tuple[ToolDefinition, ...]
    ) -> TokenCount: ...


class ConservativeTokenCounter:
    """Deterministic UTF-8 byte-based conservative token estimator."""

    def count_text(self, text: str) -> TokenCount:
        raw_bytes = len(text.encode("utf8"))
        return TokenCount(max(1, raw_bytes), TokenUsageSource.CONSERVATIVE)

    def count_request(
        self, messages: tuple[Message, ...], tools: tuple[ToolDefinition, ...]
    ) -> TokenCount:
        fields: list[JsonValue] = [
            block.model_dump(mode="json") for msg in messages for block in msg.blocks
        ]
        fields.extend(tool.model_dump(mode="json") for tool in tools)
        total = len(encode(fields)) + 12 * len(messages) + 12 * len(tools)
        return TokenCount(max(1, total), TokenUsageSource.CONSERVATIVE)


@dataclass(frozen=True, slots=True)
class ContextBudgetConfig:
    auto_compaction: bool = True
    soft_threshold_ratio: float = 0.75
    hard_threshold_ratio: float = 0.90
    output_reserve_tokens: int = 4096
    max_compaction_attempts: int = 2
    max_reactive_attempts: int = 2
    compaction_budget_tokens: int = 4096
    memory_budget_tokens: int = 1500
    max_tool_result_chars: int = 1200


@dataclass(frozen=True, slots=True)
class BudgetSnapshot:
    context_window_limit: int
    output_reserve: int
    context_input_budget: int
    estimated_input: int
    soft_limit: int
    hard_limit: int
    trigger: CompactionTrigger
    exceeds_hard: bool
    usage_source: TokenUsageSource


class TokenBudgetManager:
    def __init__(
        self,
        config: ContextBudgetConfig | None = None,
        counter: TokenCounter | None = None,
    ) -> None:
        self.config = config or ContextBudgetConfig()
        self.counter: TokenCounter = counter or ConservativeTokenCounter()

    def assess(
        self,
        messages: tuple[Message, ...],
        tools: tuple[ToolDefinition, ...],
        *,
        context_window_limit: int,
        output_reserve: int,
    ) -> BudgetSnapshot:
        reserve = max(1, min(output_reserve, max(1, context_window_limit // 2)))
        input_budget = max(1, context_window_limit - reserve)
        counted = self.counter.count_request(messages, tools)
        est = counted.conservative_value
        soft = max(1, int(input_budget * self.config.soft_threshold_ratio))
        hard = max(soft, int(input_budget * self.config.hard_threshold_ratio))
        if est > input_budget or est >= hard:
            trigger = CompactionTrigger.HARD_THRESHOLD
        elif est >= soft:
            trigger = CompactionTrigger.SOFT_THRESHOLD
        else:
            trigger = CompactionTrigger.NONE
        return BudgetSnapshot(
            context_window_limit=context_window_limit,
            output_reserve=reserve,
            context_input_budget=input_budget,
            estimated_input=est,
            soft_limit=soft,
            hard_limit=hard,
            trigger=trigger,
            exceeds_hard=est > input_budget,
            usage_source=counted.source,
        )
