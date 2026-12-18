ALTER TABLE refunds
    DROP CONSTRAINT IF EXISTS refunds_status_check,
    DROP CONSTRAINT IF EXISTS refunds_tenant_payment_id_idempotency_key_key;

ALTER TABLE refunds
    ADD COLUMN idempotency_enforced boolean NOT NULL DEFAULT true,
    ADD COLUMN visible_after timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN idempotency_expires_at timestamptz,
    ADD COLUMN pending_queries_remaining integer NOT NULL DEFAULT 0;

ALTER TABLE refunds
    ADD CONSTRAINT refunds_status_check CHECK (status IN ('PENDING', 'COMPLETED'));

CREATE UNIQUE INDEX refunds_idempotency_enforced
    ON refunds(tenant, payment_id, idempotency_key)
    WHERE idempotency_enforced;

CREATE INDEX refunds_idempotency_lookup
    ON refunds(tenant, idempotency_key);
