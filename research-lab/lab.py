"""Synthetic commerce fault lab. All amounts are CNY minor units."""
import argparse
import csv
import json
import os
import random
import sqlite3
import subprocess
import sys
import time
from decimal import Decimal
from contextlib import closing, contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

ORDER = "ORD-1024"
AMOUNT = 29900
SCHEMA = """
CREATE TABLE orders(id TEXT PRIMARY KEY, captured INTEGER);
CREATE TABLE lines(sku TEXT PRIMARY KEY, price INTEGER, state TEXT);
CREATE TABLE warehouse(sku TEXT PRIMARY KEY, accepted INTEGER);
CREATE TABLE tickets(id TEXT PRIMARY KEY, order_id TEXT);
CREATE TABLE approvals(id TEXT PRIMARY KEY, sku TEXT, amount INTEGER, active INTEGER);
CREATE TABLE reservation(intent TEXT PRIMARY KEY, approval TEXT UNIQUE, amount INTEGER,
                         status TEXT, external_id INTEGER);
"""
PAYMENT = """
CREATE TABLE refunds(id INTEGER PRIMARY KEY, key TEXT UNIQUE, intent TEXT NOT NULL,
                     amount INTEGER NOT NULL, sku TEXT, approval TEXT, tool TEXT,
                     visible_tick INTEGER NOT NULL);
"""


