"""Thread-safe process-local reference adapters."""

from threading import Lock

from ..core.errors import ErrorCategory, fail
from ..core.events import Event
from ..core.state import Session


class InMemorySessionStore:
    def __init__(self) -> None:
        self._sessions: dict[tuple[str, str], Session] = {}
        self._lock = Lock()

    def get(self, tenant_ref: str, session_id: str) -> Session | None:
        with self._lock:
            return self._sessions.get((tenant_ref, session_id))

    def save(self, session: Session, *, previous: Session | None = None) -> None:
        key = (session.tenant_ref, session.session_id)
        with self._lock:
            current = self._sessions.get(key)
            if current != previous:
                raise fail(ErrorCategory.PROTOCOL, "SESSION_WRITE_CONFLICT")
            if current is not None and (
                session.actor_ref != current.actor_ref
                or session.created_at != current.created_at
                or session.updated_at < current.updated_at
                or session.messages[: len(current.messages)] != current.messages
                or session.run_refs[: len(current.run_refs)] != current.run_refs
            ):
                raise fail(ErrorCategory.PROTOCOL, "SESSION_HISTORY_REWRITE")
            self._sessions[key] = session


class InMemoryEventSink:
    def __init__(self) -> None:
        self._runs: dict[str, list[Event]] = {}
        self._ids: set[str] = set()
        self._lock = Lock()

    def emit(self, event: Event) -> None:
        with self._lock:
            if event.event_id in self._ids:
                raise fail(ErrorCategory.PROTOCOL, "DUPLICATE_EVENT_ID")
            events = self._runs.get(event.run_id, [])
            if event.sequence != len(events):
                raise fail(ErrorCategory.PROTOCOL, "EVENT_SEQUENCE_GAP")
            if events and (
                events[0].session_id != event.session_id or events[-1].timestamp > event.timestamp
            ):
                raise fail(ErrorCategory.PROTOCOL, "EVENT_RUN_MISMATCH")
            if not events:
                self._runs[event.run_id] = events
            events.append(event)
            self._ids.add(event.event_id)

    def for_run(self, run_id: str) -> tuple[Event, ...]:
        with self._lock:
            return tuple(self._runs.get(run_id, ()))
