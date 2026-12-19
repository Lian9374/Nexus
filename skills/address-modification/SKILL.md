---
name: address-modification
description: Verify shipping address modification eligibility, fulfillment version CAS, and PII privacy safeguards before updating delivery address.
---

# Address Modification

1. Check fulfillment status (`CREATED` or `READY_TO_SHIP` only) and record `expected_fulfillment_version`.
2. Obtain explicit user confirmation of the new synthetic/verified shipping address.
3. Never write full personal addresses into cross-session long-term memory or unmasked traces.
