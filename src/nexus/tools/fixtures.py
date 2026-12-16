"""Synthetic fault injection and independent SQLite evidence."""

import asyncio
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from nexus.core.errors import ErrorCategory
from nexus.core.tools import EffectCertainty, ToolExecutionContext, ToolStatus
from nexus.core.wire import JsonValue

from .types import ToolFault, ToolOutcome


class FixtureLedger:
    def __init__(self, path: Path) -> None:
        self.path = path
        # The fixture opens an independently named database and refuses pre-existing state.
        with path.open("xb"):
            pass
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                "CREATE TABLE effects (id TEXT PRIMARY KEY, intent TEXT NOT NULL, amount INTEGER NOT NULL)"
            )

    def commit(self, intent: str) -> str:
        identity = "mock-" + uuid4().hex
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("INSERT INTO effects VALUES (?, ?, 29900)", (identity, intent))
        return identity

    def read(self) -> list[dict[str, object]]:
        with closing(sqlite3.connect(self.path)) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute("SELECT * FROM effects ORDER BY rowid")]


@dataclass
class FakeTool:
    delay: float = 0
    result: JsonValue = None
    fail_first: int = 0
    calls: int = 0
    active: int = 0
    peak: int = 0

    async def execute(
        self, arguments: dict[str, JsonValue], context: ToolExecutionContext
    ) -> ToolOutcome:
        self.calls += 1
        self.active += 1
        self.peak = max(self.active, self.peak)
        current_attempt = self.calls
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if current_attempt <= self.fail_first:
                raise ToolFault("FIXTURE_TRANSIENT", retry=True)
            return ToolOutcome(self.result)
        finally:
            self.active -= 1


class MockWrite:
    def __init__(self, ledger: FixtureLedger, mode: str = "confirm", delay: float = 0.05) -> None:
        self.ledger = ledger
        self.mode = mode
        self.delay = delay

    def execute_sync(
        self, arguments: dict[str, JsonValue], context: ToolExecutionContext
    ) -> ToolOutcome:
        if self.mode == "late":
            time.sleep(self.delay)
        if self.mode == "before":
            raise ToolFault("FIXTURE_BEFORE_WRITE")
        transaction = self.ledger.commit(context.intent_ref or "fixture-intent")
        if self.mode == "lost":
            raise ToolFault(
                "FIXTURE_RESPONSE_LOST", ToolStatus.TIMEOUT, category=ErrorCategory.TIMEOUT
            )
        if self.mode == "exception":
            raise RuntimeError("synthetic error after commit")
        if self.mode == "slow_return":
            time.sleep(self.delay)
        return ToolOutcome({"id": transaction}, EffectCertainty.CONFIRMED, transaction, transaction)
