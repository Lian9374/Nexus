"""P3.2 Capability-aware Reconciliation & Autonomous Recovery E2E verification (Levels A-D)."""

import json
import time


def run_reconciliation_suite(root, output, commerce_port, payment_port, required, psql, tokens):
    def commerce(path, role="ALICE", body=None, code=200):
        return required(commerce_port, "/api/v1" + path, role, body, code)[1]

    def sandbox_cfg(level, visibility_delay_ms=0, idempotency_ttl_seconds=0, pending_queries=0):
        required(
            payment_port,
            "/api/v1/sandbox/config",
            "PAYMENT",
            {
                "level": level,
                "visibility_delay_ms": visibility_delay_ms,
                "idempotency_ttl_seconds": idempotency_ttl_seconds,
                "pending_queries": pending_queries,
            },
            200,
        )
        commerce(
            "/providers/payment-sandbox/capabilities/mode",
            "ADMIN",
            {
                "level": level,
                "version": "v1",
                "idempotency_ttl_seconds": idempotency_ttl_seconds,
                "visibility_delay_ms": visibility_delay_ms,
            },
            200,
        )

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

    def create_intent(proposal):
        return commerce("/intents", "TRANSACTION_AGENT", {"proposal_id": proposal["id"]}, 200)

    def execute_intent(intent_id):
        return commerce(
            "/intents/" + intent_id + "/execute",
            "TRANSACTION_AGENT",
            {"intent_id": intent_id},
            200,
        )

    def inject_f03(order_id):
        commerce(
            "/transaction-faults",
            "ADMIN",
            {"order_id": order_id, "point": "F03", "mode": "throw", "one_shot": True},
            200,
        )

    report = {"status": "PASS", "sandbox_only": True, "scenarios": {}, "security_checks": {}}

    # =========================================================================
    # Scenario A: Level A (Idempotency + Query) — ORD-1024 (29900)
    # =========================================================================
    sandbox_cfg("LEVEL_A")
    p_a = propose("ORD-1024")
    approve(p_a)
    i_a = create_intent(p_a)["id"]
    inject_f03("ORD-1024")
    res_a = execute_intent(i_a)
    assert res_a["status"] == "UNKNOWN"
    eff_a = res_a["effect_id"]
    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900

    # Recovery Worker discovers UNKNOWN effect, queries sandbox, verifies evidence, finalizes locally!
    worker_a = commerce("/recovery-worker/run-once?ignore_schedule=true", "ADMIN", body={})
    assert worker_a["processed_count"] == 1
    rec_a = worker_a["processed"][0]["result"]
    assert rec_a["recovery_action"] == "FINALIZE_LOCAL_STATE"
    assert rec_a["business_status"] == "COMMITTED"
    assert rec_a["external_write_repeated"] is False
    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900
    bal_a = commerce("/orders/ORD-1024/balance", "ALICE")
    assert bal_a["confirmed_refunded_minor"] == 29900 and bal_a["reserved_refund_minor"] == 0
    report["scenarios"]["scenario_a_level_a_query_and_finalize"] = {
        "effect_id": eff_a,
        "external_refund_id": rec_a["external_refund_id"],
        "recovery_action": rec_a["recovery_action"],
        "business_status": rec_a["business_status"],
        "external_write_repeated": rec_a["external_write_repeated"],
        "payment_sandbox_rows": pay_count("PAY-1024"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-1024"),
    }

    # Security check: Late webhook on already COMMITTED effect is ignored & deduplicated
    merchant_a = psql(
        "commerce_fixture",
        f"SELECT merchant_reference FROM transaction_effects WHERE id='{eff_a}'",
    )
    wh_late = commerce(
        "/webhooks/payment-sandbox",
        "ADMIN",
        {
            "event_id": "evt-late-1",
            "payment_id": "PAY-1024",
            "merchant_reference": merchant_a,
            "external_refund_id": rec_a["external_refund_id"],
            "amount_minor": 29900,
            "currency": "CNY",
            "status": "COMPLETED",
        },
    )
    assert wh_late["late_event_ignored"] is True
    assert commerce("/orders/ORD-1024/balance", "ALICE")["confirmed_refunded_minor"] == 29900
    report["security_checks"]["late_webhook_ignored"] = True

    # =========================================================================
    # Scenario B: Level B (Idempotency Only) — ORD-LIVE (12500)
    # =========================================================================
    sandbox_cfg("LEVEL_B")
    p_b = propose("ORD-LIVE")
    approve(p_b)
    i_b = create_intent(p_b)["id"]
    inject_f03("ORD-LIVE")
    res_b = execute_intent(i_b)
    assert res_b["status"] == "UNKNOWN"
    eff_b = res_b["effect_id"]
    assert pay_count("PAY-LIVE") == 1 and pay_refunded("PAY-LIVE") == 12500

    # Confirm sandbox genuinely rejects lookup in Level B (501 QUERY_NOT_SUPPORTED)
    required(payment_port, "/api/v1/refunds?merchant_reference=" + eff_b, "PAYMENT", code=501)

    # Reconcile in Level B -> SAFE_RETRY using existing Idempotency Key -> original receipt returned!
    rec_b = commerce(f"/effects/{eff_b}/reconcile", "TRANSACTION_AGENT", body={})
    assert rec_b["recovery_action"] == "RETRY_WITH_EXISTING_KEY"
    assert rec_b["business_status"] == "COMMITTED"
    assert rec_b["external_write_repeated"] is True
    attempts_b = commerce(f"/effects/{eff_b}/attempts", "TRANSACTION_AGENT")["attempts"]
    assert len(attempts_b) == 2
    assert attempts_b[0]["idempotency_key"] == attempts_b[1]["idempotency_key"]
    assert pay_count("PAY-LIVE") == 1 and pay_refunded("PAY-LIVE") == 12500
    report["scenarios"]["scenario_b_level_b_idempotent_safe_retry"] = {
        "effect_id": eff_b,
        "external_refund_id": rec_b["external_refund_id"],
        "recovery_action": rec_b["recovery_action"],
        "business_status": rec_b["business_status"],
        "attempt_count": len(attempts_b),
        "stable_idempotency_key_preserved": True,
        "payment_sandbox_rows": pay_count("PAY-LIVE"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-LIVE"),
    }

    # =========================================================================
    # Scenario C: Level C (Query Only + Visibility Delay) — ORD-PARTIAL (10001)
    # =========================================================================
    sandbox_cfg("LEVEL_C", visibility_delay_ms=2500)
    p_c = propose("ORD-PARTIAL")
    approve(p_c)
    i_c = create_intent(p_c)["id"]
    inject_f03("ORD-PARTIAL")
    res_c = execute_intent(i_c)
    assert res_c["status"] == "UNKNOWN"
    eff_c = res_c["effect_id"]
    assert pay_count("PAY-PARTIAL") == 1 and pay_refunded("PAY-PARTIAL") == 10001

    # 1st reconcile during visibility delay -> NOT_FOUND -> WAIT_AND_QUERY (NO retry!)
    rec_c1 = commerce(f"/effects/{eff_c}/reconcile", "TRANSACTION_AGENT", body={})
    assert rec_c1["recovery_action"] == "WAIT_AND_QUERY"
    assert rec_c1["recovery_status"] == "WAITING_RETRY"
    assert rec_c1["external_write_repeated"] is False
    assert pay_count("PAY-PARTIAL") == 1
    assert commerce("/orders/ORD-PARTIAL/balance", "ALICE")["reserved_refund_minor"] == 4001

    # Wait past visibility delay, then run worker -> finds refund -> FINALIZE_LOCAL_STATE -> COMMITTED!
    time.sleep(2.7)
    worker_c = commerce("/recovery-worker/run-once?ignore_schedule=true", "ADMIN", body={})
    assert worker_c["processed_count"] == 1
    rec_c2 = worker_c["processed"][0]["result"]
    assert rec_c2["recovery_action"] == "FINALIZE_LOCAL_STATE"
    assert rec_c2["business_status"] == "COMMITTED"
    assert rec_c2["external_write_repeated"] is False
    assert pay_count("PAY-PARTIAL") == 1 and pay_refunded("PAY-PARTIAL") == 10001
    report["scenarios"]["scenario_c_level_c_visibility_delay"] = {
        "effect_id": eff_c,
        "first_decision": rec_c1["recovery_action"],
        "final_decision": rec_c2["recovery_action"],
        "business_status": rec_c2["business_status"],
        "external_write_repeated": False,
        "payment_sandbox_rows": pay_count("PAY-PARTIAL"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-PARTIAL"),
    }

    # =========================================================================
    # Scenario D: Level D (Opaque Provider -> Human Handoff) — ORD-PENDING (8500)
    # =========================================================================
    sandbox_cfg("LEVEL_D")
    commerce(
        "/returns/RET-ORD-PENDING/transition",
        "ADMIN",
        {"status": "ACCEPTED", "version": 1, "acceptedQuantity": 1},
    )
    p_d = propose("ORD-PENDING")
    approve(p_d)
    i_d = create_intent(p_d)["id"]
    inject_f03("ORD-PENDING")
    res_d = execute_intent(i_d)
    assert res_d["status"] == "UNKNOWN"
    eff_d = res_d["effect_id"]
    assert pay_count("PAY-PENDING") == 1 and pay_refunded("PAY-PENDING") == 8500

    # Reconcile in Level D -> REQUEST_HUMAN_REVIEW, NO retry, reservation held!
    rec_d = commerce(f"/effects/{eff_d}/reconcile", "TRANSACTION_AGENT", body={})
    assert rec_d["recovery_action"] == "REQUEST_HUMAN_REVIEW"
    assert rec_d["recovery_status"] == "MANUAL_REVIEW"
    assert rec_d["business_status"] == "MANUAL_REVIEW_REQUIRED"
    assert rec_d["external_write_repeated"] is False
    review_id = rec_d["manual_review"]["review_id"]
    assert commerce("/orders/ORD-PENDING/balance", "ALICE")["reserved_refund_minor"] == 8500
    assert pay_count("PAY-PENDING") == 1

    # Security check: non-admin customer / agent CANNOT resolve manual review
    commerce(
        f"/manual-reviews/{review_id}/resolve",
        "ALICE",
        {"outcome": "NO_EFFECT", "note": "unauthorized"},
        code=403,
    )
    commerce(
        f"/manual-reviews/{review_id}/resolve",
        "TRANSACTION_AGENT",
        {"outcome": "NO_EFFECT", "note": "unauthorized"},
        code=403,
    )
    report["security_checks"]["unauthorized_manual_review_blocked"] = True

    # Security check: mismatched webhook evidence triggers CONFLICT and does NOT commit
    merchant_d = psql(
        "commerce_fixture",
        f"SELECT merchant_reference FROM transaction_effects WHERE id='{eff_d}'",
    )
    actual_ext_d = psql(
        "payment_fixture",
        "SELECT id FROM refunds WHERE tenant='demo' AND payment_id='PAY-PENDING' LIMIT 1",
    )
    wh_conflict = commerce(
        "/webhooks/payment-sandbox",
        "ADMIN",
        {
            "event_id": "evt-conflict-1",
            "payment_id": "PAY-PENDING",
            "merchant_reference": merchant_d,
            "external_refund_id": actual_ext_d,
            "amount_minor": 99999,  # Mismatched amount!
            "currency": "CNY",
            "status": "COMPLETED",
        },
    )
    assert "manual_review" in wh_conflict
    assert commerce(f"/effects/{eff_d}", "ADMIN")["status"] == "MANUAL_REVIEW_REQUIRED"
    report["security_checks"]["evidence_conflict_blocked_auto_commit"] = True

    # Admin resolves manual review with verified external refund ID -> idempotent Local Finalization!
    resolved_d = commerce(
        f"/manual-reviews/{review_id}/resolve",
        "ADMIN",
        {"outcome": "CONFIRMED", "external_refund_id": actual_ext_d, "note": "verified in payment oracle"},
    )
    assert resolved_d["effect"]["status"] == "COMMITTED"
    assert commerce("/orders/ORD-PENDING/balance", "ALICE")["confirmed_refunded_minor"] == 8500
    assert commerce("/orders/ORD-PENDING/balance", "ALICE")["reserved_refund_minor"] == 0
    assert pay_count("PAY-PENDING") == 1
    report["scenarios"]["scenario_d_level_d_opaque_human_handoff"] = {
        "effect_id": eff_d,
        "review_id": review_id,
        "recovery_action": rec_d["recovery_action"],
        "handoff_status": rec_d["business_status"],
        "resolved_status": resolved_d["effect"]["status"],
        "payment_sandbox_rows": pay_count("PAY-PENDING"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-PENDING"),
    }

    # Stop switch check
    assert commerce("/recovery-worker/stop-switch", "ADMIN", {"stopped": True})["stop_switch_active"] is True
    assert commerce("/recovery-worker/stop-switch", "ADMIN", {"stopped": False})["stop_switch_active"] is False
    report["security_checks"]["stop_switch_verified"] = True

    metrics = commerce("/transaction-metrics", "ADMIN")
    assert metrics["committed"] == 4
    assert metrics["safe_retries"] == 1
    assert metrics["manual_reviews"] >= 1
    assert metrics["evidence_conflicts"] >= 1
    assert metrics["reconciliation_attempts"] >= 4
    report["metrics"] = metrics

    (output / "reconciliation-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(report, ensure_ascii=False))
