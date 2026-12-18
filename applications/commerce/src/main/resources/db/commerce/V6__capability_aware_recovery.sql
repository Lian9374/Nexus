ALTER TABLE transaction_effects
    DROP CONSTRAINT IF EXISTS transaction_effects_state_invariants;

ALTER TABLE transaction_effects
    ADD COLUMN capability_version text NOT NULL DEFAULT 'v1',
    ADD COLUMN provider_account_ref text NOT NULL DEFAULT 'demo-sandbox-acct',
    ADD COLUMN policy_version text NOT NULL DEFAULT 'recovery-policy-v1',
    ADD COLUMN reconciliation_attempts integer NOT NULL DEFAULT 0 CHECK (reconciliation_attempts >= 0),
    ADD COLUMN provider_calls integer NOT NULL DEFAULT 0 CHECK (provider_calls >= 0),
    ADD COLUMN recovery_started_at timestamptz,
    ADD COLUMN manual_review_id text;

ALTER TABLE transaction_effects
    ADD CONSTRAINT transaction_effects_state_invariants CHECK (
        (status = 'PREPARED' AND certainty = 'NOT_ATTEMPTED' AND local_finalization_state = 'NOT_STARTED' AND external_refund_id IS NULL)
        OR (status = 'EXECUTING' AND certainty = 'UNKNOWN' AND attempt_count >= 1 AND ownership_epoch >= 1 AND external_refund_id IS NULL)
        OR (status = 'EXTERNAL_CONFIRMED' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state IN ('NOT_STARTED', 'PENDING'))
        OR (status = 'FINALIZING' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state = 'IN_PROGRESS')
        OR (status = 'FINALIZATION_PENDING' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state = 'PENDING')
        OR (status = 'COMMITTED' AND certainty = 'EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NOT NULL AND local_finalization_state = 'COMPLETED')
        OR (status IN ('UNKNOWN', 'RECONCILIATION_REQUIRED') AND certainty IN ('UNKNOWN', 'NOT_FOUND', 'PROVIDER_PENDING') AND attempt_count >= 1 AND external_refund_id IS NULL)
        OR (status = 'MANUAL_REVIEW_REQUIRED' AND certainty IN ('UNKNOWN', 'NOT_FOUND', 'PROVIDER_PENDING', 'CONFLICT') AND attempt_count >= 1 AND external_refund_id IS NULL)
        OR (status IN ('FAILED', 'NO_EFFECT_CONFIRMED') AND certainty = 'NO_EFFECT_CONFIRMED' AND attempt_count >= 1 AND external_refund_id IS NULL AND local_finalization_state = 'COMPLETED')
    );

DROP INDEX IF EXISTS transaction_order_active;
CREATE UNIQUE INDEX transaction_order_active ON transaction_effects(tenant, order_id)
    WHERE status IN (
        'PREPARED', 'EXECUTING', 'EXTERNAL_CONFIRMED', 'FINALIZING',
        'FINALIZATION_PENDING', 'UNKNOWN', 'RECONCILIATION_REQUIRED', 'MANUAL_REVIEW_REQUIRED'
    );

CREATE TABLE reconciliation_evidence (
    tenant text NOT NULL,
    evidence_id text NOT NULL,
    effect_id text NOT NULL,
    provider_id text NOT NULL,
    provider_account_ref text NOT NULL,
    evidence_type text NOT NULL CHECK (evidence_type IN (
        'ORIGINAL_RESPONSE', 'PROVIDER_STATUS_QUERY', 'WEBHOOK', 'MANUAL_VERIFICATION', 'PERSISTED_RESULT'
    )),
    source_reference text NOT NULL,
    merchant_reference text,
    external_transaction_id text,
    request_fingerprint char(64) NOT NULL,
    amount_minor bigint,
    currency char(3),
    provider_status text,
    observed_at timestamptz NOT NULL DEFAULT now(),
    verification_status text NOT NULL CHECK (verification_status IN (
        'VERIFIED', 'CONFLICT', 'REJECTED', 'NOT_FOUND', 'PENDING'
    )),
    certainty_classification text NOT NULL CHECK (certainty_classification IN (
        'EFFECT_CONFIRMED', 'NO_EFFECT_CONFIRMED', 'PROVIDER_PENDING', 'NOT_FOUND', 'UNKNOWN', 'CONFLICT'
    )),
    conflict_reason text,
    evidence_payload_ref text,
    event_id text,
    PRIMARY KEY (tenant, evidence_id),
    FOREIGN KEY (tenant, effect_id) REFERENCES transaction_effects(tenant, id)
);

CREATE INDEX reconciliation_evidence_effect
    ON reconciliation_evidence(tenant, effect_id, observed_at DESC);

CREATE UNIQUE INDEX reconciliation_evidence_webhook_dedup
    ON reconciliation_evidence(tenant, provider_id, event_id)
    WHERE event_id IS NOT NULL;

CREATE TABLE recovery_jobs (
    tenant text NOT NULL,
    job_id text NOT NULL,
    effect_id text NOT NULL,
    job_type text NOT NULL CHECK (job_type IN ('RECONCILE', 'SAFE_RETRY', 'FINALIZE_LOCAL')),
    status text NOT NULL CHECK (status IN (
        'PENDING', 'CLAIMED', 'RUNNING', 'WAITING_RETRY', 'COMPLETED', 'MANUAL_REVIEW', 'CANCELLED'
    )),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    write_attempt_count integer NOT NULL DEFAULT 0 CHECK (write_attempt_count >= 0),
    max_reconciliation_attempts integer NOT NULL DEFAULT 5 CHECK (max_reconciliation_attempts >= 1),
    max_write_attempts integer NOT NULL DEFAULT 2 CHECK (max_write_attempts >= 1),
    max_provider_calls integer NOT NULL DEFAULT 10 CHECK (max_provider_calls >= 1),
    next_execution_at timestamptz NOT NULL DEFAULT now(),
    deadline timestamptz NOT NULL DEFAULT (now() + interval '15 minutes'),
    owner_id text,
    lease_until timestamptz,
    ownership_epoch bigint NOT NULL DEFAULT 0 CHECK (ownership_epoch >= 0),
    policy_version text NOT NULL DEFAULT 'recovery-policy-v1',
    last_decision text,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, job_id),
    FOREIGN KEY (tenant, effect_id) REFERENCES transaction_effects(tenant, id)
);

