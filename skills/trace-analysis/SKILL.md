---
name: trace-analysis
description: Inspect Nexus run traces, tool execution records, compaction events, and hook audit logs for root-cause diagnostics.
---

# Trace Analysis

Use this skill when diagnosing failed runs, blocked tool calls, context compaction behavior, or transaction anomalies.

## Diagnostic workflow

1. Identify the target `session_id`, `run_id`, and `trace_id`.
2. Inspect run state transitions, tool call statuses, and effect certainties.
3. Check for hook blocks, budget limits, or unresolved `UNKNOWN` effects.
4. Produce a structured root-cause summary citing event sequences and artifact references.
