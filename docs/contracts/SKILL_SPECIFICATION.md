# Nexus Skill Package Specification (v1.0)

## 1. Directory Layout

```text
<skill-name>/
├── SKILL.md              # Required: YAML frontmatter + Markdown instructions
├── nexus.skill.yaml      # Optional: Nexus-specific metadata, tools, permissions, resources
├── references/           # Optional: Level 3 reference documents (loaded on demand)
├── assets/               # Optional: Level 3 templates and data files
└── scripts/              # Optional: Read-only helper scripts (never auto-executed)
```

## 2. `SKILL.md` Frontmatter

```markdown
---
name: refund-investigation
description: Investigate refund eligibility and after-sales evidence.
---
```

- `name`: lowercase `[a-z0-9][a-z0-9_-]{0,63}`.
- `description`: non-empty summary injected at Level 1.
- Markdown body: injected only at Level 2 upon legal activation.

## 3. `nexus.skill.yaml`

```yaml
version: "1.0.0"
scope: builtin            # builtin | project | user | agent | external
required_tools:
  - query_order
requested_permissions:    # Intersected with actor permissions; never auto-granted
  - commerce.order.read
activation:
  manual: true
  automatic: true
  allow_partial_tools: true
resources:
  - references/investigation-guide.md
```

## 4. Security Limits

- Max `SKILL.md` / `nexus.skill.yaml` size: `64,000` bytes.
- Max Level 3 resource file size: `32,000` bytes; max `16` resources per skill.
- Max total skill token budget per session: `6,000` tokens (default).
- All resource paths must stay strictly inside the skill root after symlink resolution.
