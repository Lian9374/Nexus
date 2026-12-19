# Nexus P6.3 — Performance Engineering, Load Testing & Before/After Optimization Report

> **Evidence Notice**: All measurements below were collected from real code executions on Windows 11 (AMD64), Python 3.12.10, and persisted under `bench/artifacts/p6_3/` (`version_a_baseline.json`, `version_b_optimized.json`, `summary.json`, `figures/fig1..fig8.svg`). Tier 2 live-LLM cost/TTFT benchmarks remain `BLOCKED` (no live LLM credentials configured).

## 1. Optimization Backlog & Applied Changes

| ID | Priority | Module | Observed Bottleneck (Version A) | Applied Change (Version B) | Safety Impact | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `OPT-00` | **P0** | `bff.py`, `commerce/services.py` | Load test at `c=5..20` triggered `sqlite3.InterfaceError` under `ThreadingHTTPServer` concurrent connection sharing | Added `threading.RLock()` on `NexusPlatformBackend` & per-connection `_conn_lock` in `_tx()` | Preserves full ACID / CAS / Fencing; 0% error rate across `c=1..20` | **KEPT** |
| `OPT-01` | **P1** | `commerce/services.py`, `commerce/saga.py`, `automation/store.py` | Full table `SCAN` + `TEMP B-TREE FOR ORDER BY` on 4 hot queries; `PRAGMA synchronous=FULL` caused 67.3 ms Saga P50 | Added 6 composite/targeted indexes + `PRAGMA synchronous=NORMAL`, `temp_store=MEMORY`, `cache_size=-16000` (WAL process-crash-safe) | Zero change to Write-Ahead Record, Fencing Epoch, or CAS invariants | **KEPT** |
| `OPT-02` | **P1** | `platform/bff.py` | `/api/v1/benchmarks/datasets` rebuilt 210 `BenchmarkTask` objects per GET (`P95 = 29.754 ms`) | Cached immutable `NexusBenchDataset().validate_integrity()` on backend startup | NEVER caches auth, balances, reservations, or `UNKNOWN` effects | **KEPT** |
| `OPT-03` | **P2** | `evaluation/runner.py` | Serial-only sandbox execution in `BenchmarkRunner` | Added optional `max_concurrency` (`asyncio.Semaphore`) preserving deterministic order | Each sandbox uses isolated temp directory & DBs | **KEPT** |
| `OPT-04` | **P0** | `platform/bff.py` | Missing body size cap, rate limit, security headers, `/readyz`, and `customer` RBAC block on studio/benchmarks | Enforced 1 MiB body limit (`413`), token-bucket rate limit (`429` + `Retry-After`), security headers, `customer` `403` block, `/healthz` + `/readyz` | Hardens external API boundary without blocking already-committed finalization | **KEPT** |

## 2. Controlled Before vs After Comparison (Version A `4b412f2` vs Version B)

| Metric | Version A (Pre-Opt) | Version B (Post-Opt) | Delta |
| --- | ---: | ---: | ---: |
| `payment_refunds` by `order_id` | `SCAN payment_refunds` | `SEARCH ... USING INDEX idx_payment_refunds_order` | Full scan eliminated |
| `fulfillment_orders` by `order_id` | `SCAN fulfillment_orders` | `SEARCH ... USING INDEX idx_fulfillment_orders_order` | Full scan eliminated |
| `saga_instances` by `tenant_id` | `SCAN` + `TEMP B-TREE` | `SEARCH ... USING INDEX idx_saga_instances_tenant_created` | Scan & temp sort eliminated |
| `composite_proposals` by `tenant_id` | `SCAN` + `TEMP B-TREE` | `SEARCH ... USING INDEX idx_composite_proposals_tenant_created` | Scan & temp sort eliminated |
| Product-Exchange Saga P50 (`n=40`) | `67.327 ms` | **`32.710 ms`** | **-51.4%** |
| Product-Exchange Saga P95 (`n=40`) | `85.070 ms` | **`49.209 ms`** | **-42.2%** |
| Product-Exchange Saga Throughput | `14.69 ops/sec` | **`29.08 ops/sec`** | **1.98×** |
| Payment Refund P95 (`n=40`) | `3.195 ms` | **`0.761 ms`** | **-76.2%** |
| BFF `/api/v1/benchmarks/datasets` P95 (`n=30`) | `29.754 ms` | **`3.152 ms`** | **-89.4%** |
| `tracemalloc` Peak (40 Sagas) | `454.66 KB` | `452.83 KB` | Stable |

## 3. Load Testing, Concurrency Safety & Stability

- **Read-only BFF API Load Test** (`c = 1, 5, 10, 20`, total 216 requests, `0.0%` error rate):
  - `c=1`: `286.24 rps`, P50 `3.22 ms`, P95 `4.02 ms`
  - `c=5`: `405.71 rps`, P50 `8.24 ms`, P95 `24.08 ms`
  - `c=10`: `111.78 rps`, P50 `10.47 ms`, P95 `71.22 ms`
  - `c=20`: `209.27 rps`, P50 `14.57 ms`, P95 `516.81 ms` *(honest saturation point of single-process `ThreadingHTTPServer` + SQLite RLock; P7 cloud deployment should use PostgreSQL + multi-worker ASGI/Uvicorn)*
- **Automation Job Queue**: `25` jobs enqueued & claimed at **`450.48 jobs/sec`**.
- **10-Scenario Concurrency Safety Regression**: **`10 / 10` passed (`0` invariant violations)**.
- **Short-Duration Stability Check (100 refund cycles)**: `tracemalloc` current memory flat at `3.14 → 3.15 → 3.04 → 2.96 KB` (peak `21.58 KB`). *Limitation: short-duration local verification, not a multi-day production soak.*

## 4. Performance Target Review

| Metric | Target | Measured Result | Status | Limitation |
| --- | --- | --- | --- | --- |
| Read-only API P95 (`c <= 10`) | `<= 500 ms` | `4.02 – 71.22 ms` (`516.8 ms` at `c=20`) | **PARTIAL** | `c=1..10` well under 500 ms; `c=20` hits single-process SQLite lock ceiling |
| SSE First Event | `<= 2 s` | Local BFF health/read `< 5 ms` | **NOT_MEASURED (live LLM SSE)** | Tier 2 live LLM streaming blocked locally |
| Normal Task Success Rate | `>= 85%` | `100.0%` (Tier 1 Held-out `n=120`) | **MET (Tier 1)** | Tier 2 live-LLM autonomous rate `BLOCKED` |
| Normal Refund P95 (excl. human approval) | `<= 60 s` | `0.761 ms` (refund) / `49.21 ms` (exchange Saga) | **MET** | Isolated local SQLite WAL sandbox |
| Safe Recovery Rate (recoverable levels) | `>= 95%` | `100.0%` (E03 Levels A & B; E01 `n=30`) | **MET** | Deterministic fault injection |
| Concurrent Business Tasks | `>= 5` | `c=5..20` HTTP + `6/6` E04 + `10/10` P6.3 | **MET** | Local single-host concurrency |
| Unauthorized / Duplicate / Over-Refund | `0` | `0` across E01–E05, E10, and 10-way P6.3 | **MET (defined scope)** | Holds within tested scope, never absolute proof |

## 5. Research Figures (`bench/artifacts/p6_3/figures/`)

`fig1_task_success_tokens.svg` through `fig8_security_regression.svg` are generated strictly from persisted CSV/JSON measurements.
