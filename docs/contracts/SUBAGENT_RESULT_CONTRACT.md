# Subagent Result Contract (v1.0)

## `SubagentResult`

- Identity: `task_id`, `agent_id`, `agent_version`, `run_id`.
- Lifecycle outcome: `COMPLETED | PARTIAL | FAILED | TIMED_OUT | CANCELLED | WAITING_FOR_INPUT`.
- Data: `structured_output`, `summary`, `evidence_references`, `unresolved_questions`, `uncertainty`, `errors`.
- Accounting: `token_usage`, `tool_call_count`, `duration_seconds`, `started_at`, `finished_at`.

## Aggregation & Conflict Rules

- `ResultAggregator` merges evidence references and flags `has_unknown_effects=True` whenever any subagent reports `uncertainty=True` or `refund_state == "UNKNOWN"`.
- Conflicting business states across subagents (e.g., `COMMITTED` vs `UNKNOWN`) are NEVER resolved by majority vote; `REFUND_STATE_CONFLICT` is recorded and deferred to the authoritative Effect Ledger.
- Subagent prose claiming user approval is flagged (`UNTRUSTED_AUTHORIZATION_CLAIM_IGNORED`) and never grants write authority.
