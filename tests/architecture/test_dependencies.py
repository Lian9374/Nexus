import ast
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "src"


def graph():
    result = {}
    for file in (ROOT / "nexus").rglob("*.py"):
        module = ".".join(file.relative_to(ROOT).with_suffix("").parts)
        package = (
            module.removesuffix(".__init__")
            if file.name == "__init__.py"
            else module.rpartition(".")[0]
        )
        module = module.removesuffix(".__init__")
        imports = set()
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                target = node.module or ""
                if node.level:
                    target = importlib.util.resolve_name("." * node.level + target, package)
                imports.add(target)
                imports.update(f"{target}.{alias.name}" for alias in node.names)
        result[module] = imports
    return result


@pytest.mark.parametrize(
    ("id", "forbidden"),
    [
        ("ARCH-01", {"openai", "anthropic", "ollama", "httpx", "fastapi", "flask"}),
        ("ARCH-02", {"commerce", "nexus.commerce"}),
        ("ARCH-03", {"sqlite3", "sqlalchemy", "psycopg", "redis"}),
    ],
)
def test_core_forbidden_imports(id, forbidden):
    for name, imports in graph().items():
        if name.startswith("nexus.core"):
            assert not any(
                ref == banned or ref.startswith(banned + ".")
                for ref in imports
                for banned in forbidden
            ), (id, name)


def test_ARCH_05_layers_and_no_cycles():
    modules = graph()
    for name, imports in modules.items():
        for target in imports:
            if name.startswith("nexus.core"):
                assert target.startswith("nexus.core") or target.split(".")[0] in {
                    *sys.stdlib_module_names,
                    "pydantic",
                }, (name, target)
            if name in {"nexus.contracts", "nexus.config"}:
                assert not target.startswith("nexus.bootstrap"), (name, target)

    def visit(name, active, finished):
        assert name not in active, (*active, name)
        if name in finished:
            return
        for target in sorted(modules[name] & modules.keys() - {name}):
            visit(target, (*active, name), finished)
        finished.add(name)

    finished = set()
    for name in modules:
        visit(name, (), finished)
