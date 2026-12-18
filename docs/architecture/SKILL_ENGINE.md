# Nexus Skill Engine Architecture (P4.2)

## 1. Research Absorption (Reference → Problem → Nexus Design → Trade-off)

| Reference Mechanism | Evidence Source | Problem Solved | Nexus Implementation | Design Trade-offs |
|---|---|---|---|---|
| Claude Code `SKILL.md` & on-demand expansion | P0 `14_Skills.md` (DOCUMENTED, `code.claude.com/docs/en/skills`, 2026-12-15; internal CLI source UNKNOWN) | Avoids bloating model context with every domain manual on every turn | `SkillLoader` + `SkillRegistry` + `SkillActivationManager` implementing 3-level Progressive Disclosure (`L1 Metadata` → `L2 Instructions` → `L3 Resources`) | Uses a strict zero-dependency safe YAML parser (`parse_safe_yaml`) rather than full PyYAML to eliminate arbitrary object deserialization |
| Agent Skills package layout | Public Agent Skills spec | Standardized skill packaging (`SKILL.md`, `references/`, `assets/`, `scripts/`) | Separates portable `SKILL.md` frontmatter from Nexus-specific `nexus.skill.yaml` (tools, requested permissions, activation policy) | `scripts/` files are treated as read-only data; never auto-executed |
| Context Contributor protocol | Nexus P4.1 `ContextBuilder` | Decouples extension context from core Agent Loop | `SkillContextContributor` plugs directly into `ContextBuilder.contributors` | Skill text is always tagged `TrustLevel.UNTRUSTED_DATA`, never `TrustLevel.SYSTEM` |

## 2. Architecture & Data Flow

```text
User / Model / Rule
       ↓
SkillDiscovery (keyword/metadata matching; no auto-activation)
       ↓
SkillActivationManager (status, scope, tool deps, permission intersection, token budget)
       ↓
SkillContextContributor (L1 metadata -> L2 pinned SKILL.md -> L3 on-demand resources)
       ↓
ContextBuilder (CriticalStateProtector preserves P0 transaction state across compaction)
```

## 3. Core Invariants

1. **Discovery ≠ Activation**: Finding a candidate skill never activates it or expands permissions.
2. **Permission Intersection**: `granted_capabilities = requested_permissions ∩ actor_permissions`. A skill never escalates privileges.
3. **Version Pinning**: Active runs pin `(skill_id, skill_version, content_digest)` so `registry.reload()` never mutates an in-flight run.
4. **Namespace Isolation**: Project or external skills cannot silently shadow trusted built-in skills (`builtin:<name>` takes short-name precedence and conflicts are logged in `registry.conflicts`).
5. **Path & YAML Safety**: Path traversal (`..`), absolute paths, symlink escapes, and unsafe YAML tags (`!!python/...`) are deterministically rejected.
