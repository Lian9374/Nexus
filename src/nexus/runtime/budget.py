"""Attempt-level reservation integrated with the existing model and tool budgets."""

from decimal import ROUND_CEILING, Decimal
from time import perf_counter

from nexus.core.budget import BudgetLimit, BudgetUsage
from nexus.core.model import ModelRequest, TokenUsage
from nexus.model.gateway import ModelBudget
from nexus.model.usage import Rates

from .context import RuntimeStop
from .policy import AgentConfig, Reason


def effective_limits(config: AgentConfig, override: BudgetLimit | None) -> BudgetLimit:
    policy = config.budget
    if override is not None:
        policy = BudgetLimit(
            **{
                name: min(getattr(policy, name), getattr(override, name))
                for name in (
                    "model_rounds",
                    "tool_calls",
                    "token_warning",
                    "token_limit",
                    "automatic_seconds",
                    "no_progress_rounds",
                )
            }
        )
    if config.runtime_timeout is not None:
        policy = policy.evolve(
            automatic_seconds=min(config.runtime_timeout, policy.automatic_seconds)
        )
    return policy


class RuntimeBudget(ModelBudget):
    """Charges every gateway attempt, including failed responses with unknown usage."""

    def __init__(self, limit: BudgetLimit, config: AgentConfig, rates: Rates | None) -> None:
        super().__init__(limit)
        self.config = config
        self.rates = rates
        self.started = perf_counter()
        self.turns = 0
        self.tool_calls = 0
        self.estimated_input = 0
        self.charged_tokens = 0
        self.cost = 0
        self.usages: list[TokenUsage] = []
        self._reserved_tokens = 0
        self._reserved_cost: int | None = None
        self.cost_available = rates is not None

    @property
    def remaining(self) -> float:
        return max(0.0, self.limit.automatic_seconds - (perf_counter() - self.started))

    def check_time(self) -> None:
        if self.remaining <= 0:
            raise RuntimeStop(Reason.TIME_BUDGET_EXCEEDED)

    def reserve_tools(self, count: int) -> None:
        self.check_time()
        if self.tool_calls + count > self.limit.tool_calls:
            raise RuntimeStop(Reason.MAX_TOOL_CALLS)
        self.tool_calls += count

    def preflight(self, request: ModelRequest) -> None:
        self.check_time()
        if self.attempts >= self.config.model_attempts:
            raise RuntimeStop(Reason.MAX_MODEL_ATTEMPTS)
        reserve = self.estimated_input + request.max_output_tokens
        if self.charged_tokens + reserve > self.limit.token_limit:
            raise RuntimeStop(Reason.TOKEN_BUDGET_EXCEEDED)
        maximum: int | None = None
        if self.rates is not None:
            rate = max(
                self.rates.input, self.rates.output, self.rates.cache_write, self.rates.cache_read
            )
            maximum = int((Decimal(reserve) * rate).to_integral_value(rounding=ROUND_CEILING))
        cap = self.config.cost_limit_microusd
        if cap is not None and (maximum is None or self.cost + maximum > cap):
            raise RuntimeStop(Reason.COST_BUDGET_EXCEEDED)
        self._reserved_tokens = reserve
        self._reserved_cost = maximum
        self.attempts += 1

    def record(self, usage: TokenUsage | None, *, seconds: float) -> None:
        item = usage or TokenUsage()
        self.usages.append(item)
        self.usage = BudgetUsage(automatic_seconds=0)
        self.charged_tokens += (
            item.total_tokens
            if item.total_tokens is not None
            else max(self._reserved_tokens, (item.input_tokens or 0) + (item.output_tokens or 0))
        )
        if item.cost_microusd is not None:
            self.cost += item.cost_microusd
            self.cost_available = self.cost_available or len(self.usages) == 1
        elif self._reserved_cost is not None:
            self.cost += self._reserved_cost
        else:
            self.cost_available = False

    def check_settlement(self) -> None:
        if self.charged_tokens > self.limit.token_limit:
            raise RuntimeStop(Reason.TOKEN_BUDGET_EXCEEDED)
        cap = self.config.cost_limit_microusd
        if cap is not None and self.cost > cap:
            raise RuntimeStop(Reason.COST_BUDGET_EXCEEDED)
