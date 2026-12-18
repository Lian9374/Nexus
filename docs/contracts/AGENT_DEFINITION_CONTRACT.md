# Agent Definition Contract (v1.0)

Built-in YAML definitions live in `agents/` (`commerce-supervisor.yaml`, `order-investigator.yaml`, `policy-researcher.yaml`, `finance-investigator.yaml`, `result-reviewer.yaml`).

## Required Fields

- `id`: `^[a-z0-9][a-z0-9_-]{1,63}$`
- `name`, `description`, `version`, `role_prompt`
- `model.reference`: logical model alias resolved by `SubagentRuntimeFactory.model_routing`
- `allowed_tools`, `skills`, `plugins`, `permissions` (requested only; always intersected with parent & actor grants)
- `read_only`: `true` by default for investigative/reviewer agents
- `delegation`: `enabled`, `max_depth`, `max_active_subagents`, `max_total_child_tasks`, `allowed_targets`
- `budget`: `max_model_rounds`, `max_tool_calls`, `max_tokens`, `max_execution_seconds`

Project or plugin agents cannot shadow trusted `BUILTIN` system agents (`AgentSecurityError`).
