INSERT INTO commerce_payment_refs VALUES ('other', 'ORD-1024', 'PAY-1024', 'CNY')
ON CONFLICT DO NOTHING;

ALTER TABLE business_intents
    ADD COLUMN canonical_identity text,
    ADD COLUMN identity_fingerprint char(64),
    ADD COLUMN business_obligation_id text,
    ADD COLUMN identity_schema_version text NOT NULL DEFAULT 'v1',
    ADD COLUMN mapping_version text NOT NULL DEFAULT 'tool-mapping-v1';

UPDATE business_intents
SET business_obligation_id = 'return_line:' || return_id,
    canonical_identity = 'v1|tenant=' || tenant || '|op=' || operation
        || '|res=RETURN_LINE|obligation=return_line:' || return_id
        || '|order=' || order_id || '|item=' || item_id
        || '|return=' || return_id || '|payment=' || payment_id
WHERE canonical_identity IS NULL;

CREATE TABLE business_identity_registry (
    tenant text NOT NULL,
    registry_id text NOT NULL,
    canonical_identity text NOT NULL,
    identity_fingerprint char(64) NOT NULL,
    business_obligation_id text NOT NULL,
    intent_id text NOT NULL,
    identity_schema_version text NOT NULL DEFAULT 'v1',
    mapping_version text NOT NULL DEFAULT 'tool-mapping-v1',
    status text NOT NULL CHECK (status IN ('ACTIVE', 'SUPERSEDED', 'TERMINAL')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, registry_id),
    UNIQUE (tenant, intent_id),
    FOREIGN KEY (tenant, intent_id) REFERENCES business_intents(tenant, id)
);

CREATE UNIQUE INDEX business_identity_active_obligation
    ON business_identity_registry(tenant, identity_fingerprint)
    WHERE status IN ('ACTIVE', 'TERMINAL');

CREATE INDEX business_identity_obligation_lookup
    ON business_identity_registry(tenant, business_obligation_id, status);

CREATE TABLE intent_resolution_events (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant text NOT NULL,
    tool_name text,
    mapping_version text,
    resolution_type text NOT NULL,
    conflict_reason text,
    canonical_identity text,
    intent_id text,
    effect_id text,
    session_ref text,
    run_ref text,
    tool_call_ref text,
    cross_tool boolean NOT NULL DEFAULT false,
    cross_session boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX intent_resolution_events_tenant
    ON intent_resolution_events(tenant, resolution_type, created_at DESC);
