import ast
from pathlib import Path


def test_gateway_has_no_executor_commerce_or_vendor_sdk_dependency():
    modules = Path(__file__).parents[2] / "src/nexus/model"
    forbidden = {"anthropic", "openai", "commerce", "executor", "transaction", "sessionstore"}
    for module in modules.glob("*.py"):
        if module.stem == "smoke":
            continue
        source = ast.parse(module.read_text(encoding="utf-8-sig"))
        for node in ast.walk(source):
            if isinstance(node, ast.ImportFrom):
                words = set((node.module or "").lower().split("."))
                names = {alias.name.lower() for alias in node.names}
                assert not ((words | names) & forbidden), (module, node)
            elif isinstance(node, ast.Import):
                assert all(alias.name.split(".")[0] not in forbidden for alias in node.names)