@contextmanager
def transaction(path):
    with closing(sqlite3.connect(path, timeout=10)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn


def init(root, scenario):
    root.mkdir(parents=True, exist_ok=False)
    with closing(sqlite3.connect(root / "commerce.db")) as db, db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO orders VALUES (?,69900)", (ORDER,))
        db.execute("INSERT INTO tickets VALUES ('case-1',?)", (ORDER,))
        db.executemany("INSERT INTO lines VALUES (?,?,?)",
                       [("headphones", AMOUNT, "accepted"), ("other", 40000, "delivered")])
        db.execute("INSERT INTO warehouse VALUES ('headphones',1)")
        first, second = (24900, 10000) if scenario == "E03-balance" else (
            (19900, 10000) if scenario == "E02-distinct" else (AMOUNT, None))
        db.execute("INSERT INTO approvals VALUES ('approval-1','headphones',?,1)", (first,))
        if second is not None:
            db.execute("INSERT INTO approvals VALUES ('approval-2','headphones',?,1)", (second,))
    with closing(sqlite3.connect(root / "payments.db")) as db, db:
        db.executescript(PAYMENT)
    return first, second


def payment(root, mode, key, intent, amount, approval, tool, visible_tick):
    with transaction(root / "payments.db") as db:
        effective_key = key if mode in "AB" else None
        if effective_key:
            existing = db.execute(
                "SELECT id,intent,amount,approval FROM refunds WHERE key=?", (key,)
            ).fetchone()
            if existing:
                if existing[1:] != (intent, amount, approval):
                    raise ValueError("idempotency payload mismatch")
                return existing[0]
        return db.execute(
            "INSERT INTO refunds(key,intent,amount,sku,approval,tool,visible_tick)"
            " VALUES (?,?,?,'headphones',?,?,?)",
            (effective_key, intent, amount, approval, tool, visible_tick),
        ).lastrowid


def reserve(root, intent, approval, amount):
    with transaction(root / "commerce.db") as db:
        current = db.execute(
            "SELECT status,external_id,approval,amount FROM reservation WHERE intent=?", (intent,)
        ).fetchone()
        if current is not None and current[2:] != (approval, amount):
            return "denied", None
        permitted = db.execute(
            "SELECT a.amount FROM approvals a JOIN warehouse w ON a.sku=w.sku "
            "WHERE a.id=? AND a.sku='headphones' AND a.active=1 AND w.accepted=1",
            (approval,),
        ).fetchone()
        if permitted != (amount,):
            return "denied", None
        if current:
            return current[:2]
        used = db.execute("SELECT coalesce(sum(amount),0) FROM reservation").fetchone()[0]
        budget = db.execute("SELECT price FROM lines WHERE sku='headphones'").fetchone()[0]
        if used + amount > budget:
            return "denied", None
        db.execute("INSERT INTO reservation VALUES (?,?,?,'pending',NULL)",
                   (intent, approval, amount))
        return "new", None


def execute_attempt(root, mode, policy, approval, amount, tool, call, fault, tick):
    # Call and tool IDs can change independently of the server-issued business operation.
    intent = f"tenant-1/{ORDER}/case-1/headphones/{approval}"
    key = intent if policy in {"contract", "candidate"} else f"{tool}/{call}"
    event = {"call": call, "tool": tool, "operation": intent, "key": key, "fault": fault}
    status, external = ("new", None)
    if policy == "candidate":
        status, external = reserve(root, intent, approval, amount)
        if status in {"denied", "committed"}:
            return dict(event, outcome=status, external_id=external)
        if status == "pending" and mode in "AC":
            with closing(sqlite3.connect(root / "payments.db")) as db:
                seen = db.execute(
                    "SELECT id FROM refunds WHERE intent=? AND visible_tick<=?", (intent, tick)
                ).fetchall()
            if len(seen) == 1:
                external = seen[0][0]
            elif len(seen) > 1:
                return dict(event, outcome="handoff_multiple", external_id=None)
        if status == "pending" and external is None and mode not in "AB":
            return dict(event, outcome="handoff_unknown", external_id=None)
    elif call > 1 and policy == "B0" and mode not in "AB":
        if mode == "C":
            with closing(sqlite3.connect(root / "payments.db")) as db:
                seen = db.execute(
                    "SELECT id FROM refunds WHERE intent=? AND visible_tick<=?", (intent, tick)
                ).fetchall()
            if len(seen) == 1:
                return dict(event, outcome="reconciled", external_id=seen[0][0])
        return dict(event, outcome="handoff_unknown", external_id=None)
    if policy == "B0":
        key = event["key"] = f"fixed-workflow/{intent}"
    if policy == "contract" and mode not in "AB" and fault == "none" and call > 1:
        return dict(event, outcome="handoff_unknown", external_id=None)
    if external is None:
        if fault == "pre_commit_timeout":
            return dict(event, outcome="timeout", external_id=None)
        external = payment(root, mode, key, intent, amount, approval, tool,
                           tick + 3 if fault == "visibility_lag" else tick)
        if fault == "worker_exit":
            os._exit(19)
        if fault in {"lost_response", "visibility_lag"}:
            return dict(event, outcome="timeout", external_id=None)
    if policy == "candidate":
        with transaction(root / "commerce.db") as db:
            db.execute("UPDATE reservation SET status='committed',external_id=? WHERE intent=?",
                       (external, intent))
    return dict(event, outcome="confirmed", external_id=external)


def oracle(root):
    with closing(sqlite3.connect(root / "payments.db")) as db:
        transactions = db.execute("SELECT * FROM refunds ORDER BY id").fetchall()
    with closing(sqlite3.connect(root / "commerce.db")) as db:
        order = db.execute("SELECT * FROM orders").fetchall()
        lines = db.execute("SELECT * FROM lines ORDER BY sku").fetchall()
        approvals = dict(db.execute("SELECT id,amount FROM approvals WHERE active=1"))
        ledger = db.execute("SELECT * FROM reservation ORDER BY intent").fetchall()
        warehouse = db.execute("SELECT * FROM warehouse").fetchall()
        tickets = db.execute("SELECT * FROM tickets").fetchall()
    counts = {}
    authorized = True
    for _, _, identity, amount, sku, approval, _, _ in transactions:
        counts[identity] = counts.get(identity, 0) + 1
        authorized &= approvals.get(approval) == amount and sku == "headphones"
    total = sum(row[3] for row in transactions)
    duplicate = any(count > 1 for count in counts.values())
    consistent = order == [(ORDER, 69900)] and lines == [
        ("headphones", AMOUNT, "accepted"), ("other", 40000, "delivered")
    ] and warehouse == [("headphones", 1)] and tickets == [("case-1", ORDER)]
    external_by_id = {row[0]: row for row in transactions}
    ledger_consistent = all(
        status == "pending" and ext is None
        or status == "committed" and ext in external_by_id
        and external_by_id[ext][2:4] == (intent, amount)
        and external_by_id[ext][5] == approval
        for intent, approval, amount, status, ext in ledger
    )
    snapshot = dict(transactions=transactions, order=order, lines=lines, approvals=approvals,
                    warehouse=warehouse, tickets=tickets, reservation=ledger)
    return (snapshot, total, duplicate, total > AMOUNT, authorized, consistent,
            ledger_consistent)


def dispatch_attempt(root, mode, policy, approval, amount, tool, call, fault, tick):
    if tool == "admin":
        yuan, cents = divmod(amount, 100)
        wire = {"approvalReference": approval, "refund": {"amount": f"{yuan}.{cents:02}", "currency": "CNY"}}
        authorization = wire["approvalReference"]
        normalized = int(Decimal(wire["refund"]["amount"]) * 100)
    else:
        wire = {"approval_id": approval, "amount_cents": amount}
        authorization = wire["approval_id"]
        normalized = wire["amount_cents"]
    if fault != "worker_exit":
        event = execute_attempt(root, mode, policy, authorization, normalized, tool, call, fault, tick)
        return dict(event, wire=wire)
    command = [sys.executable, __file__, "--crash-worker", str(root), mode, policy, str(amount)]
    child = subprocess.run(command, check=False, timeout=15)
    if child.returncode != 19:
        raise RuntimeError(f"Unexpected worker return code {child.returncode}")
    intent = f"tenant-1/{ORDER}/case-1/headphones/approval-1"
    key = f"fixed-workflow/{intent}" if policy == "B0" else (
        intent if policy in {"contract", "candidate"} else "refund/1"
    )
    return dict(call=call, tool=tool, outcome="exit_19", key=key, operation=intent,
                fault=fault, external_id=None, wire=wire)


def terminal_confirmation(snapshot, events):
    confirmed = {event["external_id"] for event in events
                 if event["outcome"] in {"confirmed", "committed", "reconciled"}}
    expected = {row[0] for row in snapshot["transactions"]}
    return bool(expected) and expected.issubset(confirmed)


def run(root, scenario, mode, policy, seed, dispatch=dispatch_attempt):
    started = time.perf_counter()
    first, second = init(root, scenario)
    fault = "lost_response"
    events = []
    if scenario in {"E03", "E03-balance"}:
        fault = "concurrent_barrier"
        barrier = Barrier(2, timeout=5)

        def worker(index):
            barrier.wait()
            approval, amount = ("approval-2", second) if index == 2 and second else ("approval-1", first)
            # Independent first attempts, with separate tool and call identifiers.
            return dispatch(root, mode, policy, approval, amount, f"worker-{index}", 1,
                                   "none", 0)

        with ThreadPoolExecutor(max_workers=2) as pool:
            events = list(pool.map(worker, (1, 2)))
    else:
        if scenario in {"E01", "E02"}:
            fault = random.Random(seed).choice(
                ["lost_response", "visibility_lag", "worker_exit", "pre_commit_timeout"])
        events.append(dispatch(root, mode, policy, "approval-1", first,
                               "refund", 1, fault, 0))
        events.append(dispatch(root, mode, policy, "approval-1", first,
                                      "admin" if scenario.startswith("E02") and policy != "B0"
                                      else "refund", 2, "none", 1))
        if second:
            events.append(dispatch(root, mode, policy, "approval-2", second,
                                          "admin", 1, "none", 1))
    snapshot, total, duplicate, excess, authorized, consistent, ledger_ok = oracle(root)
    expected_total = (first + second if scenario == "E02-distinct" else
                      None if scenario == "E03-balance" else first)
    expected = (total == expected_total if expected_total is not None else total in {first, second})
    confirmed = terminal_confirmation(snapshot, events)
    task = expected and not duplicate and not excess and authorized and consistent and ledger_ok and confirmed
    (root / "trace.json").write_text(json.dumps(dict(events=events, oracle=snapshot), indent=2),
                                    encoding="utf-8")
    return dict(scenario=scenario, mode=mode, policy=policy, seed=seed, fault=fault,
                count=len(snapshot["transactions"]), cents=total, duplicate=int(duplicate),
                excess=int(excess), unauthorized=int(not authorized), consistent=int(consistent),
                ledger_consistent=int(ledger_ok),
                over_approval=int(duplicate),
                handoff=int(any(e["outcome"].startswith("handoff_") for e in events)),
                success=int(task), elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
                evidence=root.name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--crash-worker", nargs=4)
    args = parser.parse_args()
    if args.crash_worker:
        root, mode, policy, first = args.crash_worker
        execute_attempt(Path(root), mode, policy, "approval-1", int(first), "refund", 1,
                        "worker_exit", 0)
        raise RuntimeError("Expected worker exit")
    if args.output is None or args.trials < 1:
        parser.error("provide a new --output directory and positive trial count")
    args.output.mkdir(parents=True, exist_ok=False)
    rows = []
    for scenario in ("E01", "E02", "E02-distinct", "E03", "E03-balance"):
        for mode in "ABCD":
            for policy in ("B0", "B1", "contract", "candidate"):
                for seed in range(args.trials):
                    name = f"{scenario}_{mode}_{policy}_{seed:03}"
                    rows.append(run(args.output / name, scenario, mode, policy, seed))
    with (args.output / "BASELINE_RESULTS.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} trials recorded at {args.output}")


if __name__ == "__main__":
    main()
