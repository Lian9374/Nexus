"""Composition root and process-local default adapters."""

from dataclasses import dataclass

from ..config import Settings, load_settings
from ..contracts import EventSink, ModelProvider, SessionStore, ToolDispatcher
from .memory import InMemoryEventSink, InMemorySessionStore


@dataclass(frozen=True, slots=True)
class RuntimeDependencies:
    settings: Settings
    sessions: SessionStore
    events: EventSink
    provider: ModelProvider | None
    dispatcher: ToolDispatcher | None


def bootstrap(
    *,
    settings: Settings | None = None,
    sessions: SessionStore | None = None,
    events: EventSink | None = None,
    provider: ModelProvider | None = None,
    dispatcher: ToolDispatcher | None = None,
) -> RuntimeDependencies:
    return RuntimeDependencies(
        settings=load_settings() if settings is None else settings,
        sessions=InMemorySessionStore() if sessions is None else sessions,
        events=InMemoryEventSink() if events is None else events,
        provider=provider,
        dispatcher=dispatcher,
    )
