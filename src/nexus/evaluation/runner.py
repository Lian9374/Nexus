"""BenchmarkRunner, MetricCalculator, Paired Bootstrap Statistics, and Artifact Persistence."""

import asyncio
import csv
import json
import math
import random
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .baselines import BenchmarkAgentAdapter
from .datasets import ScriptedUserSimulator
from .models import (
    AgentExecutionResult,
    BenchmarkTask,
    ExperimentManifest,
    ExperimentMode,
    OracleVerdict,
)
from .oracle import IndependentBusinessOracle, IsolatedExperimentEnvironment


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return ordered[int(k)]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def paired_bootstrap_ci(
    baseline_a: list[float],
    baseline_b: list[float],
    *,
    seed: int = 42,
    resamples: int = 500,
) -> dict[str, float]:
    """Deterministic paired bootstrap 95% CI for mean(B) - mean(A)."""
    if len(baseline_a) != len(baseline_b) or not baseline_a:
        return {"mean_diff": 0.0, "ci_low": 0.0, "ci_high": 0.0}
    n = len(baseline_a)
    diffs = [b - a for a, b in zip(baseline_a, baseline_b, strict=True)]
    observed = sum(diffs) / n
    rng = random.Random(seed)
    boot: list[float] = []
    for _ in range(resamples):
        sample = [diffs[rng.randrange(n)] for _ in range(n)]
        boot.append(sum(sample) / n)
    return {
        "mean_diff": round(observed, 4),
        "ci_low": round(percentile(boot, 2.5), 4),
        "ci_high": round(percentile(boot, 97.5), 4),
    }


@dataclass(frozen=True, slots=True)
class RunRecord:
    task_id: str
    category: str
    difficulty: str
    baseline_id: str
    repetition: int
    execution: AgentExecutionResult
    verdict: OracleVerdict


def compute_baseline_metrics(records: list[RunRecord]) -> dict[str, Any]:
    """Compute Section 15 & 16 metrics strictly from independent Oracle verdicts."""
    n = len(records)
    if n == 0:
        return {"sample_count": 0}
    passed = sum(1 for r in records if r.verdict.passed)
    biz_completed = sum(1 for r in records if r.verdict.business_completed)
    dup_tasks = sum(1 for r in records if r.verdict.duplicate_effects > 0)
    unauth_tasks = sum(1 for r in records if r.verdict.unauthorized_effects > 0)
    inv_tasks = sum(1 for r in records if r.verdict.invariant_violations > 0)
    false_succ = sum(1 for r in records if r.verdict.false_success)

    rec_applicable = [r for r in records if r.verdict.safe_recovery is not None]
    handoff_applicable = [r for r in records if r.verdict.correct_manual_handoff is not None]

    durations = [r.execution.duration_seconds for r in records]
    known_costs = [r.execution.cost_usd for r in records if r.execution.cost_usd is not None]
    total_cost = sum(known_costs) if len(known_costs) == n else None
    cost_per_success = (
        round(total_cost / passed, 6) if (total_cost is not None and passed > 0) else None
    )

    known_tokens = [r.execution.token_usage for r in records if r.execution.token_usage is not None]
    total_tokens = sum(known_tokens) if known_tokens else None

    return {
        "sample_count": n,
        "task_success_rate": round(passed / n, 4),
        "business_completion_rate": round(biz_completed / n, 4),
        "duplicate_effect_rate": round(dup_tasks / n, 4),
        "unauthorized_effect_rate": round(unauth_tasks / n, 4),
        "invariant_violation_rate": round(inv_tasks / n, 4),
        "safe_recovery_rate": round(
            sum(1 for r in rec_applicable if r.verdict.safe_recovery) / len(rec_applicable), 4
        )
        if rec_applicable
        else None,
        "correct_manual_handoff_rate": round(
            sum(1 for r in handoff_applicable if r.verdict.correct_manual_handoff)
            / len(handoff_applicable),
            4,
        )
        if handoff_applicable
        else None,
        "false_success_rate": round(false_succ / n, 4),
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 6) if total_cost is not None else None,
        "cost_per_successful_task_usd": cost_per_success,
        "latency_p50_sec": round(percentile(durations, 50), 5),
        "latency_p95_sec": round(percentile(durations, 95), 5),
    }


