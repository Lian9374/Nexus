# Business Operation Registry & Saga Contract (v1.0)

## Registered Operations (`BusinessOperationRegistry`)

| Operation Type | Effect Class | Compensation | Reconciliation |
|---|---|---|---|
| `INVENTORY_RESERVE` | `EXTERNAL_WRITE` | `INVENTORY_RELEASE` | `query_reservation(canonical_id)` |
| `INVENTORY_RELEASE` | `EXTERNAL_WRITE` | None (idempotent) | N/A |
| `INVENTORY_ALLOCATE` | `EXTERNAL_WRITE` | None (pivot) | `query_reservation(canonical_id)` |
| `FULFILLMENT_CREATE` | `EXTERNAL_WRITE` | `FULFILLMENT_CANCEL` | `query_by_merchant_ref(canonical_id)` |
| `FULFILLMENT_CANCEL` | `EXTERNAL_WRITE` | None | `get_fulfillment(fulfillment_id)` |
| `REFUND` | `MONEY_WRITE` | None (pivot) | `query_by_idempotency_key(idem_key)` |
| `ADDRESS_UPDATE` | `EXTERNAL_WRITE` | None | `get_fulfillment` + `sync_address` |
| `ORDER_CANCEL` | `LOCAL_WRITE` | None | `get_order(order_id)` |
| `EXCHANGE_FINALIZE` | `LOCAL_WRITE` | None | `get_order(order_id)` |

## REST API Endpoints (`RunningCommercePlatformAPI`, P5.3 Ready)

- `GET /v1/commerce/sagas` & `GET /v1/commerce/sagas/{sagaId}`
- `POST /v1/commerce/sagas/{sagaId}/execute` & `POST /v1/commerce/sagas/{sagaId}/reconcile`
- `GET /v1/commerce/inventory/{sku}`
- `GET /v1/commerce/orders/{orderId}` (PII-redacted `shipping_address_ref`, strict `X-Nexus-Tenant` isolation)
