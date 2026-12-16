"""Exercise the real CLI, durable adapters, and conservative recovery boundary."""

import asyncio
import json
import signal
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from nexus.cli.main import compose, create, turn
from nexus.cli.render import safe
from nexus.core.errors import NexusError
from nexus.core.events import EventType
from nexus.core.messages import ToolResultBlock, validate_transcript
from nexus.core.tools import EffectCertainty
from nexus.persistence.sqlite import SQLiteStore
from nexus.runtime.demo import FixtureModel, gateway_for, text_reply
from nexus.runtime.policy import Reason
from nexus.tools.journal import ExecutionRecord


def cli(db: Path, *args: str, input_text: str | None = None):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "nexus.cli", "--db", str(db), *args],
        input=input_text,
        text=True,
        encoding="utf8",
        capture_output=True,
        timeout=20,
    )


def test_cli_reopens_session_and_no_old_tools_are_replayed(tmp_path):
    db = tmp_path / "nexus.sqlite"
    first = cli(db, "run", "ORD-1024", "--json")
    assert first.returncode == 0, first.stderr
    result = json.loads(first.stdout)
    assert result["model_calls"] == 3
    assert result["execution_attempts"] == 4
    context = result["run"]["context"]
    session_id, run_id = context["session_id"], context["run_id"]
    second = cli(db, "run", "普通问题", "--session", session_id, "--json")
    assert second.returncode == 0, second.stderr
    new = json.loads(second.stdout)
    assert new["tool_calls"] == 0 and new["run"]["context"]["run_id"] != run_id
    history = cli(db, "history", session_id)
    assert history.returncode == 0
    rows = json.loads(history.stdout)
    assert len(rows["run_refs"]) == 2 and len(rows["messages"]) == 8
    from nexus.core.state import Session

    session = Session.model_validate_json(history.stdout)
    validate_transcript(session.messages)
    assert sum(isinstance(b, ToolResultBlock) for m in session.messages for b in m.blocks) == 4
    saved = json.loads(cli(db, "status", run_id).stdout)
    assert saved["state"] == "completed"
    assert saved["checkpoint"]["boundary"] == "run_completed"
    assert saved["checkpoint"]["pending_tool_calls"] == []
    assert len(saved["checkpoint"]["completed_tool_call_refs"]) == 4
    assert "final" not in saved["summary"]
    output = tmp_path / "trace.jsonl"
    exported = cli(db, "export", run_id, str(output))
    assert exported.returncode == 0, exported.stderr
    trace = [json.loads(line) for line in output.read_text(encoding="utf8").splitlines()]
    assert [row["sequence"] for row in trace] == list(range(len(trace)))
    assert any(row["type"] == EventType.CHECKPOINT_CREATED for row in trace)
    assert not any("text" in row["payload"] for row in trace)
    assert cli(db, "export", run_id, str(output)).returncode != 0


def test_scope_conflict_archive_and_sql_parameters(tmp_path):
    path = tmp_path / "scope.sqlite"
    with SQLiteStore(path, "tenant", "alice") as one, SQLiteStore(path, "tenant", "bob") as foreign:
        initial = one.create("session", title="title", agent="agent")
        assert foreign.get("tenant", "session") is None
        assert one.get("another", "session") is None
        assert not foreign.sessions()
        with pytest.raises(KeyError):
            foreign.update_session("session", archive=True)
        with pytest.raises(NexusError, match="SESSION_WRITE_CONFLICT"):
            one.save(initial, previous=None)
        one.update_session("session", title="'; DROP TABLE sessions; --")
        assert one.sessions()[0].title.startswith("';")
        artifact = one.put("tenant", "session", "alice", b"artifact")
        assert artifact
        assert foreign.read(artifact, tenant="tenant", session="session", actor="bob") is None
        assert one.read(artifact, tenant="tenant", session="session", actor="alice") == b"artifact"
        one.update_session("session", archive=True)
        with pytest.raises(ValueError, match="archived"):
            one.reserve("run", "session", "agent")


def test_abandoned_external_start_remains_visible_and_blocks_same_session(tmp_path):
    path = tmp_path / "interrupted.sqlite"
    with SQLiteStore(path, "tenant", "actor") as store:
        store.create("session", title="trial", agent="agent")
        store.reserve("abandoned", "session", "agent")
        row = ExecutionRecord(
            "external",
            "call",
            "abandoned",
            "session",
            "mock-write",
            "1",
            "actor",
            "tenant",
            "hash",
            "write",
            "starting",
            EffectCertainty.NONE,
            False,
            1,
            "timestamp",
            None,
            None,
            None,
            None,
            None,
            None,
            0,
            0,
        )
        store.append(row)
        store.append(replace(row, execution_id="read", effect="read_only"))
    with (
        SQLiteStore(path, "tenant", "actor") as store,
        SQLiteStore(path, "tenant", "other") as foreign,
    ):
        status = store.inspect("abandoned")
        assert status["possibly_interrupted"] is True
        assert status["unresolved_execution_ids"] == ["external"]
        assert len(store.journal("abandoned")) == 2
        with pytest.raises(ValueError, match="interrupted"):
            store.reserve("retry", "session", "agent")
        with pytest.raises(KeyError):
            foreign.inspect("abandoned")
        store.create("another-session", title="independent", agent="agent")
        store.reserve("new-run", "another-session", "agent")


def test_repl_and_terminal_control_sanitization(tmp_path):
    result = cli(
        tmp_path / "chat.sqlite",
        "chat",
        input_text="/new Example\n你好\n/rename Updated\n/sessions\n/exit\n",
    )
    assert result.returncode == 0, result.stderr
    assert "Updated" in result.stdout and "model_final_response" in result.stdout
    assert safe("a\x1b[2J\u202eb\n") == "a[2Jb\n"


def test_migration_rejects_newer_database(tmp_path):
    path = tmp_path / "future.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version=99")
    with pytest.raises(ValueError, match="version 99"):
        SQLiteStore(path, "tenant", "actor")


def test_sigint_cancels_inflight_model_and_persists_terminal_state(tmp_path):
    async def run():
        def slow(_):
            asyncio.get_running_loop().call_later(0.03, signal.raise_signal, signal.SIGINT)
            return (2.0, *text_reply("late"))

        with SQLiteStore(tmp_path / "cancel.sqlite", "tenant", "actor") as store:
            session = create(store)
            runtime = compose(store, gateway_for(FixtureModel(slow)), live=False)
            result = await turn(store, runtime, session, "cancel test", as_json=True)
            assert result.reason is Reason.USER_CANCELLED
            assert result.final_message is None
            persisted = store.inspect(result.run.context.run_id)
            assert persisted["state"] == "cancelled"
            assert not persisted["possibly_interrupted"]
            assert not runtime.deps.gateway.active

    asyncio.run(run())
