"""SQLite + FTS5 persistent MemoryStore with strict scope/tenant isolation (P4.1.11)."""

from __future__ import annotations

import builtins
import re
import sqlite3
from datetime import UTC, datetime
from typing import Protocol

from .models import (
    MemoryRecord,
    MemoryRetention,
    MemoryScope,
    MemoryStatus,
    MemoryType,
    SensitivityLevel,
    VerificationStatus,
)
from .policy import validate_memory_content


class MemoryStore(Protocol):
    def create(self, record: MemoryRecord) -> MemoryRecord: ...
    def get(self, memory_id: str, *, tenant_id: str, owner_id: str) -> MemoryRecord | None: ...
    def search(
        self,
        query: str,
        *,
        tenant_id: str,
        owner_id: str,
        agent_scope: str | None = None,
        limit: int = 10,
    ) -> list[MemoryRecord]: ...
    def update(self, memory_id: str, content: str, *, tenant_id: str, owner_id: str) -> MemoryRecord: ...
    def archive(self, memory_id: str, *, tenant_id: str, owner_id: str) -> bool: ...
    def delete(self, memory_id: str, *, tenant_id: str, owner_id: str) -> bool: ...
    def list(
        self, *, tenant_id: str, owner_id: str, include_inactive: bool = False, limit: int = 50
    ) -> list[MemoryRecord]: ...
    def query_by_scope(
        self,
        *,
        tenant_id: str,
        owner_id: str,
        scope: MemoryScope,
        agent_scope: str | None = None,
        limit: int = 50,
    ) -> builtins.list[MemoryRecord]: ...


