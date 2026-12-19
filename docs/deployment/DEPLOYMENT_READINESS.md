# Nexus Platform v1.0 — Deployment Readiness & P7 Resource Sizing

## 1. Pre-Deployment Checklist

- **Environment Template**: `.env.example` (zero hardcoded secrets; explicit `NEXUS_ENV=sandbox` guard for demo auth switch).
- **Liveness & Readiness Probes**:
  - `GET /healthz` → `200 {"status": "ok", "platform_version": "1.0.0"}`
  - `GET /readyz` → `200` iff all 6 persisted stores (`orders`, `payment`, `inventory`, `fulfillment`, `saga`, `automation`) pass live `SELECT 1`, else `503`.
- **Local CI Gate**: `python scripts/ci_check.py` runs secret scan, `ruff`, `mypy`, and `pytest`.
- **Database Migration & Rollback Safety**:
  - All P6.3 SQLite indexes use `CREATE INDEX IF NOT EXISTS` (idempotent forward migration, zero table rewrite locks).
  - Java Commerce PostgreSQL migrations live under `applications/commerce/src/main/resources/db/migration/` (Flyway forward-only).
  - **Rollback Invariant**: Application rollback MUST NEVER drop `effect_ledger`, `saga_instances`, or unresolved `UNKNOWN` records; use forward-fix migrations only.

## 2. Evidence-Based P7 Cloud Resource Recommendations

Based on P6.3 measurements (peak Python heap `< 50 MB` under load, Saga throughput `29 ops/sec` per SQLite process, BFF saturation at `c=20` single-process):
- **Web BFF / Agent Harness**: 2× containers, `1 vCPU / 1 GiB RAM` each behind reverse proxy with SSE buffering disabled (`X-Accel-Buffering: no`).
- **Java Commerce Transaction Engine**: 2× containers, `1 vCPU / 1 GiB RAM` (`-Xmx512m`), HikariCP `maximumPoolSize=10`.
- **PostgreSQL**: Managed single-region `2 vCPU / 4 GiB RAM` with WAL backups enabled (`RPO=0` target for committed authoritative records).
- **No Paid Cloud Resources Created in P6.3**: Zero AWS/GCP resources provisioned during P6.3.
