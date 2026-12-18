---
name: order-audit
description: Audit order history, payment status, refund ledger consistency, and potential duplicate refund obligations.
---

# Order Audit

Use this skill to verify order integrity and audit refund history.

## Audit steps

1. Fetch order items, payment totals, and existing refund records.
2. Verify that `confirmed_refunded + reserved_refund <= paid_amount`.
3. Identify any pending or conflicting business intents tied to the order.
4. Summarize audit findings clearly without modifying business records.
