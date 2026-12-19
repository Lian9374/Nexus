"""P6.3 Performance Engineering, Concurrency Safety, Security Hardening & RC Tests."""

import asyncio
from pathlib import Path

from nexus.evaluation import (
    measure_version_b,
    run_10_concurrency_safety_regressions,
    run_full_p63_suite,
    run_load_tests,
    run_short_stability_and_security_audit,
)


def test_version_b_uses_sql_indexes_not_table_scans(tmp_path: Path) -> None:
    vb = measure_version_b(tmp_path / "vb")
    plans = vb["query_plans"]
    assert any("USING INDEX idx_payment_refunds_order" in p for p in plans["payment_refunds_by_order"])
    assert any("USING INDEX idx_fulfillment_orders_order" in p for p in plans["fulfillment_by_order"])
    assert any("USING INDEX idx_saga_instances_tenant_created" in p for p in plans["sagas_by_tenant"])
    assert any("USING INDEX idx_composite_proposals_tenant_created" in p for p in plans["proposals_by_tenant"])
    assert not any("TEMP B-TREE" in p for p in plans["sagas_by_tenant"])
    assert vb["saga_exchange_40"]["throughput_ops_sec"] > 0


def test_10_concurrency_safety_regressions_zero_violations(tmp_path: Path) -> None:
    res = asyncio.run(run_10_concurrency_safety_regressions(tmp_path / "c10"))
    assert res["total_checks"] == 10
    assert res["passed_checks"] == 10
    assert res["zero_violations"] is True


def test_api_security_hardening_healthz_readyz_rbac_413_429(tmp_path: Path) -> None:
    res = run_short_stability_and_security_audit(tmp_path / "sec")
    assert res["all_security_checks_passed"] is True
    checks = res["security_hardening_checks"]
    assert checks["healthz_200"] is True
    assert checks["readyz_200_all_dbs_ok"] is True
    assert checks["security_headers_present"] is True
    assert checks["customer_blocked_from_studio_403"] is True
    assert checks["oversized_body_rejected_413"] is True
    assert checks["rate_limit_enforced_429"] is True


def test_load_tests_zero_errors_and_p63_8_figures(tmp_path: Path) -> None:
    load_res = run_load_tests(tmp_path / "load")
    for row in load_res["api_load_by_concurrency"]:
        assert row["error_rate"] == 0.0
        assert row["throughput_rps"] > 0
    assert load_res["automation_queue"]["jobs_claimed"] == 25

    summary = asyncio.run(run_full_p63_suite(tmp_path / "art"))
    out_dir = tmp_path / "art" / "p6_3"
    assert (out_dir / "manifest.json").is_file()
    assert (out_dir / "summary.json").is_file()
    assert len(summary["figures"]) == 8
    for fig in summary["figures"]:
        p = out_dir / fig
        assert p.is_file()
        assert "<svg" in p.read_text(encoding="utf8")
