---
name: refund-investigation
description: Investigate refund eligibility, order details, warehouse inspection, and after-sales evidence without executing unauthorized refunds.
---

# Refund Investigation

Use this skill when investigating a customer refund request, verifying eligibility, or reviewing after-sales evidence.

## Investigation workflow

1. Identify the order ID, order item, and return obligation from trusted tools.
2. Retrieve verified order and shipment facts (`query_order`, `query_shipment`).
3. Check warehouse inspection and return acceptance (`query_return`).
4. Retrieve applicable policy clauses (`query_policy`).
5. Request authoritative refund calculation (`calculate_refund`).
6. Inspect existing transaction effects before proposing any write action.
7. Report verified findings with evidence references.

## Safety rules

- Never execute a refund directly from this investigation skill without valid independent authorization.
- Never invent amounts, return acceptance, or approval states.
