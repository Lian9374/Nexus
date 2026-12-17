CREATE TABLE payments (
 tenant text NOT NULL,id text NOT NULL,order_id text NOT NULL,original_minor bigint NOT NULL CHECK(original_minor>0),
 refunded_minor bigint NOT NULL DEFAULT 0 CHECK(refunded_minor>=0 AND refunded_minor<=original_minor),
 currency char(3) NOT NULL,status text NOT NULL CHECK(status IN ('PAID','PARTIALLY_REFUNDED','REFUNDED','FAILED')),
 PRIMARY KEY(tenant,id),UNIQUE(tenant,order_id)
);
CREATE TABLE refunds (
 tenant text NOT NULL,id text NOT NULL,payment_id text NOT NULL,merchant_reference text NOT NULL,
 amount_minor bigint NOT NULL CHECK(amount_minor>0),currency char(3) NOT NULL,status text NOT NULL CHECK(status='COMPLETED'),
 idempotency_key text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),completed_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant,id),UNIQUE(tenant,payment_id,idempotency_key),
 FOREIGN KEY(tenant,payment_id) REFERENCES payments(tenant,id)
);
CREATE INDEX refunds_reference ON refunds(tenant,merchant_reference);
