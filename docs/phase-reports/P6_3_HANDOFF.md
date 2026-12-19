# Nexus P6.3 Handoff — Data-Driven Performance & Reliability Optimization Backlog

All items below are derived directly from real measured P6.2 artifacts (`bench/artifacts/p6_2/summary.json`), not speculation.

## 1. Prioritized Optimization Opportunities

| Priority | Bottleneck Measured in P6.2 | Real P6.2 Measurement | Proposed P6.3 Optimization |
| --- | --- | --- | --- |
| **P0** | Multi-DB SQLite WAL tail latency on `product-exchange` Sagas | `E01` `B4` `latency_p95_sec = 0.05502 s` vs `latency_p50_sec = 0.00261 s` (**21× P95/P50 tail**) | Connection pooling + `PRAGMA synchronous = NORMAL` benchmarking & batched Saga event writes while preserving crash durability |
| **P1** | E01 single-item full-refund tasks mask `no_business_identity` via `OVER_REFUND_BLOCKED` | `A1` scored `100%` on E01 `CONCURRENCY` but `88.89%` dup rate on E02 partial-refund | Add multi-obligation partial-refund fixtures to E01 v1.1 regression suite so single-suite CI catches CID regressions directly |
| **P2** | Skill progressive disclosure L1+L2 baseline overhead | `E08` `S3 = 2,171` tokens (`59.66%` reduction vs `5,382`, still 2.1k tokens for 1 skill) | Trim verbose markdown templates in `SKILL.md` into L3 on-demand references to push L1+L2 below `1,200` tokens |
| **P3** | Full 840-run isolated benchmark wall-clock runtime | `task-1285` took `3m54s` due to serial per-task SQLite file creation/teardown | Add bounded worker-pool parallelism (`asyncio.Semaphore(4)` / process pool) to `BenchmarkRunner` for 3–4× faster evaluation cycles |
| **P4** | Tier 2 Live-LLM & External Baseline Execution | `REAL_MODEL_EVALUATION: BLOCKED`; `langgraph`/`temporalio` `NOT_INSTALLED` | Wire optional CI secrets for live-LLM smoke + formal Tier 2 runs and containerized `langgraph`/`temporalio` adapters |

## 2. Entry Criteria for P6.3

- Keep `bench/artifacts/p6_2/` immutable as the **pre-optimization baseline**.
- Every P6.3 optimization MUST be validated with before/after paired measurements on the same frozen seed (`42`) and zero regressions on `E02–E10` safety invariants.
