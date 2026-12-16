"""Keep runtime policy outside provider, tool, and business implementations."""

import ast
from pathlib import Path

RUNTIME = Path("src/nexus/runtime")


def test_engine_dependencies_are_protocol_and_pipeline_boundaries():
    names = {"engine", "context", "budget", "policy", "progress"}
    blocked = ("providers", "transport", "builtins", "commerce", "knowledge", "sqlite")
    graph = {}
    for name in names:
        nodes = ast.walk(ast.parse((RUNTIME / f"{name}.py").read_text(encoding="utf-8")))
        imports = [node for node in nodes if isinstance(node, ast.ImportFrom)]
        assert all(not (node.module or "").lower().endswith(blocked) for node in imports)
        graph[name] = {node.module for node in imports if node.level == 1 and node.module in names}

    def visit(name, ancestors):
        assert name not in ancestors
        for dependency in graph[name]:
            visit(dependency, {*ancestors, name})

    for name in names:
        visit(name, set())
    engine = (RUNTIME / "engine.py").read_text(encoding="utf-8")
    assert "dispatch_batch(" in engine
    assert ".implementation" not in engine
    assert "sessions: SessionStore" in engine
    assert "verifier: Verifier" in engine
    assert "progress_factory:" in engine
