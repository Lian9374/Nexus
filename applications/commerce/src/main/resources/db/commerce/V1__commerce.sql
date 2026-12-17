CREATE TABLE customers (
 tenant text NOT NULL,id text NOT NULL,status text NOT NULL CHECK(status IN ('ACTIVE','SUSPENDED')),
 identity_ref text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(tenant,id)
);
CREATE TABLE orders (
 tenant text NOT NULL,id text NOT NULL,customer_id text NOT NULL,
 status text NOT NULL CHECK(status IN ('CREATED','PAID','SHIPPED','DELIVERED','CANCELLED')),
 payment_status text NOT NULL CHECK(payment_status IN ('PENDING','PAID','PARTIALLY_REFUNDED','REFUNDED')),
 total_minor bigint NOT NULL CHECK(total_minor>=0),currency char(3) NOT NULL,
 purchased_at timestamptz NOT NULL,version bigint NOT NULL DEFAULT 1,
 PRIMARY KEY(tenant,id),FOREIGN KEY(tenant,customer_id) REFERENCES customers(tenant,id)
);
CREATE INDEX orders_owner ON orders(tenant,customer_id,purchased_at);
CREATE TABLE order_items (
 tenant text NOT NULL,order_id text NOT NULL,id text NOT NULL,product_id text NOT NULL,
 product_name text NOT NULL,category text NOT NULL,quantity integer NOT NULL CHECK(quantity>0),
 unit_minor bigint NOT NULL CHECK(unit_minor>=0),discount_minor bigint NOT NULL CHECK(discount_minor>=0),
 paid_minor bigint NOT NULL,refundable_minor bigint NOT NULL,refunded_minor bigint NOT NULL DEFAULT 0,
 PRIMARY KEY(tenant,order_id,id),FOREIGN KEY(tenant,order_id) REFERENCES orders(tenant,id),
 UNIQUE(tenant,order_id,product_id), CHECK(paid_minor=unit_minor::numeric*quantity-discount_minor),
 CHECK(0<=refunded_minor AND refunded_minor<=refundable_minor AND refundable_minor<=paid_minor)
);
CREATE TABLE return_requests (
 tenant text NOT NULL,id text NOT NULL,order_id text NOT NULL,item_id text NOT NULL,
 quantity integer NOT NULL CHECK(quantity>0),reason text NOT NULL,created_at timestamptz NOT NULL,
 status text NOT NULL CHECK(status IN ('REQUESTED','APPROVED','RETURN_IN_TRANSIT','RECEIVED','INSPECTION_PENDING','ACCEPTED','REJECTED')),
 version bigint NOT NULL DEFAULT 1,PRIMARY KEY(tenant,id),
 FOREIGN KEY(tenant,order_id,item_id) REFERENCES order_items(tenant,order_id,id)
);
CREATE INDEX returns_order ON return_requests(tenant,order_id,item_id,created_at);
CREATE TABLE warehouse_receipts (
 tenant text NOT NULL,id text NOT NULL,return_id text NOT NULL,
 status text NOT NULL CHECK(status IN ('PENDING','ACCEPTED','REJECTED')),
 received_quantity integer NOT NULL CHECK(received_quantity>=0),
 accepted_quantity integer NOT NULL CHECK(accepted_quantity BETWEEN 0 AND received_quantity),
 inspected_at timestamptz NOT NULL,evidence text NOT NULL,
 PRIMARY KEY(tenant,id), UNIQUE(tenant,return_id),
 FOREIGN KEY(tenant,return_id) REFERENCES return_requests(tenant,id),
 CHECK((status='ACCEPTED' AND accepted_quantity>0) OR (status<>'ACCEPTED' AND accepted_quantity=0))
);
CREATE TABLE policies (
 tenant text NOT NULL,id text NOT NULL,version text NOT NULL,category text NOT NULL,
 effective_from timestamptz NOT NULL,effective_to timestamptz,content text NOT NULL,
 return_days integer NOT NULL CHECK(return_days BETWEEN 1 AND 365),
 partial_allowed boolean NOT NULL, cap_minor bigint NOT NULL CHECK(cap_minor>0),
 source_ref text NOT NULL,status text NOT NULL CHECK(status IN ('ACTIVE','RETIRED')),
 PRIMARY KEY(tenant,id,version),UNIQUE(tenant,category,effective_from),
 CHECK(effective_to IS NULL OR effective_to>effective_from)
);
CREATE TABLE refund_history (
 tenant text NOT NULL,id text NOT NULL,order_id text NOT NULL,item_id text NOT NULL,
 amount_minor bigint NOT NULL CHECK(amount_minor>0),currency char(3) NOT NULL,created_at timestamptz NOT NULL,
 PRIMARY KEY(tenant,id),FOREIGN KEY(tenant,order_id,item_id) REFERENCES order_items(tenant,order_id,id)
);
CREATE INDEX history_order ON refund_history(tenant,order_id,created_at);
CREATE TABLE proposals (
 tenant text NOT NULL,id text NOT NULL,customer_id text NOT NULL,order_id text NOT NULL,
 return_id text NOT NULL,item_id text NOT NULL,quantity integer NOT NULL CHECK(quantity>0),
 amount_minor bigint NOT NULL CHECK(amount_minor>0),currency char(3) NOT NULL,policy_version text NOT NULL,
 calculation_version text NOT NULL,evidence jsonb NOT NULL,fingerprint char(64) NOT NULL,
 status text NOT NULL CHECK(status IN ('PENDING','APPROVED','REJECTED','REVOKED','EXPIRED','SUPERSEDED')),
 expires_at timestamptz NOT NULL,version bigint NOT NULL,
 PRIMARY KEY(tenant,id),FOREIGN KEY(tenant,return_id) REFERENCES return_requests(tenant,id),
 FOREIGN KEY(tenant,order_id,item_id) REFERENCES order_items(tenant,order_id,id),
 FOREIGN KEY(tenant,customer_id) REFERENCES customers(tenant,id)
);
CREATE TABLE approvals (
 tenant text NOT NULL,id text NOT NULL,proposal_id text NOT NULL,actor_id text,
 status text NOT NULL CHECK(status IN ('PENDING','APPROVED','REJECTED','REVOKED','EXPIRED')),
 approved_amount bigint,approved_fingerprint char(64),expires_at timestamptz NOT NULL,
 approved_at timestamptz,revoked_at timestamptz,
 PRIMARY KEY(tenant,id),UNIQUE(tenant,proposal_id),
 FOREIGN KEY(tenant,proposal_id) REFERENCES proposals(tenant,id)
);
