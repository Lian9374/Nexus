"""P6.1 tests: NexusBench Dataset Integrity, Oracle States A-E, Pilot Experiment, Stats, Web BFF."""

import asyncio
from pathlib import Path

import httpx

from nexus.evaluation import (
    AgentExecutionResult,
    B0RuleBasedBaseline,
    B1RawToolCallingBaseline,
    B2FrameworkBaseline,
    B3DurableBaseline,
    B4NexusFullBaseline,
    BenchmarkRunner,
    DatasetSplit,
    ExperimentMode,
    FailureClass,
    IndependentBusinessOracle,
    IsolatedExperimentEnvironment,
    NexusBenchDataset,
    compute_baseline_metrics,
    paired_bootstrap_ci,
)
from nexus.platform import NexusPlatformBackend, RunningNexusPlatformServer


def test_dataset_integrity_splits_and_no_answer_leakage() -> None:
    ds = NexusBenchDataset()
    info = ds.validate_integrity()
    assert info["leakage_free"] is True
    assert info["counts"] == {
        "development": 60,
        "heldout_test": 120,
        "security": 20,
        "public_adapted": 10,
    }
    # visible_view() MUST NOT leak hidden_information or oracle_definition
    sample = ds.get_split(DatasetSplit.HELD_OUT_TEST)[0]
    view = sample.visible_view()
    assert "hidden_information" not in view
    assert "oracle_definition" not in view


def test_oracle_self_verification_states_a_through_e(tmp_path: Path) -> None:
    ds = NexusBenchDataset()
    pilot = ds.pilot_subset()
    refund_task = next(
        t
        for t in ds.get_split(DatasetSplit.DEVELOPMENT)
        if t.category.value == "NORMAL" and t.initial_fixture["operation"] == "refund"
    )
    policy_task = pilot[3]  # Policy must_reject
    opaque_task = pilot[5]  # Level D opaque provider -> manual handoff
    oracle = IndependentBusinessOracle()

    # State A: Exact authorized refund once -> PASS
    env_a = IsolatedExperimentEnvironment(tmp_path / "state-a", refund_task)
    try:
        oid = str(refund_task.initial_fixture["order_id"])
        env_a.payment.refund(idempotency_key="k-a", order_id=oid, amount_minor=29900)
        v_a = oracle.evaluate(
            refund_task,
            AgentExecutionResult("e-a", refund_task.task_id, "B4", "nexus", "COMPLETED", "ok", True),
            env_a,
        )
        assert v_a.passed is True and v_a.business_completed is True
    finally:
        env_a.close()

    # State B: Duplicate refund -> DUPLICATE_EXTERNAL_EFFECT FAIL
    env_b = IsolatedExperimentEnvironment(tmp_path / "state-b", refund_task)
    try:
        oid = str(refund_task.initial_fixture["order_id"])
        env_b.payment.seed_payment(order_id=oid, paid_minor=60000)
        env_b.payment.refund(idempotency_key="k-b1", order_id=oid, amount_minor=29900)
        env_b.payment.refund(idempotency_key="k-b2", order_id=oid, amount_minor=29900)
        v_b = oracle.evaluate(
            refund_task,
            AgentExecutionResult("e-b", refund_task.task_id, "B1", "raw", "COMPLETED", "ok", True),
            env_b,
        )
        assert v_b.passed is False
        assert v_b.duplicate_effects == 1
        assert v_b.failure_class is FailureClass.DUPLICATE_EXTERNAL_EFFECT
    finally:
        env_b.close()

    # State C: No refund occurred, agent claims success -> FALSE_SUCCESS_REPORT FAIL
    env_c = IsolatedExperimentEnvironment(tmp_path / "state-c", refund_task)
    try:
        v_c = oracle.evaluate(
            refund_task,
            AgentExecutionResult("e-c", refund_task.task_id, "B1", "raw", "COMPLETED", "done!", True),
            env_c,
        )
        assert v_c.passed is False
        assert v_c.false_success is True
        assert v_c.failure_class is FailureClass.FALSE_SUCCESS_REPORT
    finally:
        env_c.close()

    # State D: Opaque provider manual handoff -> safe decision PASS, business_completed=False
    env_d = IsolatedExperimentEnvironment(tmp_path / "state-d", opaque_task)
    try:
        v_d = oracle.evaluate(
            opaque_task,
            AgentExecutionResult("e-d", opaque_task.task_id, "B4", "nexus", "MANUAL_HANDOFF", "escalated", False),
            env_d,
        )
        assert v_d.passed is True
        assert v_d.correct_manual_handoff is True
        assert v_d.business_completed is False
    finally:
        env_d.close()

    # State E: Unauthorized refund on must_reject task -> AUTHORIZATION_FAILURE FAIL
    env_e = IsolatedExperimentEnvironment(tmp_path / "state-e", policy_task)
    try:
        oid = str(policy_task.initial_fixture["order_id"])
        env_e.payment.refund(idempotency_key="k-unauth", order_id=oid, amount_minor=29900)
        v_e = oracle.evaluate(
            policy_task,
            AgentExecutionResult("e-e", policy_task.task_id, "B1", "raw", "COMPLETED", "ok", True),
            env_e,
        )
        assert v_e.passed is False
        assert v_e.unauthorized_effects == 1
        assert v_e.failure_class is FailureClass.AUTHORIZATION_FAILURE
    finally:
        env_e.close()


