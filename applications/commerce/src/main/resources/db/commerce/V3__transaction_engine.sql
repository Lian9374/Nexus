ALTER TABLE approvals ADD COLUMN consumed_at timestamptz;
CREATE TABLE commerce_payment_refs (
 tenant text NOT NULL, order_id text NOT NULL, payment_id text NOT NULL, currency char(3) NOT NULL,
 PRIMARY KEY(tenant,order_id), UNIQUE(tenant,payment_id),
 FOREIGN KEY(tenant,order_id) REFERENCES orders(tenant,id)
);
INSERT INTO commerce_payment_refs VALUES
 ('demo','ORD-1024','PAY-1024','CNY'),('demo','ORD-PENDING','PAY-PENDING','CNY'),
 ('demo','ORD-PARTIAL','PAY-PARTIAL','CNY'),('demo','ORD-NORETURN','PAY-NORETURN','CNY');
INSERT INTO orders VALUES ('demo','ORD-LIVE','alice','DELIVERED','PAID',12500,'CNY',now()-interval '3 days',1);
INSERT INTO order_items VALUES ('demo','ORD-LIVE','ITEM-001','headphones','Synthetic live fixture','electronics',1,12500,0,12500,12500,0);
INSERT INTO return_requests VALUES ('demo','RET-ORD-LIVE','ORD-LIVE','ITEM-001',1,'fixture',now()-interval '1 day','ACCEPTED',1);
INSERT INTO warehouse_receipts VALUES ('demo','WH-ORD-LIVE','RET-ORD-LIVE','ACCEPTED',1,1,now(),'FIXTURE-LIVE-INSPECTION');
INSERT INTO commerce_payment_refs VALUES ('demo','ORD-LIVE','PAY-LIVE','CNY');
CREATE TABLE business_intents (
 tenant text NOT NULL,id text NOT NULL,actor_id text NOT NULL,customer_id text NOT NULL,
 operation text NOT NULL CHECK(operation='REFUND'),order_id text NOT NULL,item_id text NOT NULL,
 return_id text NOT NULL,proposal_id text NOT NULL,approval_id text NOT NULL,payment_id text NOT NULL,
 amount_minor bigint NOT NULL CHECK(amount_minor>0),currency char(3) NOT NULL,quantity integer NOT NULL CHECK(quantity>0),
 fingerprint char(64) NOT NULL,proposal_fingerprint char(64) NOT NULL,schema_version integer NOT NULL CHECK(schema_version=1),
 status text NOT NULL CHECK(status IN ('AUTHORIZED','EXECUTING','COMPLETED','FAILED','UNRESOLVED','CANCELLED')),
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),expires_at timestamptz NOT NULL,
 PRIMARY KEY(tenant,id),UNIQUE(tenant,proposal_id),UNIQUE(tenant,approval_id),
 FOREIGN KEY(tenant,order_id,item_id) REFERENCES order_items(tenant,order_id,id),
 FOREIGN KEY(tenant,return_id) REFERENCES return_requests(tenant,id),
 FOREIGN KEY(tenant,proposal_id) REFERENCES proposals(tenant,id),
 FOREIGN KEY(tenant,approval_id) REFERENCES approvals(tenant,id),
 FOREIGN KEY(tenant,payment_id) REFERENCES commerce_payment_refs(tenant,payment_id)
);
CREATE INDEX business_intents_order ON business_intents(tenant,order_id,status);
CREATE TABLE transaction_effects (
 tenant text NOT NULL,id text NOT NULL,intent_id text NOT NULL,order_id text NOT NULL,
 provider text NOT NULL CHECK(provider='payment-sandbox'),merchant_reference text NOT NULL,idempotency_key text NOT NULL,
 request_fingerprint char(64) NOT NULL,amount_minor bigint NOT NULL CHECK(amount_minor>0),currency char(3) NOT NULL,
 status text NOT NULL, certainty text NOT NULL, external_refund_id text, error_code text,
 attempt_count integer NOT NULL CHECK(attempt_count BETWEEN 0 AND 1),version bigint NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant,id), UNIQUE(tenant,intent_id), UNIQUE(tenant,merchant_reference),
 UNIQUE(tenant,idempotency_key), UNIQUE(tenant,external_refund_id),
 FOREIGN KEY(tenant,intent_id) REFERENCES business_intents(tenant,id),
 FOREIGN KEY(tenant,order_id) REFERENCES orders(tenant,id),
 CHECK((status='PREPARED' AND certainty='NOT_ATTEMPTED' AND attempt_count=0)
    OR (status='EXECUTING' AND certainty='UNKNOWN' AND attempt_count=1)
    OR (status='UNKNOWN' AND certainty='UNKNOWN' AND attempt_count=1)
    OR (status='FAILED' AND certainty='NO_EFFECT_CONFIRMED' AND attempt_count=1)
    OR (status='COMMITTED' AND certainty='EFFECT_CONFIRMED' AND attempt_count=1)),
 CHECK((external_refund_id IS NOT NULL)=(status='COMMITTED'))
);
CREATE UNIQUE INDEX transaction_order_active ON transaction_effects(tenant,order_id)
 WHERE status IN ('PREPARED','EXECUTING','UNKNOWN');
CREATE TABLE effect_events (
 sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tenant text NOT NULL,effect_id text NOT NULL,state text NOT NULL,code text,
 run_ref text,tool_call_ref text,execution_ref text,trace_ref text,
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(tenant,effect_id) REFERENCES transaction_effects(tenant,id)
);
CREATE INDEX effect_events_order ON effect_events(tenant,effect_id,sequence);
CREATE TABLE transaction_denials (
 sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tenant text NOT NULL, intent_id text NOT NULL, code text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX transaction_denials_tenant ON transaction_denials(tenant,code);