CREATE UNIQUE INDEX recovery_jobs_active_effect
    ON recovery_jobs(tenant, effect_id)
    WHERE status IN ('PENDING', 'CLAIMED', 'RUNNING', 'WAITING_RETRY');

CREATE INDEX recovery_jobs_due
    ON recovery_jobs(tenant, status, next_execution_at);

CREATE TABLE manual_review_cases (
    tenant text NOT NULL,
    review_id text NOT NULL,
    case_id text,
    intent_id text NOT NULL,
    effect_id text NOT NULL,
    reason_code text NOT NULL,
    provider_capabilities jsonb NOT NULL,
    execution_attempt_refs jsonb NOT NULL,
    evidence_refs jsonb NOT NULL,
    reservation_state text NOT NULL,
    assigned_actor text,
    review_status text NOT NULL CHECK (review_status IN (
        'OPEN', 'RESOLVED_CONFIRMED', 'RESOLVED_NO_EFFECT', 'CLOSED'
    )),
    resolution_note text,
    resolved_by text,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    PRIMARY KEY (tenant, review_id),
    FOREIGN KEY (tenant, intent_id) REFERENCES business_intents(tenant, id),
    FOREIGN KEY (tenant, effect_id) REFERENCES transaction_effects(tenant, id)
);

CREATE UNIQUE INDEX manual_review_open_effect
    ON manual_review_cases(tenant, effect_id)
    WHERE review_status = 'OPEN';
