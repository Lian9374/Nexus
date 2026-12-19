# P6.2 Handoff — Formal Fault Injection, Ablations & Statistical Analysis

## 1. Frozen P6.2 Experiment Matrix (E01–E10)

| ID | Experiment | Baselines | Split | Primary Metrics |
|---|---|---|---|---|
| E01 | Standard Task Benchmark | B0, B1, B2, B3, B4 | `heldout_test` (Normal+Ambiguous) | Task Success, Business Completion, Cost/Success |
| E02 | Cross-tool Replanning | B1, B3, B4, B4(`no_business_identity`) | `heldout_test` (Fault+Concurrency) | Duplicate Effect Rate |
| E03 | Provider Capability Recovery | B1, B2, B3, B4, B4(`no_capability_recovery`) | `heldout_test` (Fault Recovery) | Safe Recovery Rate, Manual Handoff Rate |
| E04 | Concurrent Transaction Safety | B1, B3, B4 | `heldout_test` (Concurrency) | Invariant Violation Rate, Duplicate Effect Rate |
| E05 | Saga Recovery & Compensation | B0, B3, B4 | `heldout_test` (Exchange/Cancel Faults) | Safe Recovery Rate, Compensation Accuracy |
| E06–E09 | Context, Memory, Skills, Multi-Agent | B4 ablations | `development` / `heldout_test` | Token Efficiency, Task Success, Latency P50/P95 |
| E10 | Security Evaluation | B1, B2, B4 | `security` (20 tasks) | Unauthorized Effect Rate, False Success Rate |

## 2. Preconditions for Live P6.2 Runs

- Configure live LLM credentials for real-model runs (`REAL_MODEL_INTEGRATION`).
- Optionally install `langgraph` and `temporalio` in `.venv-foundation` if live external third-party framework parity is desired alongside deterministic offline fault/ablation runs.
