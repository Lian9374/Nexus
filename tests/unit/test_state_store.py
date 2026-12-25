"""Unit tests for Zustand-style StateStore (BootstrapState vs reactive AppState)."""

from dataclasses import replace
from pathlib import Path

from nexus.runtime.store import AppState, BootstrapState, StateStore


def test_state_store_identity_fast_path_and_unsubscribe() -> None:
    changes: list[tuple[AppState, AppState]] = []
    store = StateStore(
        AppState(active_agent="auto", lang="zh"),
        on_change=lambda new, old: changes.append((new, old)),
    )

    notifications = 0

    def _on_any() -> None:
        nonlocal notifications
        notifications += 1

    unsub = store.subscribe(_on_any)

    # Returning the exact same state reference is a no-op (Object.is fast-path)
    store.set_state(lambda prev: prev)
    assert notifications == 0
    assert changes == []

    # Immutable update fires on_change and listeners
    updated = store.set_state(lambda prev: replace(prev, active_agent="finance-investigator"))
    assert updated.active_agent == "finance-investigator"
    assert store.get_state().active_agent == "finance-investigator"
    assert notifications == 1
    assert len(changes) == 1
    assert changes[0][1].active_agent == "auto"
    assert changes[0][0].active_agent == "finance-investigator"

    # Unsubscribe stops further notifications
    unsub()
    store.set_state(lambda prev: replace(prev, lang="en"))
    assert notifications == 1
    assert len(changes) == 2


def test_state_store_selector_fires_only_when_slice_reference_changes() -> None:
    store = StateStore(AppState(active_tasks=("t1",), pending_proposals_count=2))
    task_updates: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    unsub = store.subscribe_selector(
        lambda s: s.active_tasks,
        lambda new_slice, old_slice: task_updates.append((new_slice, old_slice)),
    )

    # Changing unrelated field preserves active_tasks tuple reference -> selector does NOT fire
    store.set_state(lambda prev: replace(prev, pending_proposals_count=3))
    assert task_updates == []

    # Updating active_tasks with a new tuple fires selector with (new, old)
    store.set_state(lambda prev: replace(prev, active_tasks=(*prev.active_tasks, "t2")))
    assert task_updates == [(("t1", "t2"), ("t1",))]

    unsub()
    store.set_state(lambda prev: replace(prev, active_tasks=()))
    assert len(task_updates) == 1


def test_bootstrap_state_separation() -> None:
    boot = BootstrapState(
        session_id="sess-01",
        cwd=Path("."),
        repo_root=Path("."),
        client_type="web_studio",
        model_override="deepseek-chat",
    )
    assert boot.client_type == "web_studio"
    assert boot.model_override == "deepseek-chat"
