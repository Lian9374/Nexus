---
name: order-cancellation
description: Verify order cancellation rules, fulfillment shipping status, and inventory release before proposing cancellation.
---

# Order Cancellation

1. Verify order payment status and current fulfillment status.
2. Confirm whether the fulfillment order is still in a cancellable stage (`CREATED` or `READY_TO_SHIP`).
3. Never issue a refund before fulfillment cancellation is atomically confirmed.
4. Generate a cancellation proposal and obtain trusted user approval before starting the Saga.
