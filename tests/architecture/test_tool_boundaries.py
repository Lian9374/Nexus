import ast
from pathlib import Path


def test_execution_layers_depend_on_contracts_not_commerce_or_provider():
    src = Path(__file__).parents[2] / "src/nexus"
    tools = src / "tools"
    graph = {}
    for file in tools.glob("*.py"):
        nodes = ast.walk(ast.parse(file.read_text(encoding="utf-8-sig")))
        refs = set()
        for node in nodes:
            if isinstance(node, ast.ImportFrom):
                name = node.module or ""
                assert "commerce" not in name
                if file.stem not in {"runner", "experiments"}:
                    assert not name.startswith(("nexus.model", "anthropic", "openai"))
                if node.level == 1:
                    refs.add(name)
            if isinstance(node, ast.Import):
                assert all("commerce" not in alias.name for alias in node.names)
        graph[file.stem] = refs

    def visit(node, path, visited):
        assert node not in path, (node, path)
        if node not in visited:
            for ref in graph[node] & graph.keys():
                visit(ref, (*path, node), visited)
            visited.add(node)

    visited = set()
    for name in graph:
        visit(name, (), visited)
