"""P3.4 Multi-Agent Transaction Coordination, Lease/Fencing & Outbox/Inbox E2E verification."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.error import URLError


def run_coordination_suite(
    root, output, commerce_port, payment_port, required, psql, tokens, restart_commerce
):
    def commerce(path, role="ALICE", body=None, code=200):
        return required(commerce_port, "/api/v1" + path, role, body, code)[1]

    def commerce_raw(path, role="ALICE", body=None):
        return required(commerce_port, "/api/v1" + path, role, body, code=None)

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
        return commerce("/refund-proposals", "ALICE", {"orderId": order, "sku": sku}, 201)

    def approve(proposal):
        return commerce("/approvals/" + proposal["approval_id"] + "/approve", "ALICE", {}, 200)

    def create_intent(proposal):
        return commerce("/intents", "TRANSACTION_AGENT", {"proposal_id": proposal["id"]}, 200)

    def configure_fault(order_id, point, mode="throw", one_shot=True):
        return commerce(
            "/transaction-faults",
            "ADMIN",
            {"order_id": order_id, "point": point, "mode": mode, "one_shot": one_shot},
            200,
        )

    report = {"status": "PASS", "sandbox_only": True, "demos": {}}

    # =========================================================================
    # Demo 1 (Section 19): 3 Independent Actors Concurrent Refund (ORD-1024, 29900)
    # Agent A: execute_refund(I001)
    # Agent B: refund_return_line(RET-ORD-1024)
    # Worker C: process_approved_refund(P001)
    # =========================================================================
    p1 = propose("ORD-1024", "headphones")
    approve(p1)
    i1 = create_intent(p1)["id"]
    barrier3 = threading.Barrier(3)

    def actor_a():
        barrier3.wait(timeout=10)
        return commerce_raw(f"/intents/{i1}/execute", "TRANSACTION_AGENT", {"intent_id": i1})

    def actor_b():
        barrier3.wait(timeout=10)
        return commerce_raw(
            "/transaction-tools/refund_return_line",
            "TRANSACTION_AGENT",
            {"return_line_id": "RET-ORD-1024"},
        )

    def actor_c():
        barrier3.wait(timeout=10)
        return commerce_raw(
            "/transaction-tools/process_approved_refund",
            "AUTOMATION_WORKER",
            {"proposal_id": p1["id"]},
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_a, f_b, f_c = pool.submit(actor_a), pool.submit(actor_b), pool.submit(actor_c)
        r_a, r_b, r_c = f_a.result(), f_b.result(), f_c.result()

    assert pay_count("PAY-1024") == 1 and pay_refunded("PAY-1024") == 29900
    eff_count_1024 = int(
        psql(
            "commerce_fixture",
            "SELECT count(*) FROM transaction_effects WHERE tenant='demo' AND order_id='ORD-1024'",
        )
    )
    assert eff_count_1024 == 1
    eff_1024 = psql(
        "commerce_fixture",
        "SELECT id FROM transaction_effects WHERE tenant='demo' AND order_id='ORD-1024'",
    )
    assert commerce(f"/effects/{eff_1024}", "ALICE")["status"] == "COMMITTED"
    assert commerce("/orders/ORD-1024/balance", "ALICE")["confirmed_refunded_minor"] == 29900
    report["demos"]["demo_1_three_concurrent_actors"] = {
        "order_id": "ORD-1024",
        "effect_id": eff_1024,
        "effect_count": eff_count_1024,
        "http_statuses": [r_a[0], r_b[0], r_c[0]],
        "payment_sandbox_rows": pay_count("PAY-1024"),
        "payment_sandbox_refunded_minor": pay_refunded("PAY-1024"),
    }

    # =========================================================================
    # Demo 2 (Section 20): Shared Order Balance Contention (ORD-SHARED: 40000 cap, 30000 vs 25000)
    # + Parallel Independent Orders (ORD-LIVE 12500 & ORD-PARTIAL 4001)
    # =========================================================================
    p_sa = propose("ORD-SHARED", "item_a")
    approve(p_sa)
    i_sa = create_intent(p_sa)["id"]
    p_sb = propose("ORD-SHARED", "item_b")
    approve(p_sb)
    i_sb = create_intent(p_sb)["id"]

    barrier2 = threading.Barrier(2)

    def exec_shared(intent_id):
        barrier2.wait(timeout=10)
        return commerce_raw(f"/intents/{intent_id}/execute", "TRANSACTION_AGENT", {"intent_id": intent_id})

    with ThreadPoolExecutor(max_workers=2) as pool:
        res_sa, res_sb = list(pool.map(exec_shared, [i_sa, i_sb]))

    statuses_shared = sorted([res_sa[0], res_sb[0]])
    assert statuses_shared[0] == 200 and statuses_shared[1] in {409, 422}, (res_sa, res_sb)
    assert pay_count("PAY-SHARED") == 1
    assert pay_refunded("PAY-SHARED") in {25000, 30000}
    assert pay_refunded("PAY-SHARED") <= 40000

    # Parallel independent orders (must NOT be globally serialized)
    p_live = propose("ORD-LIVE", "headphones")
    approve(p_live)
    i_live = create_intent(p_live)["id"]
    p_part = propose("ORD-PARTIAL", "headphones")
    approve(p_part)
    i_part = create_intent(p_part)["id"]
    barrier_ind = threading.Barrier(2)

    def exec_ind(intent_id):
        barrier_ind.wait(timeout=10)
        return commerce(f"/intents/{intent_id}/execute", "TRANSACTION_AGENT", {"intent_id": intent_id})

    with ThreadPoolExecutor(max_workers=2) as pool:
        r_live, r_part = list(pool.map(exec_ind, [i_live, i_part]))
    assert r_live["status"] == "COMMITTED" and r_part["status"] == "COMMITTED"
    assert pay_count("PAY-LIVE") == 1 and pay_count("PAY-PARTIAL") == 1

    report["demos"]["demo_2_shared_balance_and_parallel_orders"] = {
        "shared_order": "ORD-SHARED",
        "shared_cap_minor": 40000,
        "shared_http_statuses": [res_sa[0], res_sb[0]],
        "shared_payment_rows": pay_count("PAY-SHARED"),
        "shared_payment_refunded_minor": pay_refunded("PAY-SHARED"),
        "independent_parallel_committed": True,
    }

    # =========================================================================
    # Demo 3 (Section 21): Stale Owner Recovery, Lease Expiry & Fencing Token (ORD-PENDING, 8500)
    # Real JVM crash -> restart -> Lease expiry -> Worker B takeover (Epoch 1 -> 2)
    # -> Stale Worker A rejected (Epoch 1) -> Late evidence preserved -> Finance Agent reconciles -> COMMITTED
    # =========================================================================
    commerce(
        "/returns/RET-ORD-PENDING/transition",
        "ADMIN",
        {"status": "ACCEPTED", "version": 1, "acceptedQuantity": 1},
    )
    p_pend = propose("ORD-PENDING", "headphones")
    approve(p_pend)
    i_pend = create_intent(p_pend)["id"]
    configure_fault("ORD-PENDING", "F04", "halt", one_shot=True)
    crashed = False
    try:
        commerce_raw(f"/intents/{i_pend}/execute", "TRANSACTION_AGENT", {"intent_id": i_pend})
    except (URLError, OSError, ConnectionError):
        crashed = True
    assert crashed, "Demo 3 expected real Commerce JVM termination at F04"

    exit_code = restart_commerce()
    assert exit_code == 99
    assert pay_count("PAY-PENDING") == 1 and pay_refunded("PAY-PENDING") == 8500

    eff_pend = psql(
        "commerce_fixture",
        f"SELECT id FROM transaction_effects WHERE tenant='demo' AND intent_id='{i_pend}'",
    )
    lease_before = commerce(f"/effects/{eff_pend}/lease", "ADMIN")
    assert lease_before["lease_present"] is True
    old_owner = lease_before["owner_id"]
    old_epoch = lease_before["ownership_epoch"]
    assert old_epoch == 1

    # Simulate lease expiration using PostgreSQL clock
    psql(
        "commerce_fixture",
        f"UPDATE execution_leases SET lease_until = now() - interval '5 seconds' WHERE tenant='demo' AND effect_id='{eff_pend}'",
    )

    # Worker B takes over expired lease -> Epoch increments 1 -> 2, effect conservatively UNKNOWN (NO retry!)
    lease_after = commerce(
        f"/effects/{eff_pend}/lease/takeover",
        "ADMIN",
        {"owner_id": "worker-b", "owner_type": "RECOVERY_WORKER", "lease_seconds": 30},
    )
    assert lease_after["ownership_epoch"] == old_epoch + 1
    assert lease_after["owner_id"] == "worker-b"
    assert commerce(f"/effects/{eff_pend}", "ADMIN")["status"] == "UNKNOWN"
    assert pay_count("PAY-PENDING") == 1

    # Worker A returns with stale Epoch 1 -> renew REJECTED (409 STALE_EXECUTION_OWNER)
    stale_renew = commerce_raw(
        f"/effects/{eff_pend}/lease/renew",
        "ADMIN",
        {"owner_id": old_owner, "ownership_epoch": old_epoch, "lease_seconds": 30},
    )
    assert stale_renew[0] == 409 and stale_renew[1]["code"] == "STALE_EXECUTION_OWNER"

    # Worker A submits late evidence -> fenced (cannot overwrite), evidence preserved!
    actual_ext_pend = psql(
        "payment_fixture",
        "SELECT id FROM refunds WHERE tenant='demo' AND payment_id='PAY-PENDING' LIMIT 1",
    )
    late_ev = commerce(
        f"/effects/{eff_pend}/late-evidence",
        "ADMIN",
        {
            "owner_id": old_owner,
            "ownership_epoch": old_epoch,
            "external_refund_id": actual_ext_pend,
            "amount_minor": 8500,
            "currency": "CNY",
            "status": "COMPLETED",
        },
    )
    assert late_ev["stale_owner_fenced"] is True
    assert late_ev["state_mutation_allowed"] is False
    assert late_ev["evidence_preserved"] is True

    # Finance Agent (read + reconcile role; cannot execute direct refund!) reconciles -> COMMITTED!
    assert commerce_raw(f"/intents/{i_pend}/execute", "FINANCE_AGENT", {"intent_id": i_pend})[0] == 403
    fin_rec = commerce(f"/effects/{eff_pend}/reconcile", "FINANCE_AGENT", body={})
    assert fin_rec["business_status"] == "COMMITTED"
    assert fin_rec["external_write_repeated"] is False
    assert pay_count("PAY-PENDING") == 1 and pay_refunded("PAY-PENDING") == 8500

    report["demos"]["demo_3_stale_owner_fencing_and_finance_reconcile"] = {
        "effect_id": eff_pend,
        "jvm_exit_code": exit_code,
        "old_epoch": old_epoch,
        "new_epoch": lease_after["ownership_epoch"],
        "stale_renew_rejected": True,
        "late_evidence_fenced_and_preserved": True,
        "finance_agent_direct_write_blocked": True,
        "final_status": fin_rec["business_status"],
        "payment_sandbox_rows": pay_count("PAY-PENDING"),
    }

    # =========================================================================
    # Demo 4 (Section 22): Transactional Outbox Redelivery & Inbox Idempotent Consumer
    # =========================================================================
    outbox_before = commerce("/outbox/events", "ADMIN")["events"]
    assert len(outbox_before) >= 4
    # First publish simulates crash before confirming PUBLISHED
    pub_crash = commerce("/outbox/publish?simulate_crash_before_confirm=true", "ADMIN", body={})
    assert pub_crash["delivered_count"] == 1
    assert pub_crash["deliveries"][0]["confirmed_published"] is False
    # Second publish redelivers the same event + publishes remaining events
    pub_recover = commerce("/outbox/publish", "ADMIN", body={})
    assert pub_recover["delivered_count"] >= 4
    assert pub_recover["duplicate_count"] >= 1
    inbox = commerce("/inbox/records", "ADMIN")
    assert inbox["applied_count"] == inbox["inbox_count"]
    assert inbox["applied_count"] == len(outbox_before)

    report["demos"]["demo_4_outbox_redelivery_and_inbox_dedup"] = {
        "outbox_events_created": len(outbox_before),
        "first_crash_deliveries": pub_crash["delivered_count"],
        "recovery_deliveries": pub_recover["delivered_count"],
        "inbox_duplicates_detected": pub_recover["duplicate_count"],
        "business_applied_count": inbox["applied_count"],
    }

    # =========================================================================
    # Compensation Contract & Safe Local Cancellation Boundary (ORD-NORETURN)
    # =========================================================================
    comp_committed = commerce(f"/effects/{eff_1024}/compensation", "ADMIN")
    assert comp_committed["supported"] is False and comp_committed["is_external_compensation"] is True

    ret_nr = commerce(
        "/orders/ORD-NORETURN/returns",
        "ALICE",
        {"sku": "headphones", "quantity": 1, "reason": "local-cancel-fixture"},
        201,
    )
    for version, state in enumerate(
        ("APPROVED", "RETURN_IN_TRANSIT", "RECEIVED", "INSPECTION_PENDING", "ACCEPTED"), 1
    ):
        body = {"status": state, "version": version}
        if state == "ACCEPTED":
            body["acceptedQuantity"] = 1
        commerce("/returns/" + ret_nr["id"] + "/transition", "ADMIN", body)
    p_nr = propose("ORD-NORETURN", "headphones")
    approve(p_nr)
    i_nr = create_intent(p_nr)["id"]
    configure_fault("ORD-NORETURN", "F01", "throw", one_shot=True)
    # F01 stops right after PREPARED commit, before Acquire Execution
    assert commerce_raw(f"/intents/{i_nr}/execute", "TRANSACTION_AGENT", {"intent_id": i_nr})[0] == 500
    eff_nr = psql(
        "commerce_fixture",
        f"SELECT id FROM transaction_effects WHERE tenant='demo' AND intent_id='{i_nr}'",
    )
    comp_prep = commerce(f"/effects/{eff_nr}/compensation", "ALICE")
    assert comp_prep["supported"] is True and comp_prep["is_external_compensation"] is False
    cancelled = commerce(f"/effects/{eff_nr}/cancel-prepared", "ALICE", body={})
    assert cancelled["cancelled_locally"] is True
    assert commerce("/orders/ORD-NORETURN/balance", "ALICE")["reserved_refund_minor"] == 0
    assert pay_count("PAY-NORETURN") == 0
    report["demos"]["compensation_contract_and_local_cancel"] = {
        "committed_external_compensation_supported": comp_committed["supported"],
        "prepared_local_cancel_supported": comp_prep["supported"],
        "payment_sandbox_rows": pay_count("PAY-NORETURN"),
    }

    metrics = commerce("/transaction-metrics", "ADMIN")
    assert metrics["lease_expiration_total"] >= 1
    assert metrics["stale_owner_rejected_total"] >= 2
    assert metrics["inbox_duplicate_event_total"] >= 1
    report["metrics"] = metrics

    (output / "coordination-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    print(json.dumps(report, ensure_ascii=False))
