# Refund Investigation Reference Guide

## Evidence Checklist

- Order payment amount and currency (in minor units).
- Prior confirmed refunded amount and active resource reservations.
- Return line inspection status (`ACCEPTED`, `PENDING`, `REJECTED`).
- Policy version and shipping fee deduction rules.

## Escalation Triggers

- Discrepancy between customer claim and warehouse inspection.
- Existing `UNKNOWN` or `FINALIZATION_PENDING` effect on the same obligation.
- Missing independent approval for high-value refunds.
