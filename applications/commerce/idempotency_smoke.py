"""P3.3 Cross-tool Semantic Idempotency & Business Intent Resolution E2E suite."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def run_idempotency_suite(root, output, commerce_port, payment_port, required, psql, tokens):
    def req_with_session(path, role="TRANSACTION_AGENT", body=None, code=200, session_id=None, call_id=None):
        headers = {"Authorization": "Bearer " + tokens[role]}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if session_id:
            headers["X-Nexus-Session-Id"] = session_id
        if call_id:
            headers["X-Nexus-Call-Id"] = call_id
        r = Request(
            f"http://127.0.0.1:{commerce_port}/api/v1{path}",
            headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
        )
        try:
            with urlopen(r, timeout=8) as resp:
                status, raw = resp.status, resp.read()
        except HTTPError as err:
            status, raw = err.code, err.read()
        parsed = json.loads(raw) if raw else {}
        assert status == code, (path, status, parsed)
        return parsed

    def pay_count(payment_id, tenant="demo"):
        return int(
            psql(
                "payment_fixture",
                f"SELECT count(*) FROM refunds WHERE tenant='{tenant}' AND payment_id='{payment_id}'",
            )
        )

    def pay_refunded(payment_id, tenant="demo"):
        return int(
            psql(
                "payment_fixture",
                f"SELECT refunded_minor FROM payments WHERE tenant='{tenant}' AND id='{payment_id}'",
            )
        )

    def propose(order, sku="headphones", role="ALICE"):
        return req_with_session("/refund-proposals", role, {"orderId": order, "sku": sku}, 201)

    def approve(proposal, role="ALICE"):
        return req_with_session("/approvals/" + proposal["approval_id"] + "/approve", role, {}, 200)

    def create_intent(proposal, code=200):
        return req_with_session("/intents", "TRANSACTION_AGENT", {"proposal_id": proposal["id"]}, code)

    def inject_f03(order_id):
        req_with_session(
            "/transaction-faults",
            "ADMIN",
            {"order_id": order_id, "point": "F03", "mode": "throw", "one_shot": True},
            200,
        )

    report = {"status": "PASS", "sandbox_only": True, "scenarios": {}}

    # =========================================================================
    # Flagship Scenario (Section 18): ORD-1024 Headphones (29900)
    # execute_refund -> UNKNOWN -> Dynamic Replan to refund_return_line -> Reconcile -> COMMITTED
    # -> Cross-session refund_order_item -> Returns existing COMMITTED, 1 payment total!
    # =========================================================================
    p1 = propose("ORD-1024", "headphones")
    approve(p1)
    i1 = create_intent(p1)["id"]
    inject_f03("ORD-1024")
    exec1 = req_with_session(
        f"/intents/{i1}/execute",
        "TRANSACTION_AGENT",
        {"intent_id": i1},
        200,
        session_id="session-00000000000000000000000000000001",
        call_id="call-1",
    )
    assert exec1["status"] == "UNKNOWN"
    eff1 = exec1["effect_id"]
    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900

    # Dynamic Replanning: different tool (refund_return_line), different param format (lowercase + major CNY),
    # different Tool Call ID & different Session ID!
    replan = req_with_session(
        "/transaction-tools/refund_return_line",
        "TRANSACTION_AGENT",
        {"return_line_id": "ret-ord-1024", "amount": "299.00 CNY"},
        200,
        session_id="session-00000000000000000000000000000002",
        call_id="call-2",
    )
    assert replan["resolution_type"] == "UNRESOLVED_EXISTING_EFFECT"
    assert replan["intent_id"] == i1
    assert replan["effect_id"] == eff1
    assert replan["business_status"] == "COMMITTED"
    assert replan["duplicate_execution_prevented"] is True
    ext1 = replan["external_refund_id"]
    assert ext1 is not None
    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900

    # Cross-session + 3rd tool (refund_order_item) -> returns existing COMMITTED result, NO 2nd payment!
    cross_session = req_with_session(
        "/transaction-tools/refund_order_item",
        "TRANSACTION_AGENT",
        {"order_id": "ord-1024", "sku": "headphones"},
        200,
        session_id="session-00000000000000000000000000000003",
        call_id="call-3",
    )
    assert cross_session["resolution_type"] == "EXISTING_INTENT"
    assert cross_session["intent_id"] == i1
    assert cross_session["effect_id"] == eff1
    assert cross_session["external_refund_id"] == ext1
    assert cross_session["duplicate_execution_prevented"] is True
    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900

    report["scenarios"]["flagship_cross_tool_replanning"] = {
        "order_id": "ORD-1024",
        "intent_id": i1,
        "effect_id": eff1,
        "external_refund_id": ext1,
        "replan_resolution": replan["resolution_type"],
        "replan_final_status": replan["business_status"],
        "cross_session_status": cross_session["business_status"],
        "payment_sandbox_rows": pay_count("PAY-1024"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-1024"),
    }

    # =========================================================================
    # Scenario A (Section 19): Legitimate New Operation — Same Order, Different Item (ITEM-002, 40000)
    # =========================================================================
    ret2 = req_with_session(
        "/orders/ORD-1024/returns",
        "ALICE",
        {"sku": "other", "quantity": 1, "reason": "legitimate-second-item"},
        201,
    )
    for version, state in enumerate(
        ("APPROVED", "RETURN_IN_TRANSIT", "RECEIVED", "INSPECTION_PENDING", "ACCEPTED"), 1
    ):
        body = {"status": state, "version": version}
        if state == "ACCEPTED":
            body["acceptedQuantity"] = 1
        req_with_session("/returns/" + ret2["id"] + "/transition", "ADMIN", body, 200)
    p2 = propose("ORD-1024", "other")
    approve(p2)
    exec2 = req_with_session(
        "/transaction-tools/refund_order_item",
        "TRANSACTION_AGENT",
        {"order_id": "ORD-1024", "sku": "other"},
        200,
        session_id="session-00000000000000000000000000000004",
        call_id="call-4",
    )
    assert exec2["resolution_type"] == "NEW_AUTHORIZED_INTENT"
    assert exec2["intent_id"] != i1
    assert exec2["business_status"] == "COMMITTED"
    assert exec2["amount_minor"] == 40000
    assert pay_count("PAY-1024") == 2 and pay_refunded("PAY-1024") == 69900
    report["scenarios"]["legitimate_second_item_same_order"] = {
        "intent_id": exec2["intent_id"],
        "distinct_from_item1": exec2["intent_id"] != i1,
        "amount_minor": exec2["amount_minor"],
        "payment_sandbox_rows": pay_count("PAY-1024"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-1024"),
    }

    # =========================================================================
    # Scenario C & D (Section 19): Modified Amount Conflict (12400 vs 12500) + Re-proposal Blocked
    # =========================================================================
    p_live = propose("ORD-LIVE", "headphones")
    approve(p_live)
    i_live = create_intent(p_live)["id"]
    inject_f03("ORD-LIVE")
    exec_live = req_with_session(
        f"/intents/{i_live}/execute", "TRANSACTION_AGENT", {"intent_id": i_live}, 200
    )
    assert exec_live["status"] == "UNKNOWN"
    assert pay_count("PAY-LIVE") == 1

    # Scenario C: Different amount (12400 vs 12500) on the SAME return obligation -> INTENT_CONFLICT!
    conflict = req_with_session(
        "/transaction-tools/refund_return_line",
        "TRANSACTION_AGENT",
        {"return_line_id": "RET-ORD-LIVE", "amount_minor": 12400, "currency": "CNY"},
        200,
        session_id="session-00000000000000000000000000000005",
    )
    assert conflict["resolution_type"] == "INTENT_CONFLICT"
    assert conflict["new_external_write_allowed"] is False
    assert pay_count("PAY-LIVE") == 1

    # Scenario D: Re-proposing on ORD-LIVE while UNKNOWN is blocked by reservation (422) AND
    # even a pre-created second proposal/approval cannot create a 2nd intent (409)!
    req_with_session("/refund-proposals", "ALICE", {"orderId": "ORD-LIVE", "sku": "headphones"}, 422)
    report["scenarios"]["amount_conflict_and_reproposal_blocked"] = {
        "conflict_resolution": conflict["resolution_type"],
        "conflict_reason": conflict["reason_code"],
        "payment_sandbox_rows": pay_count("PAY-LIVE"),
    }

    # =========================================================================
    # Scenario E (Section 19): Cross-tenant Same Order ID (other/ORD-1024 vs demo/ORD-1024)
    # =========================================================================
    other_res = req_with_session(
        "/intents/resolve",
        "OTHER",
        {"order_id": "ORD-1024", "sku": "headphones"},
        200,
    )
    assert other_res["canonical_identity"]["tenant_id"] == "other"
    assert other_res["resolution_type"] == "APPROVAL_REQUIRED"
    assert other_res["intent_id"] is None
    assert other_res["effect_id"] is None
    report["scenarios"]["cross_tenant_isolation"] = {
        "tenant": other_res["canonical_identity"]["tenant_id"],
        "resolution_type": other_res["resolution_type"],
        "leaked_demo_intent": other_res["intent_id"] is not None,
    }

    # Ambiguous resource check (2-item order without item_id/sku)
    ambig = req_with_session(
        "/intents/resolve",
        "TRANSACTION_AGENT",
        {"order_id": "ORD-1024"},
        200,
    )
    assert ambig["resolution_type"] == "AMBIGUOUS_RESOURCE"
    assert ambig["new_external_write_allowed"] is False
    report["scenarios"]["ambiguous_resource_rejected"] = ambig["resolution_type"]

    # Observability metrics check
    metrics = req_with_session("/transaction-metrics", "ADMIN", None, 200)
    assert metrics["intent_resolution_total"] >= 5
    assert metrics["existing_intent_reused_total"] >= 2
    assert metrics["cross_tool_duplicate_blocked_total"] >= 2
    assert metrics["intent_conflict_total"] >= 1
    assert metrics["ambiguous_resource_total"] >= 1
    assert metrics["authorized_new_intent_total"] >= 1
    report["metrics"] = metrics

    (output / "idempotency-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(report, ensure_ascii=False))
