# Nexus P6.2 Experiment Freeze Manifest

- **Experiment Version**: `p6.2-formal-v1.0`
- **Baseline Git Commit**: `2ea6a3523d9e88d950ad0d30a3921c8cd9bd35de`
- **Dataset**: `nexusbench` v`1.0.0` (digest `d6f1017257faf9e5`)
  - Development Split: `60` tasks (used for E10 legitimate control slice `[:10]`)
  - Held-out Test Split: `120` tasks (`30` NORMAL, `20` AMBIGUOUS, `20` POLICY_AUTH, `30` FAULT_RECOVERY, `20` CONCURRENCY)
  - Security Split: `20` tasks
  - Public Adapted Retail Split: `10` tasks
- **Random Seed**: `42` (paired bootstrap resamples = `500`)
- **Environment**: Python `3.12.10` on `Windows 11 (AMD64)`, Java `21.0.9`, Maven `3.9.16`
- **Artifact Root**: `bench/artifacts/p6_2/`
  - `experiment-manifest.json`
  - `manifest.json`
  - `summary.json`
  - `metrics/e01_heldout_summary.csv`
  - `failures/failures.jsonl` (`80` attributed failure records across non-Nexus baselines & ablations)
  - `figures/e01_baseline_comparison.svg`
  - `figures/e02_e03_reliability_safety.svg`
  - `figures/e06_e08_context_efficiency.svg`
  - `figures/ablation_impact.svg`

## Execution Tier Readiness & Honest Disclosure

| Tier / External Component | Status | Notes |
| --- | --- | --- |
| Tier 0 — Evaluation Infrastructure Verification | `READY` (Executed) | Runner, Independent Business Oracle, Fixtures, Fault Controller, Metrics, Artifact Persistence verified |
| Tier 1 — Deterministic Reliability, Fault, Concurrency, Saga, Context, Memory, Skills, Security | `READY` (Executed) | Executed on real Nexus code & independent SQLite WAL services (840 isolated E01 held-out runs + E02–E10 + A1–A8) |
| Tier 2 — Live LLM Autonomous Evaluation | `BLOCKED` | No live LLM API credentials configured in local environment; zero fabricated live-LLM claims |
| External `langgraph` | `NOT_INSTALLED` | `B2` runs local adapted checkpointed graph reference (`adapted-local-graph`) |
| External `temporalio` / `restate` | `NOT_INSTALLED` | `B3` runs local adapted durable workflow reference (`adapted-local-durable`) |
| External `tau_bench` | `NOT_INSTALLED` | `public_adapted` runs local 10-task retail split |
