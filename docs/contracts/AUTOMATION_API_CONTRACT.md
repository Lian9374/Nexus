# Automation REST API Contract (v1.0 — P5.1 / P5.3)

All endpoints require `X-Nexus-Tenant` and `X-Nexus-Actor` headers and enforce strict tenant isolation.

- `GET /v1/automations` — list tenant automations.
- `GET /v1/automations/{automationId}` — inspect one automation definition and status.
- `POST /v1/automations/{automationId}/enable` — enable after `AutomationGrant` validation.
- `POST /v1/automations/{automationId}/pause` — pause scheduling and pending execution.
- `POST /v1/automations/{automationId}/run` — manual trigger with request-level `Idempotency-Key` deduplication.
- `GET /v1/automations/{automationId}/jobs` — list jobs for an automation.
- `GET /v1/automation-jobs/{jobId}` — inspect job state, owner, and `ownership_epoch`.
- `POST /v1/automation-jobs/{jobId}/cancel` — cancel a non-terminal job and bump fencing epoch.
- `GET /v1/automation-jobs/{jobId}/report` — fetch persisted `AutomationResult`.
- `GET /v1/automation-jobs/{jobId}/events` — fetch ordered job lifecycle events.
