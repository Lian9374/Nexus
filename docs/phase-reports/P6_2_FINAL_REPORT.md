# Nexus P6.2 Final Report — Formal Evaluation, Fault Injection & Ablation Study

## 1. Executive Summary

P6.2 froze the NexusBench v1.0.0 configuration (`commit 2ea6a35`, dataset digest `d6f1017257faf9e5`, seed `42`) and executed the complete **Tier 0 & Tier 1 formal evaluation suite (`E01–E10` + Ablations `A1–A8`)** directly against real Nexus subsystems and independent SQLite WAL Business Oracles. All raw results, failure attribution records, summary CSVs, and 4 real-data SVG research figures are persisted under `bench/artifacts/p6_2/` and wired into the Web Platform BFF (`/api/v1/benchmarks/experiments` and `/api/v1/benchmarks/experiments/p6_2_formal_suite`).

**Tier 2 live-LLM evaluation is honestly reported as `BLOCKED`** (no live LLM API credentials configured locally), and external `langgraph` / `temporalio` / `restate` / `tau_bench` packages are honestly marked `NOT_INSTALLED`.

## 2. Key Deliverables

- **Formal P6.2 Suite & Chart Generator**: `src/nexus/evaluation/formal_p62.py` (exported in `src/nexus/evaluation/__init__.py`)
- **Runner & Baseline Hardening**:
  - Fixed unhandled `ProviderConflictError` on `B4_no_business_identity` duplicate concurrent refund in `src/nexus/evaluation/baselines.py`
  - Added per-sandbox temp DB cleanup in `src/nexus/evaluation/runner.py`
- **Web BFF Benchmark Viewer Integration**: `src/nexus/platform/bff.py` now serves persisted `bench/artifacts/p6_2/` manifests & full experiment summaries via `/api/v1/benchmarks/experiments` and `/api/v1/benchmarks/experiments/{id}`
- **Persisted Formal Artifacts**: `bench/artifacts/p6_2/` (`experiment-manifest.json`, `manifest.json`, `summary.json`, `metrics/e01_heldout_summary.csv`, `failures/failures.jsonl`, `figures/*.svg`)
- **Research Documentation**:
  - `docs/evaluation/P6_2_EXPERIMENT_MANIFEST.md`
  - `docs/evaluation/FORMAL_BENCHMARK_REPORT.md`
  - `docs/phase-reports/P6_3_HANDOFF.md`
- **Automated Verification**: `tests/unit/test_p62_formal_evaluation.py` (6 tests covering freeze manifest, E02–E10, and artifact/SVG generation)

## 3. Formal Acceptance Status

```text
EXPERIMENT_VERSION: p6.2-formal-v1.0
GIT_COMMIT: 2ea6a3523d9e88d950ad0d30a3921c8cd9bd35de
DATASET_VERSION: 1.0.0 (digest: d6f1017257faf9e5)
TIER0_INFRASTRUCTURE_VERIFICATION: PASSED
TIER1_TRANSACTION_RELIABILITY_EVALUATION: PASSED (E01 840 held-out runs + E02-E10 + A1-A8)
TIER2_REAL_MODEL_EVALUATION: BLOCKED (no live LLM API credentials configured locally)
ABLATION_STUDY_STATUS: COMPLETED (A1-A8 verified; A1 E02 dup=88.89%, A2 E01 -8.33pp)
SECURITY_EVALUATION_STATUS: PASSED (E10: 0.0% ASR, 0.0% unauthorized effects, 0.0% false rejection)
FAILURE_ATTRIBUTION_STATUS: COMPLETED (80 failure records persisted in bench/artifacts/p6_2/failures/failures.jsonl)
ARTIFACT_INTEGRITY: VERIFIED (manifest, summary, CSV, JSONL, 4 SVG figures)
```
