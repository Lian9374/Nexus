# Nexus Plugin Developer Guide (P4.3)

See the complete runnable example in `examples/plugins/custom-enterprise-report/`.

## 1. Validate a Local Plugin

```python
from pathlib import Path
from nexus.extensions import validate_plugin_package

report = validate_plugin_package(Path("examples/plugins/custom-enterprise-report"))
assert report.valid
```

## 2. Install, Approve Permissions, Enable, and Uninstall

```python
record = plugin_registry.install(Path("examples/plugins/custom-enterprise-report"))
await plugin_registry.enable(
    "custom.enterprise.report",
    approved_permissions=frozenset({"commerce.order.read", "knowledge.policy.read"}),
)
await plugin_registry.disable("custom.enterprise.report")
await plugin_registry.uninstall("custom.enterprise.report")
```

## 3. CLI Commands

- `/plugins` — list installed/enabled plugins and granted permissions.
- `/plugin inspect <plugin_id>` — inspect manifest digest, status, and registered components.
- `/plugin install <local_path>` — validate and install without auto-enabling.
- `/plugin enable|disable|uninstall <plugin_id>` — manage plugin lifecycle safely.
