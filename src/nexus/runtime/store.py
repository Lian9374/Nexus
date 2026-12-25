"""Zustand-style Unified External State Store (BootstrapState vs reactive AppState).

Provides a single authoritative in-memory state container outside UI frameworks:
- get_state(): synchronous snapshot read for tools, runtime, MCP, and services
- set_state(updater): functional immutable update with identity (`is`) fast-path
- subscribe(listener) / subscribe_selector(selector, listener): reactive slice subscriptions
- on_change(new_state, old_state): centralized side-effect handler (persistence, sync, cache clear)
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, TypeVar

S = TypeVar("S")
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class BootstrapState:
    """Process-level foundational state (typically not UI-subscribed)."""

    session_id: str
    cwd: Path
    repo_root: Path
    client_type: str = "web_studio"  # web_studio | cli | automation_worker
    model_override: str | None = None
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_microusd: int = 0


@dataclass(frozen=True, slots=True)
class AppState:
    """Session-level reactive state managed via StateStore & fine-grained selectors."""

    active_agent: str = "auto"
    mounted_skills: tuple[str, ...] = ()
    active_run_id: str | None = None
    permission_mode: str = "approval_required"
    mcp_servers: tuple[str, ...] = ()
    active_tasks: tuple[str, ...] = ()
    pending_proposals_count: int = 0
    notifications: tuple[str, ...] = ()
    lang: str = "zh"
    in_chat: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class StateStore(Generic[T]):
    """Thread-safe Zustand-style external store with identity fast-path and selector subscriptions."""

    def __init__(
        self,
        initial_state: T,
        *,
        on_change: Callable[[T, T], None] | None = None,
    ) -> None:
        self._state: T = initial_state
        self._on_change = on_change
        self._listeners: list[Callable[[], None]] = []
        self._lock = threading.RLock()

    def get_state(self) -> T:
        with self._lock:
            return self._state

    def set_state(self, updater: Callable[[T], T]) -> T:
        with self._lock:
            previous = self._state
            next_state = updater(previous)
            # Identity fast-path (equivalent to JS Object.is reference check)
            if next_state is previous:
                return previous
            self._state = next_state
            listeners_snapshot = list(self._listeners)

        if self._on_change is not None:
            self._on_change(next_state, previous)
        for listener in listeners_snapshot:
            listener()
        return next_state

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def _unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return _unsubscribe

    def subscribe_selector(
        self,
        selector: Callable[[T], S],
        listener: Callable[[S, S], None],
    ) -> Callable[[], None]:
        """Subscribe to a specific state slice; fires only when selected reference changes."""
        last_slice = selector(self.get_state())

        def _check() -> None:
            nonlocal last_slice
            current_slice = selector(self.get_state())
            if current_slice is last_slice:
                return
            prev = last_slice
            last_slice = current_slice
            listener(current_slice, prev)

        return self.subscribe(_check)
