"""Lightweight Dynamic Task DAG and SQLite Delegated Task Persistence."""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .models import DelegatedTaskState, DelegationRequest, SubagentResult


class TaskGraphError(ValueError):
    """Raised on invalid task references, circular dependencies, or depth/count violations."""


@dataclass
class TaskNode:
    request: DelegationRequest
    agent_version: str
    state: DelegatedTaskState = DelegatedTaskState.CREATED
    result: SubagentResult | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class TaskGraph:
    """Dynamic DAG tracking parent-child tasks, dependencies, cycle detection, and tree view."""

    def __init__(self, root_run_id: str, *, max_tasks: int = 12, max_depth: int = 1) -> None:
        self.root_run_id = root_run_id
        self.max_tasks = max_tasks
        self.max_depth = max_depth
        self._nodes: dict[str, TaskNode] = {}

    def add_task(self, request: DelegationRequest, *, agent_version: str) -> TaskNode:
        if request.task_id in self._nodes:
            raise TaskGraphError(f"Duplicate task_id: {request.task_id}")
        if len(self._nodes) >= self.max_tasks:
            raise TaskGraphError(f"Maximum delegated task limit reached ({self.max_tasks})")
        if request.depth > self.max_depth:
            raise TaskGraphError(
                f"Delegation depth {request.depth} exceeds max_depth ({self.max_depth})"
            )
        for dep_id in request.dependency_task_ids:
            if dep_id == request.task_id:
                raise TaskGraphError(f"Self-dependency cycle on task {dep_id}")
            dep_node = self._nodes.get(dep_id)
            if dep_node is None:
                raise TaskGraphError(f"Unknown dependency task_id: {dep_id}")
            if dep_node.request.tenant_id != request.tenant_id:
                raise TaskGraphError("Cross-tenant task dependency rejected")

        node = TaskNode(request=request, agent_version=agent_version)
        self._nodes[request.task_id] = node
        self._assert_acyclic()
        return node

    def _assert_acyclic(self) -> None:
        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(tid: str) -> None:
            if tid in visiting:
                raise TaskGraphError(f"Circular task dependency detected at {tid}")
            if tid in visited:
                return
            visiting.add(tid)
            for dep in self._nodes[tid].request.dependency_task_ids:
                if dep in self._nodes:
                    dfs(dep)
            visiting.remove(tid)
            visited.add(tid)

        for tid in self._nodes:
            dfs(tid)

    def update_state(
        self, task_id: str, state: DelegatedTaskState, *, result: SubagentResult | None = None
    ) -> TaskNode:
        node = self._nodes[task_id]
        node.state = state
        if result is not None:
            node.result = result
        node.updated_at = datetime.now(UTC).isoformat()
        return node

    def get(self, task_id: str) -> TaskNode | None:
        return self._nodes.get(task_id)

    def all_nodes(self) -> list[TaskNode]:
        return list(self._nodes.values())

    def render_tree(self) -> str:
        lines = [f"Root Run ({self.root_run_id})"]
        nodes = self.all_nodes()
        for idx, node in enumerate(nodes):
            branch = "└──" if idx == len(nodes) - 1 else "├──"
            deps = (
                f" [deps: {', '.join(node.request.dependency_task_ids)}]"
                if node.request.dependency_task_ids
                else ""
            )
            lines.append(
                f"{branch} {node.request.target_agent} ({node.request.task_id}) — {node.state.value}{deps}"
            )
        return "\n".join(lines)


class SQLiteTaskStore:
    """Persists delegated tasks, parent/child graph links, and results in SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.db = conn
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS delegated_tasks (
                task_id TEXT PRIMARY KEY,
                root_run_id TEXT NOT NULL,
                parent_run_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                target_agent TEXT NOT NULL,
                agent_version TEXT NOT NULL,
                objective TEXT NOT NULL,
                state TEXT NOT NULL,
                dependencies_json TEXT NOT NULL,
                result_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )

    def save(self, node: TaskNode) -> None:
        req = node.request
        self.db.execute(
            """INSERT INTO delegated_tasks (
                task_id, root_run_id, parent_run_id, tenant_id, actor_id,
                target_agent, agent_version, objective, state,
                dependencies_json, result_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                state=excluded.state,
                result_json=excluded.result_json,
                updated_at=excluded.updated_at""",
            (
                req.task_id,
                req.root_run_id,
                req.parent_run_id,
                req.tenant_id,
                req.actor_id,
                req.target_agent,
                node.agent_version,
                req.objective,
                node.state.value,
                json.dumps(list(req.dependency_task_ids)),
                json.dumps(node.result.to_dict()) if node.result else None,
                node.created_at,
                node.updated_at,
            ),
        )

    def list_for_actor(
        self, *, tenant_id: str, actor_id: str, root_run_id: str | None = None
    ) -> list[dict[str, Any]]:
        if root_run_id:
            rows = self.db.execute(
                """SELECT * FROM delegated_tasks
                WHERE tenant_id=? AND actor_id=? AND root_run_id=?
                ORDER BY created_at ASC""",
                (tenant_id, actor_id, root_run_id),
            ).fetchall()
        else:
            rows = self.db.execute(
                """SELECT * FROM delegated_tasks
                WHERE tenant_id=? AND actor_id=?
                ORDER BY created_at DESC LIMIT 50""",
                (tenant_id, actor_id),
            ).fetchall()
        return [
            {
                "task_id": r["task_id"],
                "root_run_id": r["root_run_id"],
                "parent_run_id": r["parent_run_id"],
                "target_agent": r["target_agent"],
                "agent_version": r["agent_version"],
                "objective": r["objective"],
                "state": r["state"],
                "dependencies": json.loads(r["dependencies_json"]),
                "result": json.loads(r["result_json"]) if r["result_json"] else None,
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def get(self, task_id: str, *, tenant_id: str, actor_id: str) -> dict[str, Any] | None:
        r = self.db.execute(
            "SELECT * FROM delegated_tasks WHERE task_id=? AND tenant_id=? AND actor_id=?",
            (task_id, tenant_id, actor_id),
        ).fetchone()
        if r is None:
            return None
        return {
            "task_id": r["task_id"],
            "root_run_id": r["root_run_id"],
            "parent_run_id": r["parent_run_id"],
            "target_agent": r["target_agent"],
            "agent_version": r["agent_version"],
            "objective": r["objective"],
            "state": r["state"],
            "dependencies": json.loads(r["dependencies_json"]),
            "result": json.loads(r["result_json"]) if r["result_json"] else None,
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
