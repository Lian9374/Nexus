# Nexus Automation Engine Architecture (P5.1)

## 1. Research Absorption

- **P0 Reference**: `docs/research/claude-code/CLAUDE_CODE_MODULE_RESEARCH/21_Automation.md` (`DOCUMENTED`, `code.claude.com/docs/en/scheduled-tasks`, 2026-12-15; internal CLI source `UNKNOWN`).
- **Distributed Scheduling Mechanisms Absorbed**: Temporal Schedule Overlap/Misfire policies, PostgreSQL/SQLite persistent job queue with atomic claim + Lease + Fencing Token (`ownership_epoch`), Transactional Outbox/Inbox event deduplication, and Human-in-the-loop pause/resume via `WAITING_FOR_APPROVAL`.

## 2. Architecture

```text
Triggers (Schedule / Event / Condition / Manual)
        ↓
AutomationRegistry + AutomationGrant (READ_ONLY | PROPOSAL_ONLY | AUTHORIZED_EXECUTION)
        ↓
AutomationStore (UNIQUE deduplication_key + event_inbox + OverlapPolicy + StopSwitch)
        ↓
AutomationWorker (atomic claim + Lease + ownership_epoch Fencing + Daily Budget)
        ↓
Existing AgentRuntime (Skills, MCP, Subagents) + Transaction Engine (UNKNOWN crash guard)
        ↓
AutomationResult + NotificationRecord + REST API (/v1/automations, /v1/automation-jobs)
```

## 3. Core Safety Invariants

1. **Default Disabled & Explicit Grant**: Newly created automations start `DISABLED`; enabling requires a valid, non-expired, non-revoked `AutomationGrant` whose `definition_digest` matches the current definition.
2. **Trusted Event Sources Only**: Untrusted/forged events are rejected before entering `event_inbox`; correlation/causation depth is bounded (`MAX_EVENT_TRIGGER_DEPTH = 3`).
3. **Crash Recovery Without Duplicate Writes**: If a worker crashes mid-execution and a restarted worker claims the expired lease (`attempt_count > 1`) while an unresolved `UNKNOWN` effect exists, the job transitions to `MANUAL_REVIEW_REQUIRED` instead of blindly replaying payment. Stale workers are fenced out by `ownership_epoch`.
4. **Stop Switches**: Global, tenant, and per-automation stop switches halt new job creation and execution while preserving read-only inspection and transaction reconciliation.
