"""P3.1 Durable Transaction Execution & real process-termination crash recovery verification."""

import json
from concurrent.futures import ThreadPoolExecutor
from urllib.error import URLError


def run_durable_suite(
    root, output, commerce_port, payment_port, required, psql, tokens, restart_commerce
):
    def commerce(path, role="ALICE", body=None, code=200):
        return required(commerce_port, "/api/v1" + path, role, body, code)[1]

    def payment(payment_id):
        return required(payment_port, "/api/v1/payments/" + payment_id, "PAYMENT")[1]

    def pay_count(payment_id):
        return int(
            psql(
                "payment_fixture",
                f"SELECT count(*) FROM refunds WHERE tenant='demo' AND payment_id='{payment_id}'",
            )
        )

    def pay_refunded(payment_id):
        return int(
            psql(
                "payment_fixture",
                f"SELECT refunded_minor FROM payments WHERE tenant='demo' AND id='{payment_id}'",
            )
        )

    def propose(order, sku="headphones"):
        return commerce("/refund-proposals", body={"orderId": order, "sku": sku}, code=201)

    def approve(proposal):
        return commerce("/approvals/" + proposal["approval_id"] + "/approve", body={})

    def create_intent(proposal, code=200):
        return commerce("/intents", "TRANSACTION_AGENT", {"proposal_id": proposal["id"]}, code)

    def execute_intent(intent_id, code=200):
        return commerce(
            "/intents/" + intent_id + "/execute",
            "TRANSACTION_AGENT",
            {"intent_id": intent_id},
            code,
        )

    def configure_fault(order_id, point, mode="throw", one_shot=True):
        return commerce(
            "/transaction-faults",
            "ADMIN",
            {"order_id": order_id, "point": point, "mode": mode, "one_shot": one_shot},
            200,
        )

    report = {"status": "PASS", "sandbox_only": True, "checks": {}}

    # 1. Provider Capability Contract (P3.1.08)
    caps = commerce("/providers/payment-sandbox/capabilities", "TRANSACTION_AGENT")
    assert caps["provider_id"] == "payment-sandbox"
    assert caps["supports_idempotency_key"] is True
    assert caps["supports_lookup_by_reference"] is True
    assert caps["supports_lookup_by_idempotency_key"] is False
    assert caps["idempotency_retention"] == "PERSISTENT_DB"
    assert caps["lookup_consistency"] == "STRONG_READ_AFTER_WRITE"
    report["checks"]["provider_capabilities"] = caps

    # 2. Normal Durable Pipeline + Execution Attempts + Reservation Consumption (ORD-LIVE, 12500)
    p_live = propose("ORD-LIVE")
    approve(p_live)
    i_live = create_intent(p_live)["id"]
    res_live = execute_intent(i_live)
    assert res_live["status"] == "COMMITTED"
    assert res_live["external_effect_certainty"] == "EFFECT_CONFIRMED"
    assert res_live["local_finalization_state"] == "COMPLETED"
    assert res_live["attempt_count"] == 1
    assert res_live["ownership_epoch"] == 1
    eff_live = res_live["effect_id"]
    ext_live = res_live["external_refund_id"]
    attempts_live = commerce(f"/effects/{eff_live}/attempts", "TRANSACTION_AGENT")["attempts"]
    assert len(attempts_live) == 1
    assert attempts_live[0]["dispatch_state"] == "CONFIRMED"
    assert attempts_live[0]["outcome_certainty"] == "EFFECT_CONFIRMED"
    bal_live = commerce("/orders/ORD-LIVE/balance", "ALICE")
    assert bal_live["confirmed_refunded_minor"] == 12500
    assert bal_live["reserved_refund_minor"] == 0
    assert bal_live["available_refund_minor"] == 0
    assert execute_intent(i_live)["external_refund_id"] == ext_live
    assert pay_count("PAY-LIVE") == 1 and pay_refunded("PAY-LIVE") == 12500
    report["checks"]["durable_pipeline_normal"] = {
        "effect_id": eff_live,
        "external_refund_id": ext_live,
        "attempt_count": len(attempts_live),
        "payment_rows": 1,
    }

    # 3. Concurrent Execution Ownership (ORD-PARTIAL, 10001)
    p_part = propose("ORD-PARTIAL")
    approve(p_part)
    i_part = create_intent(p_part)["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(execute_intent, [i_part, i_part]))
    assert {"COMMITTED"} <= {r["status"] for r in results} <= {"EXECUTING", "COMMITTED"}
    assert pay_count("PAY-PARTIAL") == 1 and pay_refunded("PAY-PARTIAL") == 10001
    eff_part = results[0]["effect_id"]
    assert len(commerce(f"/effects/{eff_part}/attempts", "TRANSACTION_AGENT")["attempts"]) == 1
    report["checks"]["execution_ownership_concurrency"] = {
        "effect_id": eff_part,
        "payment_rows": 1,
        "statuses": [r["status"] for r in results],
    }

    # 4. UNKNOWN Protection + Resource Reservation Held (ORD-PENDING, 8500, F03 after_commit)
    commerce(
        "/returns/RET-ORD-PENDING/transition",
        "ADMIN",
        {"status": "ACCEPTED", "version": 1, "acceptedQuantity": 1},
    )
    p_pend = propose("ORD-PENDING")
    approve(p_pend)
    i_pend = create_intent(p_pend)["id"]
    configure_fault("ORD-PENDING", "F03", "throw", one_shot=True)
    res_pend = execute_intent(i_pend)
    assert res_pend["status"] == "UNKNOWN"
    assert res_pend["external_effect_certainty"] == "UNKNOWN"
    assert res_pend["requires_reconciliation"] is True
    assert res_pend["retry_allowed"] is False
    assert "provider_capabilities" in res_pend
    eff_pend = res_pend["effect_id"]
    bal_pend = commerce("/orders/ORD-PENDING/balance", "ALICE")
    assert bal_pend["reserved_refund_minor"] == 8500
    assert bal_pend["confirmed_refunded_minor"] == 0
    assert bal_pend["available_refund_minor"] == bal_pend["paid_amount_minor"] - 8500
    insp_pend = commerce(f"/effects/{eff_pend}/inspection", "ADMIN")
    assert insp_pend["recovery_classification"] == "UNKNOWN_RECONCILIATION_REQUIRED"
    assert insp_pend["resource_reservation_state"] == "HELD_FOR_RECONCILIATION"
    assert execute_intent(i_pend)["status"] == "UNKNOWN"
    assert pay_count("PAY-PENDING") == 1
    report["checks"]["unknown_reservation_held"] = {
        "effect_id": eff_pend,
        "reserved_minor": bal_pend["reserved_refund_minor"],
        "reservation_state": insp_pend["resource_reservation_state"],
        "payment_rows": 1,
    }

    # 5. Scenario A (Section 17): Real JVM Crash after Payment Commit, before Record Outcome (ORD-1024, 29900)
    p_1024 = propose("ORD-1024")
    approve(p_1024)
    i_1024 = create_intent(p_1024)["id"]
    configure_fault("ORD-1024", "F04", "halt", one_shot=True)
    crashed_a = False
    try:
        execute_intent(i_1024, code=None)
    except (URLError, OSError, ConnectionError):
        crashed_a = True
    assert crashed_a, "Scenario A expected real Commerce JVM termination at F04"

    # Independent Payment DB Oracle: payment committed exactly once for 29900
    assert pay_count("PAY-1024") == 1
    assert pay_refunded("PAY-1024") == 29900
    pre_restart_state = psql(
        "commerce_fixture",
        f"SELECT status FROM transaction_effects WHERE intent_id='{i_1024}'",
    )
    assert pre_restart_state == "EXECUTING"

    # Restart real Commerce Java process against the same PostgreSQL database
    exit_code_a = restart_commerce()
    assert exit_code_a == 99, f"Expected JVM halt(99), got {exit_code_a}"

    unfinished_a = commerce("/recovery/effects", "ADMIN")
    match_a = [e for e in unfinished_a["effects"] if e["intent_id"] == i_1024]
    assert len(match_a) == 1
    assert match_a[0]["current_state"] == "EXECUTING"
    assert match_a[0]["recovery_classification"] == "EXECUTING_INDETERMINATE"
    assert match_a[0]["allowed_next_action"] == "MARK_UNKNOWN_FOR_RECONCILIATION"
    eff_1024 = match_a[0]["effect_id"]

    # Recover conservatively -> UNKNOWN (no payment retry)
    rec_a = commerce(f"/effects/{eff_1024}/recover", "ADMIN", body={})
    assert rec_a["recovery_action"] == "MARKED_UNKNOWN_FOR_RECONCILIATION"
    assert rec_a["effect"]["status"] == "UNKNOWN"

    # Re-calling execute on the same intent must NOT trigger a second refund
    replay_a = execute_intent(i_1024)
    assert replay_a["status"] == "UNKNOWN"
    assert replay_a["requires_reconciliation"] is True
    assert replay_a["retry_allowed"] is False
    bal_1024 = commerce("/orders/ORD-1024/balance", "ALICE")
    assert bal_1024["reserved_refund_minor"] == 29900
    assert bal_1024["confirmed_refunded_minor"] == 0
    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900
    report["checks"]["scenario_a_real_crash_before_outcome"] = {
        "order_id": "ORD-1024",
        "intent_id": i_1024,
        "effect_id": eff_1024,
        "jvm_exit_code": exit_code_a,
        "pre_restart_state": pre_restart_state,
        "post_recovery_state": replay_a["status"],
        "reserved_minor": bal_1024["reserved_refund_minor"],
        "payment_sandbox_rows": pay_count("PAY-1024"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-1024"),
    }

    # 6. Scenario B (Section 17): Real JVM Crash after EXTERNAL_CONFIRMED, before Local Finalization (ORD-NORETURN, 6000)
    new_return = commerce(
        "/orders/ORD-NORETURN/returns",
        body={"sku": "headphones", "quantity": 1, "reason": "crash-recovery-fixture"},
        code=201,
    )
    for version, state in enumerate(
        ("APPROVED", "RETURN_IN_TRANSIT", "RECEIVED", "INSPECTION_PENDING", "ACCEPTED"), 1
    ):
        body = {"status": state, "version": version}
        if state == "ACCEPTED":
            body["acceptedQuantity"] = 1
        commerce("/returns/" + new_return["id"] + "/transition", "ADMIN", body)

    p_nr = propose("ORD-NORETURN")
    approve(p_nr)
    i_nr = create_intent(p_nr)["id"]
    configure_fault("ORD-NORETURN", "F05", "halt", one_shot=True)
    crashed_b = False
    try:
        execute_intent(i_nr, code=None)
    except (URLError, OSError, ConnectionError):
        crashed_b = True
    assert crashed_b, "Scenario B expected real Commerce JVM termination at F05"

    assert pay_count("PAY-NORETURN") == 1 and pay_refunded("PAY-NORETURN") == 6000
    pre_restart_b = psql(
        "commerce_fixture",
        f"SELECT status FROM transaction_effects WHERE intent_id='{i_nr}'",
    )
    assert pre_restart_b == "EXTERNAL_CONFIRMED"

    # Restart real Commerce Java process
    exit_code_b = restart_commerce()
    assert exit_code_b == 99, f"Expected JVM halt(99), got {exit_code_b}"

    unfinished_b = commerce("/recovery/effects", "ADMIN")
    match_b = [e for e in unfinished_b["effects"] if e["intent_id"] == i_nr]
    assert len(match_b) == 1
    assert match_b[0]["current_state"] == "EXTERNAL_CONFIRMED"
    assert match_b[0]["recovery_classification"] == "EXTERNAL_CONFIRMED_PENDING_LOCAL"
    assert match_b[0]["allowed_next_action"] == "FINALIZE_LOCAL"
    eff_nr = match_b[0]["effect_id"]

    # First recovery: idempotent Local Finalization without calling Payment Sandbox
    rec_b1 = commerce(f"/effects/{eff_nr}/recover", "ADMIN", body={})
    assert rec_b1["recovery_action"] == "FINALIZE_LOCAL"
    assert rec_b1["effect"]["status"] == "COMMITTED"
    assert rec_b1["effect"]["local_finalization_state"] == "COMPLETED"
    ext_nr = rec_b1["effect"]["external_refund_id"]
    assert ext_nr is not None

    # Second recovery & repeat execute: idempotent, no double counting!
    rec_b2 = commerce(f"/effects/{eff_nr}/recover", "ADMIN", body={})
    assert rec_b2["recovery_action"] == "NONE_ALREADY_COMMITTED"
    assert rec_b2["effect"]["status"] == "COMMITTED"
    assert execute_intent(i_nr)["external_refund_id"] == ext_nr

    bal_nr = commerce("/orders/ORD-NORETURN/balance", "ALICE")
    assert bal_nr["confirmed_refunded_minor"] == 6000
    assert bal_nr["reserved_refund_minor"] == 0
    assert bal_nr["available_refund_minor"] == 0
    assert len(commerce("/orders/ORD-NORETURN/refunds", "ALICE")["payments"]) == 1
    assert pay_count("PAY-NORETURN") == 1 and pay_refunded("PAY-NORETURN") == 6000
    report["checks"]["scenario_b_real_crash_before_local_finalization"] = {
        "order_id": "ORD-NORETURN",
        "intent_id": i_nr,
        "effect_id": eff_nr,
        "external_refund_id": ext_nr,
        "jvm_exit_code": exit_code_b,
        "pre_restart_state": pre_restart_b,
        "post_recovery_state": rec_b1["effect"]["status"],
        "confirmed_refunded_minor": bal_nr["confirmed_refunded_minor"],
        "reserved_minor": bal_nr["reserved_refund_minor"],
        "payment_sandbox_rows": pay_count("PAY-NORETURN"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-NORETURN"),
    }

    # 7. Observability Metrics check
    metrics = commerce("/transaction-metrics", "ADMIN")
    assert metrics["committed"] == 3
    assert metrics["unknown"] == 2
    assert metrics["local_finalization_recoveries"] >= 1
    assert metrics["active_reservations"] == 2
    assert metrics["unfinished_effects"] == 2
    report["metrics"] = metrics

    (output / "durable-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(report, ensure_ascii=False))
