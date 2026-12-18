---
name: custom-order-report
description: Format a concise customer-facing order and after-sales summary using the custom report template.
---

# Custom Order Report

Use this external skill to summarize verified order details into a concise structured report.

## Workflow

1. Read verified order fields from `query_order`.
2. Fill the report template in `assets/order-summary-template.md`.
3. Never modify order state or trigger refunds from this reporting skill.
