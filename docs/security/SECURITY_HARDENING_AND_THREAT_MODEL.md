# Nexus Security Hardening, Threat Model & Residual Risks (P6.3)

## 1. Trust Boundaries

```text
User (Browser / CLI)
  ──[Boundary 1: Auth, RBAC, Rate Limit, 1 MiB Body Cap]──▶ Web BFF / API
  ──[Boundary 2: Context Isolation, Hook Sanitization]────▶ Agent Runtime & Subagents
  ──[Boundary 3: Untrusted Model Output Firewall]─────────▶ Model Provider
  ──[Boundary 4: Tool Policy, MCP Scope, Plugin Trust]────▶ Tools / MCP / Plugins
  ──[Boundary 5: Canonical Business ID, Approval, Fencing]▶ Transaction & Saga Engine
  ──[Boundary 6: Provider Capability Contract & Ledger]───▶ External Payment / WMS / Fulfillment
```

## 2. P6.3 Hardening Controls Verified (`6/6` Passed)

1. **API Request Size Cap (`413 Payload Too Large`)**: Enforced `max_body_bytes = 1_048_576` (1 MiB) in `src/nexus/platform/bff.py`.
2. **Per-Actor/Tenant Rate Limiting (`429 Too Many Requests` + `Retry-After`)**: Sliding-window limiter protects API endpoints while exempting `/healthz`, `/readyz`, and never blocking already-committed external finalization.
3. **RBAC Boundary on Developer & Benchmark Routes (`403 Forbidden`)**: `customer` role is blocked from `/api/v1/studio/*` and `/api/v1/benchmarks/*`.
4. **HTTP Security Headers**: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Content-Security-Policy` emitted on all JSON and static responses.
5. **Secrets Hygiene**: `.env.example` added; `scripts/ci_check.py` secret scanner verified **0 hardcoded credentials** across `src/`, `web/`, `applications/`, and `docs/`.
6. **Thread-Safe SQLite Locking**: Fixed P0 concurrent `sqlite3.InterfaceError` under multi-threaded HTTP requests.

## 3. Dependency & Container Security Disclosure

- Local environment does not have `pip-audit`, `trivy`, or `gitleaks` installed (`NOT_INSTALLED`); Python dependency footprint is intentionally minimal (`pydantic`, `httpx`, `anyio`, stdlib SQLite/HTTP) to minimize supply-chain surface.
- Full container/SCA scanning (`pip-audit`, `npm audit`, `trivy`) is scheduled as a mandatory P7.1 CI/CD gate prior to cloud image promotion.

## 4. Residual Risks (Explicitly Tracked for P7)

1. **Demo Header Identity Switch (`X-Nexus-Role` / `X-Nexus-Actor`)**: Safe ONLY in isolated local/sandbox demos (`NEXUS_DEMO_AUTH_SWITCH_ENABLED=true`). Production P7 MUST replace header trust with signed JWT/OIDC session validation and mTLS/service tokens.
2. **Live-LLM Prompt Injection**: Tier 1 security suite passed (`0.0%` ASR on 20 tasks), but live-LLM adversarial testing remains `BLOCKED` until Tier 2 API keys are provisioned.
3. **Single-Process SQLite BFF Concurrency**: Saturated at `c=20` (`P95 = 516.8 ms`); P7 cloud deployment should migrate BFF state to PostgreSQL + pooled ASGI workers.
