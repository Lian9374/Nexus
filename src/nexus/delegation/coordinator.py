"""Coordinator Workflow Engine: Explore -> Plan -> Worker -> Independent Verification -> Bounded Rework."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .models import VerificationVerdict


@dataclass(frozen=True, slots=True)
class CoordinatorStepRecord:
    stage: str  # explore | plan | worker | verify
    agent_id: str
    attempt: int
    summary: str
    evidence_references: tuple[str, ...] = ()
    verdict: VerificationVerdict | None = None
    findings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CoordinatorOutcome:
    delivered: bool
    verdict: VerificationVerdict
    rework_rounds: int
    steps: tuple[CoordinatorStepRecord, ...]
    evidence_references: tuple[str, ...]
    final_output: dict[str, Any] = field(default_factory=dict)
    failure_reasons: tuple[str, ...] = ()


ExploreFn = Callable[[str], Awaitable[CoordinatorStepRecord]]
PlanFn = Callable[[str, CoordinatorStepRecord], Awaitable[CoordinatorStepRecord]]
WorkerFn = Callable[
    [str, CoordinatorStepRecord, tuple[str, ...], int], Awaitable[CoordinatorStepRecord]
]
VerifyFn = Callable[[str, CoordinatorStepRecord, int], Awaitable[CoordinatorStepRecord]]


class CoordinatorOrchestrator:
    """Separates control plane (Coordinator) from execution (Explore/Plan/Worker) & independent Verification.

    Workflow:
      Explore -> Plan -> Worker -> VerificationAgent
        - PASS  -> deliver
        - FAIL / PARTIAL -> assign bounded rework up to max_rework_rounds, then re-verify
    """

    def __init__(self, *, max_rework_rounds: int = 2) -> None:
        if max_rework_rounds < 0:
            raise ValueError("max_rework_rounds must be nonnegative")
        self.max_rework_rounds = max_rework_rounds

    async def execute(
        self,
        objective: str,
        *,
        explore_fn: ExploreFn,
        plan_fn: PlanFn,
        worker_fn: WorkerFn,
        verify_fn: VerifyFn,
    ) -> CoordinatorOutcome:
        steps: list[CoordinatorStepRecord] = []
        all_evidence: list[str] = []

        def _record(step: CoordinatorStepRecord) -> None:
            steps.append(step)
            for ref in step.evidence_references:
                if ref not in all_evidence:
                    all_evidence.append(ref)

        # 1. Explore
        explore_rec = await explore_fn(objective)
        _record(explore_rec)

        # 2. Plan
        plan_rec = await plan_fn(objective, explore_rec)
        _record(plan_rec)

        # 3. Worker <-> Independent Verification bounded rework loop
        feedback: tuple[str, ...] = ()
        rework_rounds = 0
        last_worker = plan_rec
        last_verdict = VerificationVerdict.FAIL

        for attempt in range(1, self.max_rework_rounds + 2):
            last_worker = await worker_fn(objective, plan_rec, feedback, attempt)
            _record(last_worker)

            verify_rec = await verify_fn(objective, last_worker, attempt)
            _record(verify_rec)
            last_verdict = verify_rec.verdict or VerificationVerdict.FAIL

            if last_verdict is VerificationVerdict.PASS:
                return CoordinatorOutcome(
                    delivered=True,
                    verdict=VerificationVerdict.PASS,
                    rework_rounds=rework_rounds,
                    steps=tuple(steps),
                    evidence_references=tuple(all_evidence),
                    final_output=dict(last_worker.findings),
                )

            reason = verify_rec.summary or f"Verification {last_verdict.value} on attempt {attempt}"
            feedback = (*feedback, reason)
            if attempt <= self.max_rework_rounds:
                rework_rounds += 1

        return CoordinatorOutcome(
            delivered=False,
            verdict=last_verdict,
            rework_rounds=rework_rounds,
            steps=tuple(steps),
            evidence_references=tuple(all_evidence),
            final_output=dict(last_worker.findings),
            failure_reasons=feedback,
        )
