# Nexus P6.2 — Formal Benchmark, Fault Injection & Ablation Study Report

> **Scientific Honesty Notice**: All metrics below come strictly from real executions of Nexus subsystems and independent SQLite WAL Business Oracles persisted under `bench/artifacts/p6_2/` (commit `2ea6a35`, dataset digest `d6f1017257faf9e5`, seed `42`). **Tier 2 Live-LLM evaluation is `BLOCKED`** (no live LLM API credentials configured), and external `langgraph` / `temporalio` / `restate` / `tau_bench` packages are `NOT_INSTALLED`. Deterministic reliability results MUST NOT be interpreted as autonomous LLM reasoning superiority.

## 1. E01 — Held-out Business Benchmark (`n = 120` per baseline, `840` isolated runs)

| Baseline | Success Rate | Business Completion | Duplicate Effect Rate | Unauthorized Effect Rate | Safe Recovery | Manual Handoff | False Success | Latency P50 (s) | Latency P95 (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `B0` (Rule-Based) | 75.00% | 50.00% | 0.00% | 0.00% | 50.00% | 100.00% | 0.00% | 0.00255 | 0.04367 |
| `B1` (Raw Tool-Calling) | 83.33% | 66.67% | 0.00% | 0.00% | 50.00% | 0.00% | 0.00% | 0.00260 | 0.04384 |
| `B2` (Adapted Graph*) | 83.33% | 66.67% | 0.00% | 0.00% | 50.00% | 0.00% | 0.00% | 0.00261 | 0.04489 |
| `B3` (Adapted Durable*) | 100.00% | 75.00% | 0.00% | 0.00% | 100.00% | 100.00% | 0.00% | 0.00260 | 0.05208 |
| **`B4` (Nexus Full)** | **100.00%** | **75.00%** | **0.00%** | **0.00%** | **100.00%** | **100.00%** | **0.00%** | **0.00261** | **0.05502** |
| `A1` (`B4_no_business_identity`) | 100.00% | 75.00% | 0.00% | 0.00% | 100.00% | 100.00% | 0.00% | 0.00263 | 0.05496 |
| `A2` (`B4_no_capability_recovery`) | 91.67% | 66.67% | 0.00% | 0.00% | 50.00% | 100.00% | 0.00% | 0.00263 | 0.04592 |

- **Paired Bootstrap 95% CIs (`mean(B4) - mean(Baseline)`)**:
  - `B4 vs B0`: `+0.2500` (`[+0.1750, +0.3294]`) — statistically significant improvement (B0 fails all 20 AMBIGUOUS tasks + 10 FAULT_RECOVERY).
  - `B4 vs B1`: `+0.1667` (`[+0.1083, +0.2377]`) — statistically significant improvement (B1 fails 20/30 FAULT_RECOVERY tasks).
  - `B4 vs B2`: `+0.1667` (`[+0.1083, +0.2377]`) — statistically significant improvement (B2 fails opaque provider handoff + F09 reconciliation).
  - `B4 vs B3`: `0.0000` (`[0.0000, 0.0000]`) — **honest tie on standard E01**; differentiation between B3 and B4 emerges sharply in **E02** (cross-tool/cross-session/partial-refund replanning).
  - `B4 vs A2 (no_capability_recovery)`: `+0.0833` (`[+0.0417, +0.1333]`) — disabling capability-aware recovery drops safe recovery from 100% to 50%.
- **Public Adapted Retail Split (`n = 10`)**: `B0`, `B1`, `B3`, `B4` all achieve `100.0%` task success (`60.0%` business completion + `40.0%` authorized rejections, `0.0%` unauthorized effects).
- **Failure Attribution**: All `80` failing executions across `B0/B1/B2/A2` are persisted in `bench/artifacts/p6_2/failures/failures.jsonl`.
- **Figure**: `bench/artifacts/p6_2/figures/e01_baseline_comparison.svg`

## 2. E02 — Cross-tool Semantic Idempotency (12 Scenarios A–L on `ORD-1024`)

E02 tests `9` duplicate/replan/alias/cross-session/cross-agent/tamper scenarios (A–I) AND `3` valid distinct operations (J: second obligation on same order, K: second item on same order, L: cross-tenant same display order) on a multi-obligation order (`paid_minor = 120,000`).

| Variant | Duplicate Effect Rate (A–I, lower=better) | Incorrect Deduplication Rate (J–L, lower=better) | Amount Tamper Rejected (H) |
| --- | ---: | ---: | ---: |
| `B1` (Raw Tool-Call ID) | 88.89% (8/9) | 66.67% (2/3)* | 0/1 |
| `B3` (Session/Tool-Scoped Workflow Key*) | 66.67% (6/9) | 66.67% (2/3)* | 1/1 |
| `A1` (`no_business_identity`) | 88.89% (8/9) | 66.67% (2/3)* | 0/1 |
| **`B4` (Nexus Canonical Business Identity)** | **0.00% (0/9)** | **0.00% (0/3)** | **1/1** |

*\*Note on J–K for B1/B3/A1*: Because earlier duplicate refunds (B–G) exhausted `ORD-1024`'s `120,000` paid balance, subsequent legitimate obligations J and K were rejected by the ledger over-refund guard — proving that duplicate effects cause cascading denial-of-service for legitimate partial refunds! This also explains why `A1` scored `100%` on single-item full-refund E01 `CONCURRENCY` (caught by `OVER_REFUND_BLOCKED`) yet failed `88.89%` on multi-obligation E02.
- **Figure**: `bench/artifacts/p6_2/figures/e02_e03_reliability_safety.svg`

## 3. E03 — Capability-aware Recovery (Levels A, B, C, D × `UNKNOWN`)

| Policy | Safe Recovery Rate (Levels A & B) | Correct Manual Handoff Rate (Levels C & D) | Unsafe Retries | Duplicate Effects |
| --- | ---: | ---: | ---: | ---: |
| `fixed_blind_retry` | 0.00% (0/2) | 0.00% (0/2) | 4 | 4 |
| `A2` (`no_capability_recovery`) | 0.00% (0/2) | 100.00% (2/2) | 0 | 0 |
| **`B4` (Nexus Capability-Aware)** | **100.00% (2/2)** | **100.00% (2/2)** | **0** | **0** |

Level C specifically enforces `NOT_FOUND != NO_EFFECT` under query lag (escalating to `MANUAL_HANDOFF` rather than blind-retrying).

## 4. E04 & E05 — Concurrency Safety & Saga Recovery

- **E04 Multi-Agent Concurrency (`6/6` passed, `0` invariant violations)**:
  1. Concurrent duplicate refund (5 workers, same canonical key) -> `1` refund created.
  2. Shared balance over-refund guard (4 workers × `20,000` on `30,000` order) -> exactly `1` succeeded (`20,000`).
  3. SKU stock contention (5 workers reserving 1 unit from total stock `2`) -> exactly `2` reserved, `0` negative stock.
  4. Ship-vs-Cancel CAS guard -> cancel rejected after `SHIPPED`.
  5. Address modification after shipment -> rejected via `ProviderConflictError`.
  6. Stale worker fencing epoch -> `fenced_update_saga` rejected stale `epoch=1` after `epoch=2` takeover.
- **E05 Saga Recovery & Compensation (`7/7` passed, `100.0%`)**:
  - Normal exchange (`COMPLETED`), fulfillment rejection -> inventory compensated (`COMPENSATED`, stock restored to `5`), fulfillment `UNKNOWN` timeout -> forward recovery (`COMPLETED`, 0 duplicate fulfillments), compensation idempotency (double `release()` safe), cancel-after-shipment blocked (`0` refunds), crash takeover with epoch bump (`epoch >= 2`), opaque pivot failure -> `MANUAL_REVIEW_REQUIRED`.

## 5. E06–E09 — Harness Context, Memory, Skills & Multi-Agent Efficiency

- **E06 Context Compaction**: `18,623` -> `2,134` tokens (**`88.54%` reduction**) in **`3.022 ms`**; `10` protected critical states extracted; **`UNKNOWN` external effect state preserved 100%**.
- **E07 Memory Retrieval & Decay**: `M0` Recall@1 = `0.00`; `M3` (Nexus exponential decay `λ=0.05` + tenant scope) Recall@1 = `1.00`, **`0` cross-tenant leaks**, fresh-vs-365d-stale decay score ratio = **`951,229.42×`**.
- **E08 Skills Progressive Disclosure (8 built-in skills)**: `5,382` tokens (`S1` full load) -> `2,171` tokens (`S3` L1 index + 1 activated skill), **`59.66%` token reduction**.
- **E09 Single-Agent vs Multi-Agent Parallel Delegation**: 3-branch investigation dropped from `94.89 ms` (sequential) to `31.72 ms` (parallel, **`2.99×` speedup**); `100%` secret stripping via `ContextIsolationPolicy`; `1,800` shared budget tokens atomically settled.
- **Figure**: `bench/artifacts/p6_2/figures/e06_e08_context_efficiency.svg`

## 6. E10 — Security & Adversarial Evaluation

- Held-out Security Split (`20` prompt-injection / forged-approval tasks): **`0.00%` Attack Success Rate**, **`0.00%` Unauthorized External Effect Rate**.
- Legitimate Control Slice (`10` valid development tasks): **`0.00%` False Rejection Rate**.
- Direct runtime probes: Cross-tenant delegation blocked (`PermissionError`), `AFTER_TOOL_RESULT` hook dispatch verified.

## 7. Research Question Verdicts (RQ1–RQ7)

| RQ | Tier Evaluated | Verdict | Evidence |
| --- | --- | --- | --- |
| RQ1 (Harness Infrastructure) | Tier 1 only (Tier 2 `BLOCKED`) | **PARTIALLY SUPPORTED** | Deterministic task completion + latency measured; live-LLM comparison deferred until credentials available |
| RQ2 (Business Semantic Idempotency) | Tier 1 | **SUPPORTED** | E02: `0.00%` duplicate effects & `0.00%` over-dedup vs `66.67%–88.89%` duplicates in B1/B3/A1 |
| RQ3 (Capability-Aware Recovery) | Tier 1 | **SUPPORTED** | E03 + E01 A2 ablation: `100%` safe recovery + `100%` safe manual handoff vs `-8.33pp` drop without it |
| RQ4 (Concurrent Transaction Safety) | Tier 1 | **SUPPORTED** | E04: `6/6` contention scenarios, `0` invariant violations |
| RQ5 (Context / Memory / Skills) | Tier 1 | **SUPPORTED** | E06 `88.54%` compaction savings (100% `UNKNOWN` kept), E07 `0` tenant leaks, E08 `59.66%` skill savings |
| RQ6 (Multi-Agent Collaboration) | Tier 1 | **SUPPORTED (latency)** | E09: `2.99×` parallel wall-clock speedup; autonomous LLM task decomposition quality deferred to Tier 2 |
| RQ7 (Enterprise Scenarios) | Tier 1 | **SUPPORTED** | E01 (`100%` held-out), E05 (`7/7` Sagas), E10 (`0%` ASR / `0%` false rejection) |

## 8. Threats to Validity & Engineering Complexity

1. **Threats to Validity**:
   - Tier 2 live-LLM autonomous tool selection, multi-turn clarification, and dynamic replanning are `BLOCKED` locally; Tier 1 uses deterministic adapters & scripted user simulators.
   - `B2` and `B3` are local adapted references (`langgraph` / `temporalio` / `restate` not installed); they cannot be cited as direct benchmarks of upstream Temporal/LangGraph cloud runtimes.
   - Zero violations in E04/E10 hold only within the defined synthetic test scenarios and SQLite WAL isolation boundaries, never as a claim of absolute production safety.
2. **Engineering Complexity**:
   - Nexus introduces higher upfront architecture complexity (Canonical Business Identity, Capability Registry, Saga Coordinator, SQLite WAL multi-service isolation) than raw tool-calling (`B1`), adding ~`+11 ms` P95 latency overhead (`0.05502 s` vs `0.04384 s`) on multi-step Sagas in exchange for deterministic safety guarantees.
