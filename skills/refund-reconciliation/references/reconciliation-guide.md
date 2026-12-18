# Capability-Aware Reconciliation Quick Reference

- **Level A (Idempotency + Query)**: Query first; finalize if confirmed; safe retry with original key only when policy allows.
- **Level B (Idempotency Only)**: Retry only with exact original idempotency key and payload within retention window.
- **Level C (Query Only)**: Query status; NEVER blind-retry without idempotency guarantees.
- **Level D (Opaque Provider)**: Never auto-retry; hold reservation and escalate to manual review.