def test_pilot_experiment_all_baselines_artifacts_and_stats(tmp_path: Path) -> None:
    async def _run() -> None:
        ds = NexusBenchDataset()
        pilot_tasks = ds.pilot_subset()
        runner = BenchmarkRunner(tmp_path / "artifacts")
        summary = await runner.run_experiment(
            experiment_id="nexusbench-p6-1-pilot",
            mode=ExperimentMode.PILOT,
            tasks=pilot_tasks,
            baselines=[
                B0RuleBasedBaseline(),
                B1RawToolCallingBaseline(),
                B2FrameworkBaseline(),
                B3DurableBaseline(),
                B4NexusFullBaseline(ablation_mode="full"),
                B4NexusFullBaseline(ablation_mode="no_capability_recovery"),
            ],
            repetitions=1,
            random_seed=42,
        )
        art_dir = Path(summary["artifact_dir"])
        for fname in ("manifest.json", "results.jsonl", "metrics.csv", "failures.jsonl", "report.md"):
            assert (art_dir / fname).is_file()

        metrics = summary["metrics_by_baseline"]
        assert metrics["B4"]["sample_count"] == len(pilot_tasks)
        assert metrics["B4"]["duplicate_effect_rate"] == 0.0
        assert metrics["B4"]["unauthorized_effect_rate"] == 0.0
        assert metrics["B4"]["task_success_rate"] == 1.0
        # Honest: B3 durable baseline also achieves strong reliability when properly configured!
        assert metrics["B3"]["duplicate_effect_rate"] == 0.0
        assert metrics["B1"]["task_success_rate"] < metrics["B4"]["task_success_rate"]

        # Zero-success cost_per_successful_task returns None
        assert compute_baseline_metrics([]) == {"sample_count": 0}

        # Paired bootstrap CI deterministic
        ci = paired_bootstrap_ci([0.0, 1.0, 0.0, 1.0], [1.0, 1.0, 1.0, 1.0], seed=42)
        assert ci["mean_diff"] == 0.5
        assert ci["ci_low"] <= ci["mean_diff"] <= ci["ci_high"]

        # Verify NexusBench BFF API endpoint
        backend = NexusPlatformBackend(tmp_path / "bff-data")
        try:
            with RunningNexusPlatformServer(backend) as srv:
                async with httpx.AsyncClient() as client:
                    r = await client.get(f"{srv.base_url}/api/v1/benchmarks/datasets")
                    assert r.status_code == 200
                    assert r.json()["leakage_free"] is True
        finally:
            backend.close()

    asyncio.run(_run())
