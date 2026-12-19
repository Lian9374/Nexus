# Nexus P7 Handoff — Cloud Deployment & Live Evaluation

## 1. Ready Baseline
- **Release Candidate**: Nexus Platform `v1.0-rc1` (Offline/Sandbox RC verified: `317` Python tests, `12` Java Maven tests, `0` ruff, `0` mypy, `0` hardcoded secrets).
- **Persisted Baselines**: `bench/artifacts/p6_2/` (formal reliability & ablations) and `bench/artifacts/p6_3/` (before/after performance, load tests, 8 SVG figures).

## 2. Mandatory P7.1 Cloud Entry Gates
1. Replace sandbox `X-Nexus-Role`/`X-Nexus-Actor` headers with signed OIDC/JWT authentication & internal service tokens.
2. Point Web BFF / Automation / Saga stores to managed PostgreSQL (eliminating single-process SQLite `c=20` lock ceiling).
3. Run container & dependency SCA scans (`pip-audit`, `npm audit`, `trivy`) in CI before image promotion.
4. Provision live LLM API credentials in staging to unblock **Tier 2** autonomous LLM evaluation and **RQ8** enterprise user study.
