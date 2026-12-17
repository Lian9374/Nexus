ALTER TABLE order_items
    ADD COLUMN reserved_minor bigint NOT NULL DEFAULT 0;

ALTER TABLE order_items
    DROP CONSTRAINT IF EXISTS order_items_check;

ALTER TABLE order_items
    ADD CONSTRAINT order_items_refund_balance_check
        CHECK (0 <= refunded_minor AND 0 <= reserved_minor
            AND refunded_minor + reserved_minor <= refundable_minor
            AND refundable_minor <= paid_minor);

ALTER TABLE transaction_effects
    DROP CONSTRAINT IF EXISTS transaction_effects_attempt_count_check,
    DROP CONSTRAINT IF EXISTS transaction_effects_check,
    DROP CONSTRAINT IF EXISTS transaction_effects_check1;

ALTER TABLE transaction_effects
    ADD COLUMN operation_type text NOT NULL DEFAULT 'REFUND',
    ADD COLUMN resource_reference text NOT NULL DEFAULT '',
    ADD COLUMN local_finalization_state text NOT NULL DEFAULT 'NOT_STARTED',
    ADD COLUMN execution_owner text,
    ADD COLUMN ownership_epoch bigint NOT NULL DEFAULT 0,
    ADD COLUMN lease_expires_at timestamptz,
    ADD COLUMN response_evidence_ref text;

UPDATE transaction_effects e
SET resource_reference = 'order:' || i.order_id || '/item:' || i.item_id,
    local_finalization_state = CASE
        WHEN e.status IN ('COMMITTED', 'FAILED', 'NO_EFFECT_CONFIRMED') THEN 'COMPLETED'
        ELSE 'NOT_STARTED'
    END,
    ownership_epoch = CASE WHEN e.attempt_count > 0 THEN 1 ELSE 0 END
FROM business_intents i
WHERE i.tenant = e.tenant AND i.id = e.intent_id;

ALTER TABLE transaction_effects
    ADD CONSTRAINT transaction_effects_attempt_count_nonneg CHECK (attempt_count >= 0),
    ADD CONSTRAINT transaction_effects_ownership_epoch_nonneg CHECK (ownership_epoch >= 0),
    ADD CONSTRAINT transaction_effects_operation_check CHECK (operation_type = 'REFUND'),
    ADD CONSTRAINT transaction_effects_local_finalization_check
        CHECK (local_finalization_state IN ('NOT_STARTED', 'IN_PROGRESS', 'PENDING', 'COMPLETED')),
    ADD CONSTRAINT transaction_effects_state_invariants CHECK (
        (status = 'PREPARED' AND certainty = 'NOT_ATTEMPTED' AND local_finalization_state = 'NOT_STARTED' AND external_refund_id IS NULL)
        OR (status = 'EXECUTING' AND certainty = 'UNKNOWN' AND attempt_count >= 1 AND ownership_epoch >= 1 AND external_refund_id IS NULL)
        OR (status = 'EXTERNAL_CONFIRMED' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state IN ('NOT_STARTED', 'PENDING'))
        OR (status = 'FINALIZING' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state = 'IN_PROGRESS')
        OR (status = 'FINALIZATION_PENDING' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state = 'PENDING')
        OR (status = 'COMMITTED' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state = 'COMPLETED')
        OR (status IN ('UNKNOWN', 'RECONCILIATION_REQUIRED') AND certainty = 'UNKNOWN' AND attempt_count >= 1 AND external_refund_id IS NULL)
        OR (status IN ('FAILED', 'NO_EFFECT_CONFIRMED') AND certainty = 'NO_EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NULL AND local_finalization_state = 'COMPLETED')
    );

DROP INDEX IF EXISTS transaction_order_active;
CREATE UNIQUE INDEX transaction_order_active ON transaction_effects(tenant, order_id)
    WHERE status IN ('PREPARED', 'EXECUTING', 'EXTERNAL_CONFIRMED', 'FINALIZING', 'FINALIZATION_PENDING', 'UNKNOWN', 'RECONCILIATION_REQUIRED');

CREATE INDEX transaction_effects_recovery ON transaction_effects(tenant, status, updated_at);

CREATE TABLE execution_attempts (
    tenant text NOT NULL,
    attempt_id text NOT NULL,
    effect_id text NOT NULL,
    attempt_number integer NOT NULL CHECK (attempt_number >= 1),
    execution_owner text NOT NULL,
    ownership_epoch bigint NOT NULL CHECK (ownership_epoch >= 1),
    request_fingerprint char(64) NOT NULL,
    idempotency_key text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    dispatch_state text NOT NULL CHECK (dispatch_state IN (
        'CREATED', 'ACQUIRED', 'DISPATCH_POSSIBLE', 'CONFIRMED', 'REJECTED', 'OUTCOME_UNKNOWN'
    )),
    response_evidence_ref text,
    error_category text,
    outcome_certainty text NOT NULL CHECK (outcome_certainty IN (
        'NOT_ATTEMPTED', 'UNKNOWN', 'NO_EFFECT_CONFIRMED', 'EFFECT_CONFIRMED'
    )),
    PRIMARY KEY (tenant, attempt_id),
    UNIQUE (tenant, effect_id, attempt_number),
    UNIQUE (tenant, effect_id, ownership_epoch),
    FOREIGN KEY (tenant, effect_id) REFERENCES transaction_effects(tenant, id)
);

CREATE INDEX execution_attempts_effect ON execution_attempts(tenant, effect_id, attempt_number DESC);

CREATE TABLE resource_reservations (
    tenant text NOT NULL,
    reservation_id text NOT NULL,
    effect_id text NOT NULL,
    intent_id text NOT NULL,
    order_id text NOT NULL,
    item_id text NOT NULL,
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    currency char(3) NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0),
    status text NOT NULL CHECK (status IN ('RESERVED', 'CONSUMED', 'RELEASED', 'HELD_FOR_RECONCILIATION')),
    version bigint NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, reservation_id),
    UNIQUE (tenant, effect_id),
    FOREIGN KEY (tenant, effect_id) REFERENCES transaction_effects(tenant, id),
    FOREIGN KEY (tenant, intent_id) REFERENCES business_intents(tenant, id),
    FOREIGN KEY (tenant, order_id, item_id) REFERENCES order_items(tenant, order_id, id)
);

CREATE INDEX resource_reservations_order ON resource_reservations(tenant, order_id, item_id, status);

ALTER TABLE effect_events
    ADD COLUMN attempt_id text,
    ADD COLUMN owner_id text,
    ADD COLUMN ownership_epoch bigint,
    ADD COLUMN reservation_id text,
    ADD COLUMN certainty text,
    ADD COLUMN recovery_decision text;