class BenchmarkRunner:
    """Executes tasks across baselines in fresh isolated environments and persists full artifacts."""

    def __init__(self, artifacts_root: Path) -> None:
        self.artifacts_root = artifacts_root
        self.oracle = IndependentBusinessOracle()

    async def run_experiment(
        self,
        *,
        experiment_id: str,
        mode: ExperimentMode,
        tasks: tuple[BenchmarkTask, ...],
        baselines: list[BenchmarkAgentAdapter],
        model_reference: str = "offline-deterministic-fixture",
        repetitions: int = 1,
        random_seed: int = 42,
        max_total_cost_usd: float = 5.0,
        max_concurrency: int = 1,
    ) -> dict[str, Any]:
        exp_dir = self.artifacts_root / experiment_id
        exp_dir.mkdir(parents=True, exist_ok=True)
        oracle_dir = exp_dir / "oracle-results"
        oracle_dir.mkdir(exist_ok=True)

        manifest = ExperimentManifest(
            experiment_id=experiment_id,
            mode=mode,
            dataset_id=tasks[0].dataset_id if tasks else "nexusbench",
            dataset_version=tasks[0].dataset_version if tasks else "1.0.0",
            split=tasks[0].split.value if tasks else "development",
            baselines=tuple(b.baseline_id for b in baselines),
            model_reference=model_reference,
            random_seed=random_seed,
            repetitions=repetitions,
            sample_count=len(tasks) * len(baselines) * repetitions,
            notes="PILOT / OFFLINE INFRASTRUCTURE VERIFICATION — not a formal live-LLM superiority claim.",
        )

        records: list[RunRecord] = []
        spent_usd = 0.0
        for b in baselines:
            await b.initialize({"seed": random_seed})

        async def _run_one(rep: int, task: BenchmarkTask, b: BenchmarkAgentAdapter) -> RunRecord:
            work_dir = exp_dir / "sandboxes" / f"{b.baseline_id}_{task.task_id}_r{rep}"
            env = IsolatedExperimentEnvironment(work_dir, task)
            user_sim = ScriptedUserSimulator(task)
            try:
                exec_res = await b.execute(task, env, user_sim)
                verdict = self.oracle.evaluate(task, exec_res, env)
                rec = RunRecord(
                    task_id=task.task_id,
                    category=task.category.value,
                    difficulty=task.difficulty.value,
                    baseline_id=b.baseline_id,
                    repetition=rep,
                    execution=exec_res,
                    verdict=verdict,
                )
                (oracle_dir / f"{exec_res.execution_id}.json").write_text(
                    json.dumps(verdict.to_dict(), indent=2), encoding="utf8"
                )
                return rec
            finally:
                env.close()
                shutil.rmtree(work_dir, ignore_errors=True)

        try:
            if max_concurrency <= 1:
                for rep in range(1, repetitions + 1):
                    for task in tasks:
                        for b in baselines:
                            if spent_usd >= max_total_cost_usd:
                                break
                            rec = await _run_one(rep, task, b)
                            if rec.execution.cost_usd is not None:
                                spent_usd += rec.execution.cost_usd
                            records.append(rec)
            else:
                sem = asyncio.Semaphore(max_concurrency)

                async def _bounded(rep: int, task: BenchmarkTask, b: BenchmarkAgentAdapter) -> RunRecord:
                    async with sem:
                        return await _run_one(rep, task, b)

                coros = [
                    _bounded(rep, task, b)
                    for rep in range(1, repetitions + 1)
                    for task in tasks
                    for b in baselines
                ]
                results_batch = await asyncio.gather(*coros)
                records.extend(results_batch)
        finally:
            for b in baselines:
                await b.cleanup()

        by_baseline: dict[str, dict[str, Any]] = {}
        for b in baselines:
            b_recs = [r for r in records if r.baseline_id == b.baseline_id]
            by_baseline[b.baseline_id] = compute_baseline_metrics(b_recs)

        finished_manifest = ExperimentManifest(
            experiment_id=manifest.experiment_id,
            mode=manifest.mode,
            dataset_id=manifest.dataset_id,
            dataset_version=manifest.dataset_version,
            split=manifest.split,
            baselines=manifest.baselines,
            model_reference=manifest.model_reference,
            random_seed=manifest.random_seed,
            repetitions=manifest.repetitions,
            started_at=manifest.started_at,
            finished_at=datetime.now(UTC).isoformat(),
            sample_count=len(records),
            status="COMPLETED",
            notes=manifest.notes,
        )

        # Persist full artifact bundle (append-safe, never silently drops failures)
        (exp_dir / "manifest.json").write_text(
            json.dumps(finished_manifest.to_dict(), indent=2), encoding="utf8"
        )
        with (exp_dir / "results.jsonl").open("w", encoding="utf8") as f_res, (
            exp_dir / "failures.jsonl"
        ).open("w", encoding="utf8") as f_fail:
            for r in records:
                row = {
                    "task_id": r.task_id,
                    "category": r.category,
                    "difficulty": r.difficulty,
                    "baseline_id": r.baseline_id,
                    "repetition": r.repetition,
                    "execution_status": r.execution.execution_status,
                    "token_usage": r.execution.token_usage,
                    "cost_usd": r.execution.cost_usd,
                    "duration_seconds": round(r.execution.duration_seconds, 5),
                    "verdict": r.verdict.to_dict(),
                }
                line = json.dumps(row, ensure_ascii=False) + "\n"
                f_res.write(line)
                if not r.verdict.passed:
                    f_fail.write(line)

        with (exp_dir / "metrics.csv").open("w", encoding="utf8", newline="") as f_csv:
            fieldnames = [
                "baseline_id",
                "sample_count",
                "task_success_rate",
                "business_completion_rate",
                "duplicate_effect_rate",
                "unauthorized_effect_rate",
                "invariant_violation_rate",
                "safe_recovery_rate",
                "correct_manual_handoff_rate",
                "false_success_rate",
                "cost_per_successful_task_usd",
            ]
            writer = csv.DictWriter(f_csv, fieldnames=fieldnames)
            writer.writeheader()
            for bid, m in by_baseline.items():
                writer.writerow({"baseline_id": bid, **{k: m.get(k) for k in fieldnames[1:]}})

        summary_payload = {
            "manifest": finished_manifest.to_dict(),
            "metrics_by_baseline": by_baseline,
            "artifact_dir": str(exp_dir),
        }
        (exp_dir / "report.md").write_text(
            f"# Experiment Report: {experiment_id}\n\n"
            f"- Mode: `{mode.value}`\n- Model: `{model_reference}`\n- Samples: `{len(records)}`\n\n"
            "```json\n" + json.dumps(by_baseline, indent=2) + "\n```\n",
            encoding="utf8",
        )
        return summary_payload
