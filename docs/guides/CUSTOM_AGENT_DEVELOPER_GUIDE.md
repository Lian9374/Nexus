# Custom Agent Developer Guide (P4.4)

## 1. Create a Custom Project Agent

Place a YAML file under `.nexus/agents/shipping-investigator.yaml`:

```yaml
id: shipping-investigator
name: Shipping Investigator
description: Investigates carrier delivery proofs and return transit status.
version: "1.0.0"
read_only: true
memory_scope: isolated
role_prompt: >
  Inspect verified order and warehouse receipt facts. Never initiate refunds.
model:
  reference: worker-standard
allowed_tools:
  - query_order
  - query_warehouse_receipt
permissions:
  - commerce.order.read
delegation:
  enabled: false
budget:
  max_model_rounds: 5
  max_tool_calls: 8
  max_tokens: 10000
  max_execution_seconds: 20
```

## 2. Inspect via CLI

- `/agents` — list all discovered built-in and project agents.
- `/agent inspect shipping-investigator` — view role prompt, allowed tools, budget, and delegation policy.
- `/tasks` — list persisted delegated tasks for the current actor.
- `/task inspect <task_id>` / `/task tree [root_run_id]` — inspect task results and parent-child tree.
