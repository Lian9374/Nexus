ALTER TABLE approvals ADD COLUMN decided_at timestamptz;

CREATE TABLE after_sales_cases (
 tenant text NOT NULL, id text NOT NULL, customer_id text NOT NULL,
 order_id text NOT NULL, proposal_id text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant,id), UNIQUE(tenant,proposal_id),
 FOREIGN KEY(tenant,order_id) REFERENCES orders(tenant,id),
 FOREIGN KEY(tenant,proposal_id) REFERENCES proposals(tenant,id)
);
CREATE INDEX cases_customer ON after_sales_cases(tenant,customer_id,created_at DESC);
CREATE TABLE after_sales_case_runs (
 tenant text NOT NULL, case_id text NOT NULL, session_ref text NOT NULL, run_ref text NOT NULL,
 tool_call_ref text, created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant,case_id,run_ref),
 FOREIGN KEY(tenant,case_id) REFERENCES after_sales_cases(tenant,id)
);
