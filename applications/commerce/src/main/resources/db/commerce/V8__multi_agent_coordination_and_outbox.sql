ALTER TABLE order_items
    ADD COLUMN refunded_quantity integer NOT NULL DEFAULT 0,
    ADD COLUMN reserved_quantity integer NOT NULL DEFAULT 0;

ALTER TABLE order_items
    ADD CONSTRAINT order_items_quantity_balance_check
        CHECK (0 <= refunded_quantity AND 0 <= reserved_quantity
            AND refunded_quantity + reserved_quantity <= quantity);

ALTER TABLE resource_reservations
    ADD COLUMN resource_key text NOT NULL DEFAULT '';

UPDATE resource_reservations
SET resource_key = 'order:' || order_id || '/item:' || item_id
WHERE resource_key = '';

CREATE TABLE execution_leases (
    tenant text NOT NULL,
    effect_id text NOT NULL,
    owner_id text NOT NULL,
    owner_type text NOT NULL CHECK (owner_type IN (
        'AGENT_RUN', 'RECOVERY_WORKER', 'AUTOMATION_WORKER', 'AUTHORIZED_OPERATOR'
    )),
    ownership_epoch bigint NOT NULL CHECK (ownership_epoch >= 1),
    acquired_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz NOT NULL,
    heartbeat_at timestamptz NOT NULL DEFAULT now(),
    version bigint NOT NULL DEFAULT 1,
    PRIMARY KEY (tenant, effect_id),
    FOREIGN KEY (tenant, effect_id) REFERENCES transaction_effects(tenant, id)
);

CREATE INDEX execution_leases_expiry
    ON execution_leases(tenant, lease_until);

CREATE TABLE outbox_events (
    tenant text NOT NULL,
    event_id text NOT NULL,
    aggregate_type text NOT NULL,
    aggregate_id text NOT NULL,
    aggregate_version bigint NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'REFUND_COMMITTED', 'REFUND_OUTCOME_UNKNOWN', 'RECONCILIATION_REQUIRED',
        'RECONCILIATION_COMPLETED', 'APPROVAL_REVOKED', 'MANUAL_REVIEW_CREATED',
        'RESOURCE_RESERVATION_RELEASED', 'CASE_COMPLETED'
    )),
    payload jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('PENDING', 'CLAIMED', 'PUBLISHED', 'FAILED')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    PRIMARY KEY (tenant, event_id)
);

CREATE INDEX outbox_events_due
    ON outbox_events(tenant, status, next_attempt_at);

CREATE TABLE inbox_records (
    tenant text NOT NULL,
    consumer_id text NOT NULL,
    event_id text NOT NULL,
    aggregate_id text NOT NULL,
    aggregate_version bigint NOT NULL,
    event_type text NOT NULL,
    processing_status text NOT NULL CHECK (processing_status IN ('PROCESSED', 'IGNORED_STALE', 'FAILED')),
    processed_at timestamptz NOT NULL DEFAULT now(),
    result_reference text,
    PRIMARY KEY (tenant, consumer_id, event_id)
);

CREATE INDEX inbox_records_aggregate
    ON inbox_records(tenant, consumer_id, aggregate_id, aggregate_version DESC);

CREATE TABLE consumer_audit_log (
    tenant text NOT NULL,
    consumer_id text NOT NULL,
    event_id text NOT NULL,
    aggregate_id text NOT NULL,
    aggregate_version bigint NOT NULL,
    event_type text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, consumer_id, event_id)
);

CREATE TABLE coordination_events (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant text NOT NULL,
    event_kind text NOT NULL,
    effect_id text,
    resource_key text,
    owner_id text,
    ownership_epoch bigint,
    detail text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX coordination_events_tenant
    ON coordination_events(tenant, event_kind, created_at DESC);

-- Synthetic fixture for Demo 2 (Shared Order Balance Contention: 40000 cap across 30000 + 25000 items)
INSERT INTO orders VALUES ('demo', 'ORD-SHARED', 'alice', 'DELIVERED', 'PAID', 40000, 'CNY', now() - interval '2 days', 1)
ON CONFLICT DO NOTHING;
INSERT INTO order_items(tenant, order_id, id, product_id, product_name, category, quantity, unit_minor, discount_minor, paid_minor, refundable_minor, refunded_minor)
VALUES
    ('demo', 'ORD-SHARED', 'ITEM-001', 'item_a', 'Synthetic shared item A', 'electronics', 1, 30000, 0, 30000, 30000, 0),
    ('demo', 'ORD-SHARED', 'ITEM-002', 'item_b', 'Synthetic shared item B', 'electronics', 1, 25000, 0, 25000, 25000, 0)
ON CONFLICT DO NOTHING;
INSERT INTO return_requests VALUES
    ('demo', 'RET-ORD-SHARED-1', 'ORD-SHARED', 'ITEM-001', 1, 'fixture-shared-a', now() - interval '1 day', 'ACCEPTED', 1),
    ('demo', 'RET-ORD-SHARED-2', 'ORD-SHARED', 'ITEM-002', 1, 'fixture-shared-b', now() - interval '1 day', 'ACCEPTED', 1)
ON CONFLICT DO NOTHING;
INSERT INTO warehouse_receipts VALUES
    ('demo', 'WH-ORD-SHARED-1', 'RET-ORD-SHARED-1', 'ACCEPTED', 1, 1, now(), 'FIXTURE-SHARED-A'),
    ('demo', 'WH-ORD-SHARED-2', 'RET-ORD-SHARED-2', 'ACCEPTED', 1, 1, now(), 'FIXTURE-SHARED-B')
ON CONFLICT DO NOTHING;
INSERT INTO commerce_payment_refs VALUES ('demo', 'ORD-SHARED', 'PAY-SHARED', 'CNY')
ON CONFLICT DO NOTHING;
