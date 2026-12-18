# Nexus Saga Orchestration & Commerce Platform v1.0 (P5.2)

## 1. Architecture & Independent Persistence Boundaries

To genuinely validate distributed Saga orchestration (rather than a single local DB transaction), Commerce Platform v1.0 separates persistence across independent SQLite WAL transaction boundaries:
- **Inventory Service** (`inventory.sqlite3`): `inventory_items` + `inventory_reservations` (`UNIQUE(business_operation_id)`, non-negative CHECK constraints, CAS updates).
- **Fulfillment Service** (`fulfillment.sqlite3`): `fulfillment_orders` (`UNIQUE(merchant_reference)`, optimistic `version` CAS for ship-vs-cancel and concurrent address updates).
- **Payment Sandbox** (`payment.sqlite3`): `order_payments` + `payment_refunds` (`UNIQUE(idempotency_key)`, paid-amount ceiling).
- **Order Service** (`orders.sqlite3`): `commerce_orders` + `commerce_exchanges` (local finalization + address PII redaction).
- **Saga Store** (`saga.sqlite3`): `composite_proposals`, `saga_instances` (`UNIQUE(business_identity)` + `ownership_epoch` fencing), `saga_steps` (`UNIQUE(saga_id, step_key)`), `saga_events`.

## 2. Orchestration-Based Saga Design

- **Forward Recovery**: When an external step times out after committing (`UNKNOWN`) or local finalization fails transiently (`WAITING_RETRY`), `reconcile_and_resume()` queries the authoritative provider by `merchant_reference` / `idempotency_key`, marks the step `CONFIRMED`, and finishes remaining steps forward without duplicating external writes or blindly releasing reserved stock.
- **Backward Compensation**: When a step deterministically fails (`ProviderConflictError`), earlier `CONFIRMED` steps with a registered `compensation_operation` (e.g. `INVENTORY_RESERVE` → `INVENTORY_RELEASE`) are compensated in reverse order. Non-compensable pivots (e.g. `REFUND`, `ALLOCATED` stock) and `UNKNOWN` steps are NEVER blindly compensated and escalate to `MANUAL_REVIEW_REQUIRED`.
- **Trade-off**: Orchestration-based Saga was chosen over choreography for centralized observability, deterministic Agent Run / Intent / Effect lineage, and straightforward P5.3 Web Console visualization.
