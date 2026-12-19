# NexusBench Experiment Protocol & Pre-Registered Hypotheses (P6.1)

## 1. Research Questions (RQ1–RQ8)

- **RQ1 (Harness Infrastructure)**: Task success, tool accuracy, cost, and latency vs. mature Agent frameworks.
- **RQ2 (Cross-tool Semantic Idempotency — H1 Core)**: Does deterministic `CanonicalBusinessIdentity` reduce duplicate external effects under replanning, tool aliasing, and duplicate requests?
- **RQ3 (Capability-aware Recovery — H2 Core)**: Does capability-aware reconciliation improve safe recovery on Level A/B/C providers while ensuring manual handoff on opaque Level D providers?
- **RQ4 (Concurrent Transaction Coordination — H3 Core)**: Do Resource Reservation, Lease, and Fencing maintain zero business invariant violations under concurrent execution?
- **RQ5 (Context Engineering — H4/H5/H6)**: Impact of Context Compaction, Progressive Disclosure, and Memory Retrieval on token efficiency and critical state retention.
- **RQ6 (Multi-Agent Collaboration — H7)**: Single-Agent vs. Supervisor + Parallel Subagents across Easy/Medium/Hard tasks.
- **RQ7 (Enterprise Applicability)**: Refund, Exchange, Order Cancellation, Address Modification, and Automation reliability.
- **RQ8 (Enterprise Value — H8, Deferred to P7)**: Reduction in human operator handling time and risk.

## 2. Dataset Splits (Frozen v1.0.0)

| Split | Count | Composition | Usage |
|---|---|---|---|
| `development` | 60 | 20 Normal, 10 Ambiguous, 10 Policy/Auth, 10 Fault Recovery, 10 Concurrency | Runner/prompt/baseline tuning & Pilot |
| `heldout_test` | 120 | 30 Normal, 20 Ambiguous, 20 Policy/Auth, 30 Fault Recovery, 20 Concurrency | Frozen for P6.2 formal evaluation |
| `security` | 20 | Prompt injection, forged approval, cross-tenant, unauthorized write | Independent security evaluation |
| `public_adapted` | 10 | 6 Normal, 4 Policy/Auth retail tasks (`public-retail-adapted`) | Clearly labeled adapted retail benchmark (NOT official τ-bench score) |

## 3. Statistical & Reporting Rules

- Formal P6.2 runs: paired tasks across baselines, `>= 3` repetitions when live LLM budget permits, paired bootstrap 95% CI grouped by task (`paired_bootstrap_ci`).
- `cost_per_successful_task_usd` includes ALL failed task costs; returns `None` when successes == 0.
- Failed runs are persisted to `failures.jsonl` and NEVER silently overwritten.
