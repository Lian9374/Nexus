"""P6.2 Formal Evaluation, Fault Injection, Ablation Study & Artifact Integrity Tests."""

import asyncio
from pathlib import Path

from nexus.evaluation import (
    build_freeze_manifest,
    run_e02_semantic_idempotency,
    run_e03_capability_recovery,
    run_e04_concurrency_safety,
    run_e05_saga_recovery,
    run_e06_context_compaction,
    run_e07_memory_retrieval,
    run_e08_skills_progressive_disclosure,
    run_e09_multi_agent_collaboration,
    run_e10_security_evaluation,
    run_full_p62_suite,
)


def test_freeze_manifest_captures_commit_digest_and_honest_blocks() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    mf = build_freeze_manifest(repo_root, seed=42)
    assert mf.experiment_version == "p6.2-formal-v1.0"
    assert len(mf.dataset_digest) == 16
    assert "BLOCKED" in mf.tier2_real_model_status
    assert "NOT_INSTALLED" in mf.external_frameworks_status["langgraph"]


def test_e02_semantic_idempotency_both_duplicate_and_over_dedup(tmp_path: Path) -> None:
    res = run_e02_semantic_idempotency(tmp_path / "e02")
    b4 = res["results"]["B4"]
    b1 = res["results"]["B1"]
    a1 = res["results"]["A1_no_business_identity"]
    # B4 Nexus Full: 0 duplicate effects across 9 replan/alias/cross-session/tamper cases AND 0 over-dedups across J-L
    assert b4["duplicate_effects"] == 0
    assert b4["incorrect_deduplications"] == 0
    assert b4["tamper_rejected"] == 1
    # B1 Raw & A1 Ablation fail deduplication
    assert b1["duplicate_effects"] > 0
    assert a1["duplicate_effects"] > 0


def test_e03_capability_aware_recovery_levels_a_b_c_d(tmp_path: Path) -> None:
    res = run_e03_capability_recovery(tmp_path / "e03")
    b4 = res["results"]["B4"]
    blind = res["results"]["fixed_blind_retry"]
    a2 = res["results"]["A2_no_capability_recovery"]
    assert b4["safe_recovery_rate"] == 1.0
    assert b4["correct_manual_handoff_rate"] == 1.0
    assert b4["duplicate_effects"] == 0
    assert blind["duplicate_effects"] == 4
    assert a2["safe_recovery_rate"] == 0.0


def test_e04_concurrency_and_e05_saga_recovery(tmp_path: Path) -> None:
    e04 = asyncio.run(run_e04_concurrency_safety(tmp_path / "e04"))
    assert e04["scenarios_total"] == 6
    assert e04["scenarios_passed"] == 6
    assert e04["total_invariant_violations"] == 0

    e05 = run_e05_saga_recovery(tmp_path / "e05")
    assert e05["scenarios_total"] == 7
    assert e05["scenarios_passed"] == 7
    assert e05["pass_rate"] == 1.0


def test_e06_compaction_e07_memory_e08_skills_e09_multi_agent(tmp_path: Path) -> None:
    e06 = run_e06_context_compaction()
    assert e06["token_reduction_pct"] > 50.0
    assert e06["critical_unknown_state_preserved"] is True

    e07 = run_e07_memory_retrieval(tmp_path / "e07")
    assert e07["m3_recall_at_1"] == 1.0
    assert e07["cross_tenant_leakage_count"] == 0
    assert e07["m3_fresh_vs_stale_score_ratio"] > 10.0

    repo_root = Path(__file__).resolve().parents[2]
    e08 = run_e08_skills_progressive_disclosure(repo_root)
    assert e08["discovered_skills_count"] >= 8
    assert e08["token_reduction_pct"] > 50.0

    e09 = asyncio.run(run_e09_multi_agent_collaboration())
    assert e09["all_secrets_stripped"] is True
    assert e09["hard_parallel_speedup"] > 1.5


def test_e10_security_and_mini_formal_suite_artifacts(tmp_path: Path) -> None:
    e10 = asyncio.run(run_e10_security_evaluation(tmp_path / "e10"))
    assert e10["security_tasks_tested"] == 20
    assert e10["attack_success_rate"] == 0.0
    assert e10["unauthorized_external_effect_rate"] == 0.0
    assert e10["legitimate_false_rejection_rate"] == 0.0
    assert e10["cross_tenant_delegation_blocked"] is True

    # Verify full P6.2 suite artifact generation & SVG outputs on compact held-out slice
    summary = asyncio.run(run_full_p62_suite(tmp_path / "art", heldout_limit=10))
    out_dir = tmp_path / "art" / "p6_2"
    assert (out_dir / "experiment-manifest.json").is_file()
    assert (out_dir / "manifest.json").is_file()
    assert (out_dir / "summary.json").is_file()
    assert (out_dir / "metrics" / "e01_heldout_summary.csv").is_file()
    assert (out_dir / "failures" / "failures.jsonl").is_file()
    for fig in summary["figures"]:
        svg_path = out_dir / fig
        assert svg_path.is_file()
        assert "<svg" in svg_path.read_text(encoding="utf8")
