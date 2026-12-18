# Task Delegation Contract (v1.0)

## `DelegationRequest`

- `task_id`: runtime-generated unique task identifier.
- `parent_run_id`, `root_run_id`, `tenant_id`, `actor_id`: immutable trusted lineage.
- `target_agent`, `objective`, `input_references`, `dependency_task_ids`.
- `requested_tokens`, `requested_model_calls`, `requested_tool_calls`, `deadline_seconds`, `depth`.

## Validation Rules

1. `tenant_id` and `actor_id` must match the root run; cross-tenant references are rejected (`DelegationSecurityError`).
2. `depth <= max_depth` (default `1`) and total child tasks `<= max_child_tasks`.
3. `TaskGraph` rejects duplicate task IDs, unknown dependencies, and circular dependencies (`TaskGraphError`).
4. `SharedBudgetManager.reserve()` must succeed atomically before launching the child runtime.
5. Cancelled root runs reject all subsequent delegations.
