"""Run configuration and deterministic runtime policies."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from nexus.core.budget import BudgetLimit
from nexus.core.messages import Message, TextBlock
from nexus.core.model import TokenUsage
from nexus.core.state import Run, Session
from nexus.core.tools import EffectCertainty, EffectClass, ToolResult
from nexus.core.wire import JsonObject, RunContext
from nexus.tools.permissions import RunGrant
from nexus.tools.schema import Schema, ShapeLimits
from nexus.tools.types import ToolFault


class Reason(StrEnum):
    TASK_COMPLETED = "task_completed"
    MODEL_FINAL_RESPONSE = "model_final_response"
    USER_CANCELLED = "user_cancelled"
    USER_INPUT_REQUIRED = "user_input_required"
    APPROVAL_REQUIRED = "approval_required"
    MAX_MODEL_TURNS = "max_model_turns"
    MAX_MODEL_ATTEMPTS = "max_model_attempts"
    MAX_TOOL_CALLS = "max_tool_calls"
    MAX_TOOL_ATTEMPTS = "max_tool_attempts"
    TOKEN_BUDGET_EXCEEDED = "token_budget_exceeded"
    COST_BUDGET_EXCEEDED = "cost_budget_exceeded"
    TIME_BUDGET_EXCEEDED = "time_budget_exceeded"
    CONTEXT_LIMIT_EXCEEDED = "context_limit_exceeded"
    NO_PROGRESS = "no_progress"
    LOOP_DETECTED = "loop_detected"
    MODEL_FAILURE = "model_failure"
    TOOL_FAILURE = "tool_failure"
    POLICY_DENIED = "policy_denied"
    EXTERNAL_OUTCOME_UNKNOWN = "external_outcome_unknown"
    INTERNAL_ERROR = "internal_error"


class Outcome(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    FAILED = "failed"
    CANCELLED = "cancelled"
    WAITING = "waiting"
    EXTERNAL_OUTCOME_UNKNOWN = "external_outcome_unknown"


class Decision(StrEnum):
    COMPLETE = "complete"
    CONTINUE = "continue"
    PAUSE = "pause"
    FAIL = "fail"
    HANDOFF = "handoff"
    UNVERIFIED = "unverified"


@dataclass(frozen=True, slots=True)
class Completion:
    decision: Decision
    reason: Reason
    evidence_refs: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    human_action: str | None = None

    @property
    def can_continue(self) -> bool:
        return self.decision is Decision.CONTINUE


class Verifier(Protocol):
    def evaluate(
        self, session: Session, run: Run, message: Message, results: tuple[ToolResult, ...]
    ) -> Completion: ...


class GeneralVerifier:
    def evaluate(
        self, session: Session, run: Run, message: Message, results: tuple[ToolResult, ...]
    ) -> Completion:
        return Completion(Decision.UNVERIFIED, Reason.MODEL_FINAL_RESPONSE)


class StructuredVerifier:
    def __init__(self, schema: JsonObject) -> None:
        self._limits = ShapeLimits()
        self._schema = Schema(schema, self._limits)

    def evaluate(
        self, session: Session, run: Run, message: Message, results: tuple[ToolResult, ...]
    ) -> Completion:
        try:
            value = json.loads("".join(b.text for b in message.blocks if isinstance(b, TextBlock)))
            self._limits.inspect(value)
            self._schema.validate(value, output=True)
        except (ValueError, ToolFault):
            return Completion(
                Decision.CONTINUE, Reason.USER_INPUT_REQUIRED, missing=("structured_output",)
            )
        return Completion(Decision.COMPLETE, Reason.TASK_COMPLETED, (message.message_id,))


@dataclass(frozen=True, slots=True)
class EvidenceVerifier:
    check: Callable[[tuple[ToolResult, ...]], tuple[str, ...]]
    missing: tuple[str, ...] = ("independent_evidence",)

    def evaluate(
        self, session: Session, run: Run, message: Message, results: tuple[ToolResult, ...]
    ) -> Completion:
        refs = self.check(results)
        if refs:
            return Completion(Decision.COMPLETE, Reason.TASK_COMPLETED, refs)
        return Completion(Decision.CONTINUE, Reason.USER_INPUT_REQUIRED, missing=self.missing)


@dataclass(frozen=True, slots=True)
class AgentConfig:
    agent_id: str
    model_id: str
    allowed_tools: frozenset[str] = frozenset()
    name: str = "Nexus"
    prompt_version: str = "0.1"
    domain_prompt: str | None = None
    budget: BudgetLimit = field(default_factory=BudgetLimit)
    model_attempts: int = 24
    tool_attempts: int = 60
    context_tokens: int = 16_000
    context_messages: int = 100
    tool_definition_bytes: int = 32_768
    output_tokens: int = 256
    max_escalated_output_tokens: int = 4096
    max_output_escalations: int = 1
    max_output_continuations: int = 2
    fallback_models: tuple[str, ...] = ()
    parallel_tools: int = 4
    repeated_calls: int = 3
    cost_limit_microusd: int | None = None
    runtime_timeout: float | None = None
    request_timeout: float | None = None

    def __post_init__(self) -> None:
        from math import isfinite

        values = (
            self.model_attempts,
            self.tool_attempts,
            self.context_tokens,
            self.context_messages,
            self.tool_definition_bytes,
            self.output_tokens,
            self.parallel_tools,
            self.repeated_calls,
        )
        if not self.agent_id or not self.model_id or any(v < 1 for v in values):
            raise ValueError("Positive runtime limits and identifiers are required")
        if self.cost_limit_microusd is not None and self.cost_limit_microusd < 1:
            raise ValueError("Cost cap must be positive")
        if self.runtime_timeout is not None and (
            not isfinite(self.runtime_timeout) or self.runtime_timeout <= 0
        ):
            raise ValueError("Runtime timeout must be finite and positive")
        if self.request_timeout is not None and (
            not isfinite(self.request_timeout) or self.request_timeout <= 0
        ):
            raise ValueError("Request timeout must be finite and positive")


@dataclass(frozen=True, slots=True)
class TrustedActor:
    actor: str
    tenant: str
    tools: frozenset[str] = frozenset()
    namespaces: frozenset[str] = frozenset({"builtin"})
    domains: frozenset[str] = frozenset()
    roles: frozenset[str] = frozenset()
    approved: frozenset[str] = frozenset()
    denied: frozenset[str] = frozenset()
    effects: frozenset[EffectClass] = frozenset({EffectClass.READ_ONLY})

    def grant(self, context: RunContext, config: AgentConfig) -> RunGrant:
        return RunGrant(
            context,
            self.actor,
            self.tenant,
            self.tools & config.allowed_tools,
            deny=self.denied,
            domains=self.domains,
            roles=self.roles,
            namespaces=self.namespaces,
            approvals=self.approved,
            allow_effects=self.effects,
        )


@dataclass(frozen=True, slots=True)
class RunRequest:
    context: RunContext
    agent_id: str
    user_input: str
    actor: TrustedActor
    metadata: JsonObject = field(default_factory=dict)
    budget_override: BudgetLimit | None = None
    trusted_intent_ref: str | None = None


@dataclass(frozen=True, slots=True)
class RunResult:
    run: Run
    outcome: Outcome
    reason: Reason
    final_message: Message | None
    model_calls: int
    model_attempts: int
    tool_calls: int
    execution_attempts: int
    usage: tuple[TokenUsage, ...]
    estimated_tokens: int
    estimated_cost_microusd: int | None
    duration_seconds: float
    unresolved: tuple[ToolResult, ...]
    completion: Completion
    error_code: str | None = None


def unresolved(results: tuple[ToolResult, ...]) -> tuple[ToolResult, ...]:
    return tuple(result for result in results if result.certainty is EffectCertainty.UNKNOWN)
