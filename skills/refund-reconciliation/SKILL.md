---
name: refund-reconciliation
description: Inspect UNKNOWN or FINALIZATION_PENDING refund effects, verify provider capability level, and guide safe reconciliation or human handoff.
---

# Refund Reconciliation

Use this skill when a refund transaction is in `UNKNOWN`, `RECONCILIATION_REQUIRED`, or `FINALIZATION_PENDING` state.

## Reconciliation workflow

1. Inspect the authoritative Effect Ledger state and execution attempts.
2. Check the provider capability contract (Level A/B/C/D).
3. If external status is `UNKNOWN`, never issue a new refund or generate a new idempotency key.
4. Trigger deterministic reconciliation query when supported by provider capabilities.
5. If evidence confirms external success (`EFFECT_CONFIRMED`), complete local finalization only.
6. If evidence is conflicting, provider is opaque (Level D), or recovery budget is exhausted, escalate to manual review.

## Safety rules

- `UNKNOWN` is never treated as `FAILED`.
- `NOT_FOUND` does not prove `NO_EFFECT_CONFIRMED`.
- Only the deterministic Transaction Engine and Recovery Policy Engine may authorize retries.
