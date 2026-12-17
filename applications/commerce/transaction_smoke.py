"""Test the transaction pipeline using independent synthetic PostgreSQL databases."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor


def run_suite(root, output, commerce_port, payment_port, required, psql, tokens, *, live):
    def commerce(path, role="ALICE", body=None, code=200):
        return required(commerce_port, "/api/v1" + path, role, body, code)[1]

    def payment(payment_id):
        return required(payment_port, "/api/v1/payments/" + payment_id, "PAYMENT")[1]

    def propose(order):
        return commerce("/refund-proposals", body={"orderId": order, "sku": "headphones"}, code=201)

    def approve(p):
        return commerce("/approvals/" + p["approval_id"] + "/approve", body={})

    def intent(p, code=200):
        return commerce("/intents", "TRANSACTION_AGENT", {"proposal_id": p["id"]}, code)

    def execute(i, code=200):
        return commerce("/intents/" + i + "/execute", "TRANSACTION_AGENT", {"intent_id": i}, code)

    def pay_count(payment_id):
        return int(
            psql(
                "payment_fixture",
                "SELECT count(*) FROM refunds WHERE payment_id='" + payment_id + "'",
            )
        )

    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "NEXUS_TRANSACTION_PAYMENT_TOKEN",
            "NEXUS_PAYMENT_TOKEN",
            "NEXUS_PAYMENT_LOOKUP_TOKEN",
        }
    }
    env.update(
        {
            "NEXUS_COMMERCE_TOKEN": tokens["HARNESS"],
            "NEXUS_TRANSACTION_AGENT_TOKEN": tokens["TRANSACTION_AGENT"],
            "PYTHONUTF8": "1",
        }
    )
    db = output / "harness.sqlite"
    base = [
        sys.executable,
        "-m",
        "nexus.cli",
        "--db",
        str(db),
        "--commerce-url",
        f"http://127.0.0.1:{commerce_port}",
    ]

    def cli(text, attached=None, provider="scripted"):
        cmd = [*base, "--transactions", "--provider", provider]
        if provider != "scripted":
            cfg = output / "live.toml"
            cfg.write_text(
                "max_output_tokens=640\n[budget]\nmodel_rounds=4\ntool_calls=8\n", encoding="utf8"
            )
            cmd += ["--config", str(cfg)]
        cmd += ["run", text, "--json"]
        if attached:
            cmd += ["--execute-intent", attached]
        process = subprocess.run(
            cmd, cwd=root, env=env, encoding="utf8", capture_output=True, timeout=60
        )
        if not process.stdout.strip():
            raise RuntimeError("CLI failed: " + process.stderr.strip()[:200])
        result = json.loads(process.stdout)
        context = result["run"]["context"]
        history = json.loads(
            subprocess.check_output(
                [*base, "history", context["session_id"]], cwd=root, env=env, encoding="utf8"
            )
        )
        tools = [
            b["result"]
            for m in history["messages"]
            for b in m["blocks"]
            if b["type"] == "tool_result"
        ]
        return result, tools

    # The human endpoint and service token deliberately differ.
    ready = propose("ORD-1024")
    assert intent(ready, 409)["code"] == "APPROVAL_REQUIRED"
    assert (
        commerce("/approvals/" + ready["approval_id"] + "/approve", "TRANSACTION_AGENT", {}, 403)[
            "code"
        ]
        == "ACCESS_DENIED"
    )
    revoked = propose("ORD-1024")
    approve(revoked)
    revoked_intent = intent(revoked)["id"]
    commerce("/approvals/" + revoked["approval_id"] + "/revoke", body={})
    assert execute(revoked_intent, 409)["code"] == "APPROVAL_REVOKED"
    expired = propose("ORD-1024")
    approve(expired)
    exp_id = intent(expired)["id"]
    psql(
        "commerce_fixture",
        "UPDATE approvals SET expires_at=now()-interval '1 minute' WHERE id='"
        + expired["approval_id"]
        + "'",
    )
    assert execute(exp_id, 409)["code"] == "APPROVAL_EXPIRED"
    assert commerce("/intents/" + exp_id)["status"] == "EXPIRED"
    mismatch = propose("ORD-1024")
    approve(mismatch)
    m_id = intent(mismatch)["id"]
    psql(
        "commerce_fixture",
        "UPDATE order_items SET refunded_minor=100 WHERE tenant='demo' AND order_id='ORD-1024' AND id='ITEM-001'",
    )
    assert execute(m_id, 409)["code"] == "APPROVAL_MISMATCH"
    psql(
        "commerce_fixture",
        "UPDATE order_items SET refunded_minor=0 WHERE tenant='demo' AND order_id='ORD-1024' AND id='ITEM-001'",
    )
    assert pay_count("PAY-1024") == 0
    cancelled = propose("ORD-1024")
    approve(cancelled)
    cancelled_id = intent(cancelled)["id"]
    assert commerce("/intents/" + cancelled_id + "/cancel", body={})["status"] == "CANCELLED"
    assert execute(cancelled_id, 409)["code"] == "ILLEGAL_INTENT_TRANSITION"

    investigation, investigation_tools = cli("调查 ORD-1024 耳机可以退多少钱")
    assert any(t["content"].get("refund_amount_minor") == 29900 for t in investigation_tools)
    proposal_result, proposal_tools = cli("/propose ORD-1024")
    proposal = proposal_tools[-1]["content"]
    assert proposal["status"] == "PENDING" and pay_count("PAY-1024") == 0
    approve(proposal)
    observed, approval_tools = cli("/approval " + proposal["approval_id"])
    assert approval_tools[-1]["content"]["usable"] is True
    _, created_tools = cli("/intent " + proposal["id"])
    main = created_tools[-1]["content"]["id"]
    assert intent(proposal)["id"] == main
    assert commerce("/intents/" + main, "BOB", code=403)["code"] == "ACCESS_DENIED"
    assert commerce("/intents/" + main, "OTHER", code=404)["code"] == "INVALID_INTENT"
    assert (
        commerce("/intents/" + main + "/execute", "HARNESS", {"intent_id": main}, 403)["code"]
        == "ACCESS_DENIED"
    )
    # A model-supplied ID is ignored as an authority when the human supplied binding differs.
    _, blocked = cli("/execute " + main, attached=revoked_intent)
    assert blocked[-1]["error"]["code"] == "TRUSTED_INTENT_REQUIRED" and pay_count("PAY-1024") == 0
    _, overridden = required(
        commerce_port,
        "/api/v1/intents/" + main + "/execute",
        "TRANSACTION_AGENT",
        {"intent_id": main, "amount_minor": 1},
        400,
    )
    assert overridden["code"] == "INVALID_REQUEST"
    succeeded, settled = cli("/execute " + main, attached=main)
    receipt = settled[-1]["content"]
    external = receipt["external_refund_id"]
    assert receipt["status"] == "COMMITTED" and receipt["amount_minor"] == 29900
    assert settled[-1]["external_transaction_id"] == external and external in succeeded["final"]
    assert succeeded["outcome"] == "verified"
    effect = receipt["effect_id"]
    assert execute(main)["external_refund_id"] == external
    assert pay_count("PAY-1024") == 1 and payment("PAY-1024")["refunded_minor"] == 29900
    assert commerce("/orders/ORD-1024/items")["items"][1]["refunded_minor"] == 0
    assert commerce("/orders/ORD-1024/refunds")["payments"][0]["id"] == external
    assert commerce("/approvals/" + proposal["approval_id"])["usable"] is False
    assert (
        psql(
            "commerce_fixture",
            "SELECT string_agg(state,',' ORDER BY sequence) FROM effect_events WHERE effect_id='"
            + effect
            + "'",
        )
        == "PREPARED,EXECUTING,EXTERNAL_CONFIRMED,COMMITTED,REPLAY_BLOCKED"
    )
    assert (
        psql(
            "commerce_fixture",
            "SELECT count(*) FROM effect_events WHERE effect_id='"
            + effect
            + "' AND state='EXECUTING' AND run_ref IS NOT NULL AND execution_ref IS NOT NULL AND trace_ref IS NOT NULL",
        )
        == "1"
    )
    claim_at = psql(
        "commerce_fixture",
        "SELECT extract(epoch from created_at) FROM effect_events WHERE effect_id='"
        + effect
        + "' AND state='EXECUTING'",
    )
    paid_at = psql(
        "payment_fixture",
        "SELECT extract(epoch from created_at) FROM refunds WHERE id='" + external + "'",
    )
    from decimal import Decimal

    assert Decimal(claim_at) <= Decimal(paid_at)

    partial = propose("ORD-PARTIAL")
    approve(partial)
    with ThreadPoolExecutor(max_workers=2) as workers:
        concurrent = list(workers.map(lambda _: intent(partial)["id"], range(2)))
    assert len(set(concurrent)) == 1
    with ThreadPoolExecutor(max_workers=2) as workers:
        duplicate = list(workers.map(execute, concurrent))
    assert {"COMMITTED"} <= {r["status"] for r in duplicate} <= {"EXECUTING", "COMMITTED"}
    assert pay_count("PAY-PARTIAL") == 1 and payment("PAY-PARTIAL")["refunded_minor"] == 10001

    commerce(
        "/returns/RET-ORD-PENDING/transition",
        "ADMIN",
        {"status": "ACCEPTED", "version": 1, "acceptedQuantity": 1},
    )
    uncertain = propose("ORD-PENDING")
    approve(uncertain)
    u_id = intent(uncertain)["id"]
    alternative = propose("ORD-PENDING")
    approve(alternative)
    alt_id = intent(alternative)["id"]
    unresolved, unresolved_tools = cli("/execute " + u_id, attached=u_id)
    assert unresolved["reason"] == "external_outcome_unknown"
    assert unresolved_tools[-1]["content"]["status"] == "UNKNOWN"
    assert execute(u_id)["status"] == "UNKNOWN" and pay_count("PAY-PENDING") == 1
    assert (
        commerce(
            "/refund-proposals", body={"orderId": "ORD-PENDING", "sku": "headphones"}, code=422
        )["code"]
        == "REFUND_AMOUNT_EXCEEDED"
    )
    assert (
        execute(alt_id, 409)["code"] in {"EXTERNAL_OUTCOME_UNKNOWN", "APPROVAL_MISMATCH"}
        and pay_count("PAY-PENDING") == 1
    )

    new_return = commerce(
        "/orders/ORD-NORETURN/returns",
        body={"sku": "headphones", "quantity": 1, "reason": "fixture"},
        code=201,
    )
    for version, state in enumerate(
        ("APPROVED", "RETURN_IN_TRANSIT", "RECEIVED", "INSPECTION_PENDING", "ACCEPTED"), 1
    ):
        transition = {"status": state, "version": version}
        if state == "ACCEPTED":
            transition["acceptedQuantity"] = 1
        commerce("/returns/" + new_return["id"] + "/transition", "ADMIN", transition)
    local = propose("ORD-NORETURN")
    approve(local)
    local_intent = intent(local)["id"]
    psql(
        "commerce_fixture",
        """
        CREATE FUNCTION fixture_fail_write() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'isolated fixture failure'; END $$;
        CREATE TRIGGER stop_claim BEFORE INSERT ON effect_events FOR EACH ROW EXECUTE FUNCTION fixture_fail_write();
    """,
    )
    assert (
        execute(local_intent, 503)["code"] == "LEDGER_UNAVAILABLE"
        and pay_count("PAY-NORETURN") == 0
    )
    assert commerce("/intents/" + local_intent + "/effects")["effects"] == []
    psql(
        "commerce_fixture",
        """
        DROP TRIGGER stop_claim ON effect_events;
        CREATE TRIGGER stop_history BEFORE INSERT ON refund_history FOR EACH ROW EXECUTE FUNCTION fixture_fail_write();
    """,
    )
    local_failure = execute(local_intent)
    assert (
        local_failure["status"] == "FINALIZATION_PENDING"
        and local_failure["external_effect_certainty"] == "EFFECT_CONFIRMED"
        and local_failure["error_code"] == "LOCAL_FINALIZATION_FAILED"
    )
    assert pay_count("PAY-NORETURN") == 1
    assert commerce("/orders/ORD-NORETURN/refunds")["payments"] == []
    psql("commerce_fixture", "DROP TRIGGER stop_history ON refund_history")
    recovered = execute(local_intent)
    assert recovered["status"] == "COMMITTED" and pay_count("PAY-NORETURN") == 1
    assert len(commerce("/orders/ORD-NORETURN/refunds")["payments"]) == 1

    context = succeeded["run"]["context"]
    subprocess.check_call(
        [*base, "export", context["run_id"], str(output / "transaction-trace.jsonl")],
        cwd=root,
        env=env,
    )
    report = {
        "status": "PASS",
        "sandbox_only": True,
        "offline_refund": receipt,
        "offline_answer": succeeded["final"],
        "approval_wait_answer": proposal_result["final"],
        "approval_observed": observed["final"],
        "flagship_provider_rows": pay_count("PAY-1024"),
        "flagship_provider_refunded_minor": 29900,
        "concurrent_provider_rows": pay_count("PAY-PARTIAL"),
        "unknown_provider_rows": pay_count("PAY-PENDING"),
        "local_settlement_failure_provider_rows": pay_count("PAY-NORETURN"),
        "ledger_failure_provider_rows": 0,
        "audited_before_payment": True,
        "alternate_intent_after_unknown": "BLOCKED",
        "metrics": commerce("/transaction-metrics", "ADMIN"),
    }
    assert report["metrics"]["committed"] == 3 and report["metrics"]["unknown"] == 1
    assert report["metrics"]["approval_rejections"] >= 3 and report["metrics"]["replay_blocks"] >= 2
    if live:
        try:
            inquiry, tools = cli(
                "Use order, warehouse and calculation tools to investigate synthetic ORD-LIVE headphones. Report the amount only.",
                "",
                provider="anthropic",
            )
            proposed, tools2 = cli(
                "Call create_refund_proposal for ORD-LIVE headphones. Report that authorization is pending.",
                provider="anthropic",
            )
            remote = next(
                (
                    t["content"]
                    for t in tools2
                    if t["tool_name"] == "create_refund_proposal" and t["status"] == "success"
                ),
                None,
            )
            live_report = {
                "status": "PARTIAL",
                "inquiry_calls": inquiry["tool_calls"],
                "proposal_calls": proposed["tool_calls"],
            }
            if remote is not None:
                assert pay_count("PAY-LIVE") == 0
                approve(remote)
                live_id = intent(remote)["id"]
                finished, logs = cli(
                    "Use execute_refund for the approved sandbox intent "
                    + live_id
                    + ". Report its returned refund ID only if committed.",
                    attached=live_id,
                    provider="anthropic",
                )
                live_receipt = next(
                    (
                        t["content"]
                        for t in logs
                        if t["tool_name"] == "execute_refund"
                        and t["content"].get("status") == "COMMITTED"
                    ),
                    None,
                )
                live_report.update(
                    {
                        "model": finished["model"],
                        "execution_calls": finished["tool_calls"],
                        "final": finished["final"],
                    }
                )
                if live_receipt and pay_count("PAY-LIVE") == 1:
                    live_report.update(
                        {"status": "PASS", "receipt": live_receipt, "independent_provider_rows": 1}
                    )
            report["live"] = live_report
        except (RuntimeError, subprocess.TimeoutExpired):
            report["live"] = {"status": "BLOCKED"}
    (output / "transaction-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(report, ensure_ascii=False))
