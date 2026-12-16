"""Dependency inversion boundary for later runtime and adapters."""

from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Protocol

from .core.budget import BudgetLimit, BudgetStatus, BudgetUsage
from .core.events import Event
from .core.messages import Message
from .core.model import ModelRequest, ModelResponse
from .core.state import Run, Session
from .core.stream import StreamEvent
from .core.tools import ToolCall, ToolDefinition, ToolExecutionContext, ToolResult


class ModelProvider(Protocol):
    async def complete(self, request: ModelRequest) -> ModelResponse: ...
    def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]: ...


class ContextBuilder(Protocol):
    def build(self, session: Session, run: Run) -> tuple[Message, ...]: ...


class ToolRegistry(Protocol):
    def definitions(self) -> tuple[ToolDefinition, ...]: ...


class ToolDispatcher(Protocol):
    async def dispatch(self, call: ToolCall, context: ToolExecutionContext) -> ToolResult: ...


class SessionStore(Protocol):
    def get(self, tenant_ref: str, session_id: str) -> Session | None: ...
    def save(self, session: Session, *, previous: Session | None = None) -> None: ...


class EventSink(Protocol):
    def emit(self, event: Event) -> None: ...
    def for_run(self, run_id: str) -> tuple[Event, ...]: ...


class PermissionDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class PermissionChecker(Protocol):
    async def check(
        self, tool: ToolDefinition, context: ToolExecutionContext
    ) -> PermissionDecision: ...


class BudgetController(Protocol):
    def assess(self, limit: BudgetLimit, usage: BudgetUsage) -> BudgetStatus: ...


class CompletionVerifier(Protocol):
    async def verify(self, session: Session, run: Run) -> bool: ...