def _row_to_record(row: sqlite3.Row) -> MemoryRecord:
    return MemoryRecord(
        memory_id=str(row["memory_id"]),
        tenant_id=str(row["tenant"]),
        owner_id=str(row["owner"]),
        agent_scope=str(row["agent_scope"]),
        session_id=row["session_id"],
        project_id=row["project_id"],
        memory_type=MemoryType(str(row["memory_type"])),
        visibility_scope=MemoryScope(str(row["visibility_scope"])),
        content=str(row["content"]),
        source_reference=str(row["source_reference"]),
        source_type=str(row["source_type"]),
        verification_status=VerificationStatus(str(row["verification_status"])),
        confidence=float(row["confidence"]),
        sensitivity_level=SensitivityLevel(str(row["sensitivity_level"])),
        retention_policy=MemoryRetention(str(row["retention_policy"])),
        status=MemoryStatus(str(row["status"])),
        version=int(row["version"]),
        access_count=int(row["access_count"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        last_accessed_at=str(row["last_accessed_at"]),
        expires_at=row["expires_at"],
    )


class SQLiteMemoryStore:
    """Persistent SQLite + FTS5 memory store sharing the Harness SQLite database."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def create(self, record: MemoryRecord) -> MemoryRecord:
        validate_memory_content(record.content)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            # Consolidate exact duplicate active content for same (tenant, owner, scope)
            existing = self.db.execute(
                """SELECT * FROM memories
                WHERE tenant=? AND owner=? AND visibility_scope=? AND status='ACTIVE' AND content=?
                LIMIT 1""",
                (record.tenant_id, record.owner_id, record.visibility_scope.value, record.content),
            ).fetchone()
            if existing is not None:
                self.db.commit()
                return _row_to_record(existing)

            self.db.execute(
                """INSERT INTO memories(
                    memory_id, tenant, owner, agent_scope, session_id, project_id,
                    memory_type, visibility_scope, content, source_reference, source_type,
                    verification_status, confidence, sensitivity_level, retention_policy,
                    status, version, access_count, created_at, updated_at, last_accessed_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.memory_id,
                    record.tenant_id,
                    record.owner_id,
                    record.agent_scope,
                    record.session_id,
                    record.project_id,
                    record.memory_type.value,
                    record.visibility_scope.value,
                    record.content,
                    record.source_reference,
                    record.source_type,
                    record.verification_status.value,
                    record.confidence,
                    record.sensitivity_level.value,
                    record.retention_policy.value,
                    record.status.value,
                    record.version,
                    record.access_count,
                    record.created_at,
                    record.updated_at,
                    record.last_accessed_at,
                    record.expires_at,
                ),
            )
            if record.status is MemoryStatus.ACTIVE:
                self.db.execute(
                    "INSERT INTO memories_fts(memory_id, tenant, content) VALUES (?, ?, ?)",
                    (record.memory_id, record.tenant_id, record.content),
                )
            self.db.commit()
            return record
        except BaseException:
            self.db.rollback()
            raise

    def get(self, memory_id: str, *, tenant_id: str, owner_id: str) -> MemoryRecord | None:
        row = self.db.execute(
            """SELECT * FROM memories
            WHERE memory_id=? AND tenant=? AND (owner=? OR visibility_scope='TENANT')""",
            (memory_id, tenant_id, owner_id),
        ).fetchone()
        return _row_to_record(row) if row is not None else None

    def search(
        self,
        query: str,
        *,
        tenant_id: str,
        owner_id: str,
        agent_scope: str | None = None,
        limit: int = 10,
    ) -> list[MemoryRecord]:
        now_iso = datetime.now(UTC).isoformat()
        tokens = [t for t in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]+", query) if len(t) >= 2]
        rows: list[sqlite3.Row] = []
        if tokens:
            fts_expr = " OR ".join(f'"{t}"' for t in tokens[:8])
            rows = self.db.execute(
                """SELECT m.* FROM memories m
                JOIN memories_fts f ON f.memory_id = m.memory_id AND f.tenant = m.tenant
                WHERE m.tenant=? AND m.status='ACTIVE'
                  AND (m.expires_at IS NULL OR m.expires_at > ?)
                  AND (m.owner=? OR m.visibility_scope='TENANT')
                  AND (? IS NULL OR m.visibility_scope!='AGENT' OR m.agent_scope=?)
                  AND memories_fts MATCH ?
                ORDER BY m.updated_at DESC LIMIT ?""",
                (tenant_id, now_iso, owner_id, agent_scope, agent_scope, fts_expr, limit),
            ).fetchall()
        # Substring fallback for CJK / partial terms that unicode61 tokenizes as full words
        if not rows and tokens:
            like_clauses = " OR ".join("m.content LIKE ?" for _ in tokens[:6])
            like_params = [f"%{t}%" for t in tokens[:6]]
            rows = self.db.execute(
                f"""SELECT m.* FROM memories m
                WHERE m.tenant=? AND m.status='ACTIVE'
                  AND (m.expires_at IS NULL OR m.expires_at > ?)
                  AND (m.owner=? OR m.visibility_scope='TENANT')
                  AND (? IS NULL OR m.visibility_scope!='AGENT' OR m.agent_scope=?)
                  AND ({like_clauses})
                ORDER BY m.updated_at DESC LIMIT ?""",
                (tenant_id, now_iso, owner_id, agent_scope, agent_scope, *like_params, limit),
            ).fetchall()
        return [_row_to_record(r) for r in rows]

    def record_access(self, memory_id: str, *, tenant_id: str) -> None:
        now_iso = datetime.now(UTC).isoformat()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute(
                "UPDATE memories SET access_count=access_count+1, last_accessed_at=? WHERE memory_id=? AND tenant=?",
                (now_iso, memory_id, tenant_id),
            )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def update(self, memory_id: str, content: str, *, tenant_id: str, owner_id: str) -> MemoryRecord:
        validate_memory_content(content)
        now_iso = datetime.now(UTC).isoformat()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            cur = self.db.execute(
                """UPDATE memories
                SET content=?, version=version+1, updated_at=?
                WHERE memory_id=? AND tenant=? AND owner=? AND status='ACTIVE'""",
                (content.strip(), now_iso, memory_id, tenant_id, owner_id),
            )
            if cur.rowcount != 1:
                raise KeyError("Memory unavailable")
            self.db.execute("DELETE FROM memories_fts WHERE memory_id=? AND tenant=?", (memory_id, tenant_id))
            self.db.execute(
                "INSERT INTO memories_fts(memory_id, tenant, content) VALUES (?, ?, ?)",
                (memory_id, tenant_id, content.strip()),
            )
            row = self.db.execute("SELECT * FROM memories WHERE memory_id=?", (memory_id,)).fetchone()
            self.db.commit()
            return _row_to_record(row)
        except BaseException:
            self.db.rollback()
            raise

    def supersede(self, old_memory_id: str, new_record: MemoryRecord) -> MemoryRecord:
        """Mark old memory SUPERSEDED (removing it from FTS) and activate new version."""
        validate_memory_content(new_record.content)
        now_iso = datetime.now(UTC).isoformat()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute(
                "UPDATE memories SET status='SUPERSEDED', updated_at=? WHERE memory_id=? AND tenant=? AND owner=?",
                (now_iso, old_memory_id, new_record.tenant_id, new_record.owner_id),
            )
            self.db.execute(
                "DELETE FROM memories_fts WHERE memory_id=? AND tenant=?",
                (old_memory_id, new_record.tenant_id),
            )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return self.create(new_record)

    def archive(self, memory_id: str, *, tenant_id: str, owner_id: str) -> bool:
        now_iso = datetime.now(UTC).isoformat()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            cur = self.db.execute(
                "UPDATE memories SET status='ARCHIVED', updated_at=? WHERE memory_id=? AND tenant=? AND owner=?",
                (now_iso, memory_id, tenant_id, owner_id),
            )
            self.db.execute("DELETE FROM memories_fts WHERE memory_id=? AND tenant=?", (memory_id, tenant_id))
            self.db.commit()
            return cur.rowcount == 1
        except BaseException:
            self.db.rollback()
            raise

    def delete(self, memory_id: str, *, tenant_id: str, owner_id: str) -> bool:
        """Delete memory and immediately invalidate its FTS5 search index entry."""
        now_iso = datetime.now(UTC).isoformat()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            cur = self.db.execute(
                "UPDATE memories SET status='DELETED', updated_at=? WHERE memory_id=? AND tenant=? AND owner=? AND status!='DELETED'",
                (now_iso, memory_id, tenant_id, owner_id),
            )
            self.db.execute("DELETE FROM memories_fts WHERE memory_id=? AND tenant=?", (memory_id, tenant_id))
            self.db.commit()
            return cur.rowcount == 1
        except BaseException:
            self.db.rollback()
            raise

    def clear_owner(self, *, tenant_id: str, owner_id: str) -> int:
        now_iso = datetime.now(UTC).isoformat()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            ids = [
                str(r["memory_id"])
                for r in self.db.execute(
                    "SELECT memory_id FROM memories WHERE tenant=? AND owner=? AND status!='DELETED'",
                    (tenant_id, owner_id),
                ).fetchall()
            ]
            self.db.execute(
                "UPDATE memories SET status='DELETED', updated_at=? WHERE tenant=? AND owner=? AND status!='DELETED'",
                (now_iso, tenant_id, owner_id),
            )
            for mid in ids:
                self.db.execute("DELETE FROM memories_fts WHERE memory_id=? AND tenant=?", (mid, tenant_id))
            self.db.commit()
            return len(ids)
        except BaseException:
            self.db.rollback()
            raise

    def list(
        self, *, tenant_id: str, owner_id: str, include_inactive: bool = False, limit: int = 50
    ) -> list[MemoryRecord]:
        if include_inactive:
            rows = self.db.execute(
                """SELECT * FROM memories WHERE tenant=? AND owner=?
                ORDER BY updated_at DESC LIMIT ?""",
                (tenant_id, owner_id, limit),
            ).fetchall()
        else:
            rows = self.db.execute(
                """SELECT * FROM memories WHERE tenant=? AND owner=? AND status='ACTIVE'
                ORDER BY updated_at DESC LIMIT ?""",
                (tenant_id, owner_id, limit),
            ).fetchall()
        return [_row_to_record(r) for r in rows]

    def query_by_scope(
        self,
        *,
        tenant_id: str,
        owner_id: str,
        scope: MemoryScope,
        agent_scope: str | None = None,
        limit: int = 50,
    ) -> builtins.list[MemoryRecord]:
        rows = self.db.execute(
            """SELECT * FROM memories
            WHERE tenant=? AND status='ACTIVE' AND visibility_scope=?
              AND (owner=? OR visibility_scope='TENANT')
              AND (? IS NULL OR agent_scope=?)
            ORDER BY updated_at DESC LIMIT ?""",
            (tenant_id, scope.value, owner_id, agent_scope, agent_scope, limit),
        ).fetchall()
        return [_row_to_record(r) for r in rows]
