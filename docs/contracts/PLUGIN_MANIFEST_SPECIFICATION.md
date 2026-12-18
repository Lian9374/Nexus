# Nexus Plugin Manifest Specification (v1.0)

## 1. Directory Structure

```text
<plugin-name>/
├── plugin.yaml
├── README.md
├── skills/<skill-name>/SKILL.md
├── mcp/servers.yaml
└── assets/
```

## 2. `plugin.yaml` Schema

```yaml
id: custom.enterprise.report
name: Custom Enterprise Report
version: "1.0.0"
description: Concise plugin description.
author: external-dev

compatibility:
  nexus: ">=0.1.0"

components:
  skills:
    - skills/enterprise-report
  mcp_servers:
    - mcp/servers.yaml

requested_permissions:
  - commerce.order.read
  - knowledge.policy.read

dependencies: []
executable: false
trust_level: declarative
```

## 3. Validation & Security Rules

- `id` must match `^[a-z0-9][a-z0-9._-]{1,63}$`.
- All component paths are resolved strictly inside the plugin root; `..`, absolute paths, and symlink escapes raise `PluginSecurityError`.
- Dependencies are checked for missing packages and cycles; `pip install` is never auto-executed.
- `executable: true` with `trust_level: untrusted` is rejected unless a verified container sandbox is explicitly enabled.
