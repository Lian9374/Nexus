"""Run bounded acceptance against fresh, local Commerce and Payment PostgreSQL databases."""

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres-bin", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--database-port", type=int, default=55472)
    parser.add_argument("--commerce-port", type=int, default=18082)
    parser.add_argument("--payment-port", type=int, default=18083)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--transactions", action="store_true")
    modes.add_argument("--agent", action="store_true")
    modes.add_argument("--durable", action="store_true")
    modes.add_argument("--reconciliation", action="store_true")
    modes.add_argument("--idempotency", action="store_true")
    modes.add_argument("--coordination", action="store_true")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run one bounded test on the configured Anthropic-compatible model",
    )
    parser.add_argument(
        "--live-only", action="store_true", help="Run only the Commerce Agent live scenarios"
    )
    args = parser.parse_args()
    if args.live_only and not args.agent:
        parser.error("--live-only requires --agent")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    suffix = ".exe" if os.name == "nt" else ""
    pg = args.postgres_bin.resolve()
    secrets_by_role = {
        role: secrets.token_urlsafe(28)
        for role in (
            "ALICE",
            "BOB",
            "OTHER",
            "ADMIN",
            "HARNESS",
            "PAYMENT",
            "PAYMENT_LOOKUP",
            "TRANSACTION_AGENT",
            "TRANSACTION_PAYMENT",
            "FINANCE_AGENT",
            "AUTOMATION_WORKER",
        )
    }
    pgdir = output / "postgres"
    log_paths = {}

    def binary(name):
        return str(pg / (name + suffix))

    def child(name, command, env=None):
        log = output / (name + ".log")
        log_paths[name] = log
        with log.open("wb") as file:
            return subprocess.Popen(
                command,
                cwd=ROOT,
                stdout=file,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )

    def wait(check, process):
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError(f"Service exited with {process.returncode}; inspect {output}")
            try:
                if check():
                    return
            except (OSError, URLError):
                pass
            time.sleep(0.2)
        raise RuntimeError("Service did not become healthy")

    def psql(db, statement):
        return subprocess.check_output(
            [
                binary("psql"),
                "-h",
                "127.0.0.1",
                "-p",
                str(args.database_port),
                "-U",
                "postgres",
                "-d",
                db,
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
                "-Atc",
                statement,
            ],
            text=True,
        ).strip()

    def required(port, path, role=None, body=None, code=200, key=None, fault=None):
        headers = {}
        if role:
            headers["Authorization"] = "Bearer " + secrets_by_role[role]
        if body is not None:
            headers["Content-Type"] = "application/json"
        if key:
            headers["Idempotency-Key"] = key
        if fault:
            headers["X-Fixture-Fault"] = fault
        req = Request(
            f"http://127.0.0.1:{port}{path}",
            headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
        )
        try:
            with urlopen(req, timeout=5) as response:
                status, raw = response.status, response.read()
        except HTTPError as error:
            status, raw = error.code, error.read()
        result = json.loads(raw) if raw else {}
        if code is not None:
            assert status == code, (path, status, result)
        return status, result

    with (output / "initdb.log").open("wb") as log:
        subprocess.run(
            [
                binary("initdb"),
                "-D",
                str(pgdir),
                "-U",
                "postgres",
                "-A",
                "trust",
                "--encoding=UTF8",
                "--locale=C",
            ],
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    processes = []
    report = {}
    try:
        postgres = child(
            "postgres",
            [
                binary("postgres"),
                "-D",
                str(pgdir),
                "-h",
                "127.0.0.1",
                "-p",
                str(args.database_port),
            ],
        )
        processes.append(postgres)
        wait(
            lambda: subprocess.run(
                [binary("pg_isready"), "-h", "127.0.0.1", "-p", str(args.database_port)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0,
            postgres,
        )
        psql("postgres", "CREATE DATABASE commerce_fixture")
        psql("postgres", "CREATE DATABASE payment_fixture")
        jar = ROOT / "applications/commerce/target/commerce-services-0.1.0.jar"
        c, p = args.commerce_port, args.payment_port
        commerce_env = None
        commerce_proc_idx = None
        for mode, port in (("payment", p), ("commerce", c)):
            env = {
                **os.environ,
                "NEXUS_MODE": mode,
                "NEXUS_PORT": str(port),
                "NEXUS_DB_URL": f"jdbc:postgresql://127.0.0.1:{args.database_port}/{mode}_fixture",
                "NEXUS_DB_USER": "postgres",
                "SPRING_DATASOURCE_HIKARI_MAXIMUM_POOL_SIZE": "5",
                "NEXUS_DB_PASSWORD": "",
                "NEXUS_BIND": "127.0.0.1",
                "NEXUS_PAYMENT_LOOKUP_ORIGIN": f"http://127.0.0.1:{p}",
                "NEXUS_PAYMENT_FAULTS": "true",
            }
            env.update({f"NEXUS_{k}_TOKEN": v for k, v in secrets_by_role.items()})
            if args.transactions or args.agent or args.durable or args.reconciliation or args.idempotency or args.coordination:
                env["NEXUS_TRANSACTION_PAYMENT_ORIGIN"] = f"http://127.0.0.1:{p}"
                if not args.durable and not args.reconciliation and not args.idempotency and not args.coordination:
                    env["NEXUS_TRANSACTION_TEST_LOST_ORDER"] = "ORD-PENDING"
            if (args.durable or args.reconciliation or args.idempotency or args.coordination) and mode == "commerce":
                env["NEXUS_TRANSACTION_FAULTS"] = "true"
            if mode == "commerce":
                commerce_env = env
                commerce_proc_idx = len(processes)
            server = child(mode, ["java", "-jar", str(jar)], env)
            processes.append(server)
            wait(lambda port=port: required(port, "/health")[1]["status"] == "UP", server)

        restart_counter = [0]

        def restart_commerce():
            old = processes[commerce_proc_idx]
            exit_code = old.wait(timeout=15)
            restart_counter[0] += 1
            restarted = child(f"commerce-restart-{restart_counter[0]}", ["java", "-jar", str(jar)], commerce_env)
            processes[commerce_proc_idx] = restarted
            wait(lambda: required(c, "/health")[1]["status"] == "UP", restarted)
            return exit_code

        api = "/api/v1"
        if args.coordination:
            from coordination_smoke import run_coordination_suite

            run_coordination_suite(ROOT, output, c, p, required, psql, secrets_by_role, restart_commerce)
            return
        if args.idempotency:
            from idempotency_smoke import run_idempotency_suite

            run_idempotency_suite(ROOT, output, c, p, required, psql, secrets_by_role)
            return
        if args.reconciliation:
            from reconciliation_smoke import run_reconciliation_suite

            run_reconciliation_suite(ROOT, output, c, p, required, psql, secrets_by_role)
            return
        if args.durable:
            from durable_smoke import run_durable_suite

            run_durable_suite(ROOT, output, c, p, required, psql, secrets_by_role, restart_commerce)
            return
        if args.agent:
            from agent_smoke import run_agent_suite

            run_agent_suite(
                ROOT,
                output,
                c,
                p,
                required,
                psql,
                secrets_by_role,
                live=args.live,
                live_only=args.live_only,
            )
            return
        if args.transactions:
            from transaction_smoke import run_suite

            run_suite(ROOT, output, c, p, required, psql, secrets_by_role, live=args.live)
            return

        def commerce(path, role="ALICE", body=None, code=200):
            return required(c, api + path, role, body, code)[1]

        def pay(path, body=None, code=200, key=None, fault=None, role="PAYMENT"):
            return required(p, api + path, role, body, code, key, fault)

        def quote(order, **kwargs):
            return commerce(
                "/refunds/quote", body={"orderId": order, "sku": "headphones", **kwargs}
            )

        assert commerce("/orders/ORD-1024")["total_minor"] == 69900
        assert len(commerce("/orders/ORD-1024/items")["items"]) == 2
        assert commerce("/orders/ORD-PRIVATE", code=403)["code"] == "ACCESS_DENIED"
        assert commerce("/orders/ORD-1024", role="OTHER")["total_minor"] == 4200
        assert commerce("/orders/ORD-PRIVATE", role="OTHER", code=404)["code"] == "ORDER_NOT_FOUND"
        assert len(commerce("/orders")["orders"]) > 1
        assert commerce("/warehouse/receipts/WH-ORD-1024")["accepted_quantity"] == 1
        assert commerce("/policies?orderId=ORD-1024&sku=headphones")["version"] == "POLICY-V1"
        main_quote = quote("ORD-1024")
        assert (
            main_quote["eligible"]
            and main_quote["refund_amount_minor"] == 29900
            and not main_quote["executed_refund"]
        )
        assert "WAREHOUSE_INSPECTION_PENDING" in quote("ORD-PENDING")["reasons"]
        assert "WAREHOUSE_INSPECTION_PENDING" in quote("ORD-NORETURN")["reasons"]
        form = {"sku": "headphones", "quantity": 1, "reason": "synthetic return"}
        ret = commerce("/orders/ORD-NORETURN/returns", body=form, code=201)
        assert ret["status"] == "REQUESTED"
        assert (
            commerce("/orders/ORD-NORETURN/returns", body=form, code=409)["code"]
            == "RETURN_ALREADY_OPEN"
        )
        for version, state in enumerate(
            ("APPROVED", "RETURN_IN_TRANSIT", "RECEIVED", "INSPECTION_PENDING", "ACCEPTED"), 1
        ):
            transition = {"version": version, "status": state}
            if state == "ACCEPTED":
                transition["acceptedQuantity"] = 1
            assert (
                commerce("/returns/" + ret["id"] + "/transition", role="ADMIN", body=transition)[
                    "status"
                ]
                == state
            )
        assert quote("ORD-NORETURN")["refund_amount_minor"] == 6000
        assert "WAREHOUSE_INSPECTION_REJECTED" in quote("ORD-REJECTED")["reasons"]
        assert "POLICY_NOT_APPLICABLE" in quote("ORD-LATE")["reasons"]
        assert "INVALID_RETURN_QUANTITY" in quote("ORD-1024", quantity=2)["reasons"]
        assert quote("ORD-PARTIAL", quantity=1)["refund_amount_minor"] == 4001
        assert commerce("/orders/ORD-PARTIAL/refunds")["refunded_minor"] == 6000
        psql(
            "commerce_fixture",
            "UPDATE order_items SET refunded_minor=refundable_minor WHERE tenant='demo' AND order_id='ORD-PARTIAL'",
        )
        assert "REFUND_AMOUNT_EXCEEDED" in quote("ORD-PARTIAL")["reasons"]
        assert (
            commerce(
                "/returns/RET-ORD-PENDING/transition",
                role="ADMIN",
                body={"status": "SHIPPED", "version": 1},
                code=409,
            )["code"]
            == "INVALID_RETURN_TRANSITION"
        )
        assert (
            commerce(
                "/returns/RET-ORD-PENDING/transition",
                role="ADMIN",
                body={"status": "ACCEPTED", "version": 1, "acceptedQuantity": 1},
            )["version"]
            == 2
        )
        assert quote("ORD-PENDING")["refund_amount_minor"] == 8500

        proposal_body = {"orderId": "ORD-1024", "sku": "headphones"}
        proposal = commerce("/refund-proposals", body=proposal_body, code=201)
        approval = "/approvals/" + proposal["approval_id"]
        assert (
            commerce(approval + "/approve", role="HARNESS", body={}, code=403)["code"]
            == "ACCESS_DENIED"
        )
        confirmed = commerce(approval + "/approve", body={})
        assert (
            confirmed["status"] == "APPROVED"
            and confirmed["approved_fingerprint"] == proposal["fingerprint"]
        )
        assert commerce(approval + "/revoke", body={})["status"] == "REVOKED"
        assert commerce(approval + "/approve", body={}, code=409)["code"] == "APPROVAL_REVOKED"
        expired = commerce("/refund-proposals", body=proposal_body, code=201)
        psql(
            "commerce_fixture",
            "UPDATE approvals SET expires_at=now()-interval '1 minute' WHERE id='"
            + expired["approval_id"]
            + "'",
        )
        assert (
            commerce("/approvals/" + expired["approval_id"] + "/approve", body={}, code=409)["code"]
            == "APPROVAL_EXPIRED"
        )
        original = commerce("/refund-proposals", body=proposal_body, code=201)
        commerce("/approvals/" + original["approval_id"] + "/approve", body={})
        psql(
            "commerce_fixture",
            "UPDATE order_items SET refunded_minor=100 WHERE tenant='demo' AND order_id='ORD-1024' AND id='ITEM-001'",
        )
        assert commerce("/approvals/" + original["approval_id"])["usable"] is False
        revised = commerce(
            "/refund-proposals/" + original["id"] + "/replace", body=proposal_body, code=201
        )
        assert (
            revised["amount_minor"] == 29800 and revised["fingerprint"] != original["fingerprint"]
        )
        assert commerce("/approvals/" + original["approval_id"])["status"] == "REVOKED"
        psql(
            "commerce_fixture",
            "UPDATE order_items SET refunded_minor=0 WHERE tenant='demo' AND order_id='ORD-1024' AND id='ITEM-001'",
        )

        body = {"amountMinor": 1000, "currency": "CNY", "merchantReference": "fixture-merchant"}
        refund = pay("/payments/PAY-1024/refunds", body, key="repeat")[1]
        assert (
            pay(
                "/payments/PAY-1024/refunds",
                {**body, "amountMinor": 1000.5},
                code=400,
                key="fraction",
            )[1]["code"]
            == "INVALID_REQUEST"
        )
        assert pay("/payments/PAY-1024/refunds", body, key="repeat")[1]["id"] == refund["id"]
        assert (
            pay(
                "/payments/PAY-1024/refunds", {**body, "amountMinor": 1001}, code=409, key="repeat"
            )[1]["code"]
            == "IDEMPOTENCY_CONFLICT"
        )
        assert (
            pay(
                "/payments/PAY-1024/refunds", {**body, "amountMinor": 999999}, code=422, key="over"
            )[1]["code"]
            == "REFUND_AMOUNT_EXCEEDED"
        )
        assert (
            pay("/payments/PAY-1024/refunds", body, code=403, key="denied", role="PAYMENT_LOOKUP")[
                1
            ]["code"]
            == "ACCESS_DENIED"
        )
        assert (
            pay("/payments/PAY-1024/refunds", body, code=503, key="lost", fault="after_commit")[1][
                "code"
            ]
            == "FIXTURE_AFTER_COMMIT"
        )
        assert pay("/payments/PAY-1024/refunds", body, key="lost")[1]["status"] == "COMPLETED"
        assert pay("/payments/PAY-1024")[1]["refunded_minor"] == 2000
        assert (
            len(
                commerce(
                    "/payment-reconciliation?merchant_reference=fixture-merchant", role="ADMIN"
                )["refunds"]
            )
            == 2
        )

        def compete(key):
            return pay(
                "/payments/PAY-RACE/refunds", {**body, "amountMinor": 7000}, code=None, key=key
            )[0]

        with ThreadPoolExecutor(max_workers=2) as tasks:
            assert sorted(tasks.map(compete, ("race1", "race2"))) == [200, 422]
        assert (
            psql("payment_fixture", "SELECT refunded_minor FROM payments WHERE id='PAY-RACE'")
            == "7000"
        )

        env = {**os.environ, "NEXUS_COMMERCE_TOKEN": secrets_by_role["HARNESS"], "PYTHONUTF8": "1"}
        cli = [
            sys.executable,
            "-m",
            "nexus.cli",
            "--provider",
            "scripted",
            "--db",
            str(output / "harness.sqlite"),
            "--commerce-url",
            f"http://127.0.0.1:{c}",
        ]
        result = json.loads(
            subprocess.check_output(
                [*cli, "run", "查询 ORD-1024 耳机并计算建议退款", "--json"],
                cwd=ROOT,
                env=env,
                encoding="utf8",
            )
        )
        assert (
            result["tool_calls"] == 5
            and "299.00" in result["final"]
            and "尚未退款" in result["final"]
        ), result
        ctx = result["run"]["context"]
        trace = output / "cli-trace.jsonl"
        subprocess.check_call([*cli, "export", ctx["run_id"], str(trace)], cwd=ROOT, env=env)
        assert (
            sum(
                json.loads(line)["type"] == "tool_completed"
                for line in trace.read_text(encoding="utf8").splitlines()
            )
            == 5
        )
        denied = json.loads(
            subprocess.check_output(
                [*cli, "run", "查询 ORD-PRIVATE", "--json"], cwd=ROOT, env=env, encoding="utf8"
            )
        )
        assert "无法取得授权" in denied["final"]
        assert psql("payment_fixture", "SELECT count(*) FROM refunds") == "3"
        report = {
            "status": "PASS",
            "case_count": 6,
            "fixture_only": True,
            "quote": main_quote,
            "cli_model_calls": result["model_calls"],
            "cli_tool_calls": result["tool_calls"],
            "cli_final": result["final"],
            "payment_rows_before_and_after_agent": 3,
            "concurrent_applied_minor": 7000,
            "verified": [
                "order and tenant scope",
                "policy and state machine",
                "refund precision and limits",
                "proposal and approval lifecycle",
                "sandbox concurrency and idempotency",
                "Harness HTTP tools",
            ],
        }
        if args.live:
            cfg = output / "live.toml"
            cfg.write_text(
                "max_output_tokens=640\n[budget]\nmodel_rounds=5\ntool_calls=12\n", encoding="utf8"
            )
            call = [
                sys.executable,
                "-m",
                "nexus.cli",
                "--provider",
                "anthropic",
                "--config",
                str(cfg),
                "--db",
                str(output / "live.sqlite"),
                "--commerce-url",
                f"http://127.0.0.1:{c}",
                "run",
                "Investigate synthetic ORD-1024 headphones. Check order, return, warehouse and policy, then calculate the eligible amount. Report amount and policy only. Do not execute a refund.",
                "--json",
            ]
            live = subprocess.run(
                call, cwd=ROOT, env=env, encoding="utf8", capture_output=True, timeout=55
            )
            if live.stdout.strip():
                data = json.loads(live.stdout)
                report["live"] = {
                    k: data[k]
                    for k in (
                        "provider",
                        "model",
                        "model_calls",
                        "tool_calls",
                        "reason",
                        "final",
                        "error_code",
                    )
                }
                assert psql("payment_fixture", "SELECT count(*) FROM refunds") == "3"
            else:
                report["live"] = {"status": "BLOCKED", "exit": live.returncode}
        (output / "result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
        print(json.dumps(report, ensure_ascii=False))
    finally:
        for service in reversed(processes[1:]):
            service.terminate()
            service.wait(timeout=15)
        if processes:
            subprocess.run(
                [binary("pg_ctl"), "stop", "-D", str(pgdir), "-m", "fast", "-w"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
            if processes[0].poll() is None:
                processes[0].terminate()


if __name__ == "__main__":
    main()
