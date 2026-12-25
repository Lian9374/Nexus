"""Unit tests for Section 17 Multi-Agent Orchestration: Fork Prefix & Coordinator Bounded Rework."""

import asyncio

from nexus.delegation import (
    ContextInheritanceMode,
    ContextIsolationPolicy,
    CoordinatorOrchestrator,
    CoordinatorStepRecord,
    DelegationRequest,
    SubagentExecutionMode,
    VerificationVerdict,
)


def test_fork_subagent_inherits_sanitized_prefix_without_leaking_secrets() -> None:
    policy = ContextIsolationPolicy()
    req = DelegationRequest(
        task_id="task-fork-1",
        parent_run_id="run-parent",
        root_run_id="run-root",
        target_agent="order-investigator",
        objective="Inspect ORD-1024 fulfillment state",
        tenant_id="tenant-commerce",
        actor_id="operator-1",
        input_references={"order_id": "ORD-1024", "api_key": "sk-should-be-stripped"},
        context_mode=ContextInheritanceMode.FORK_PREFIX,
        execution_mode=SubagentExecutionMode.IN_PROCESS,
        fork_prefix_messages=(
            {"role": "user", "content": "Investigate ORD-1024", "authorization": "Bearer secret"},
            {"role": "assistant", "content": "Checking order and inventory next."},
        ),
    )
    prompt, filtered = policy.build_isolated_input(
        req, expected_tenant="tenant-commerce", expected_actor="operator-1"
    )
    assert "Inherited Parent Context Prefix" in prompt
    assert "Checking order and inventory next." in prompt
    assert "sk-should-be-stripped" not in prompt
    assert "Bearer secret" not in prompt
    assert "[REDACTED]" in prompt
    assert filtered == {"order_id": "ORD-1024"}


def test_coordinator_workflow_pass_after_bounded_rework_and_exhaustion_cap() -> None:
    async def _explore(obj: str) -> CoordinatorStepRecord:
        return CoordinatorStepRecord(
            stage="explore",
            agent_id="order-investigator",
            attempt=1,
            summary="Found ORD-1024 PAID & SKU-HEADPHONES-WHITE available=10",
            evidence_references=("order:ORD-1024", "sku:SKU-HEADPHONES-WHITE"),
        )

    async def _plan(obj: str, exp: CoordinatorStepRecord) -> CoordinatorStepRecord:
        return CoordinatorStepRecord(
            stage="plan",
            agent_id="commerce-supervisor",
            attempt=1,
            summary="Plan 4-step product-exchange proposal",
            evidence_references=("plan:exchange-1024",),
        )

    async def _worker(
        obj: str, plan: CoordinatorStepRecord, feedback: tuple[str, ...], attempt: int
    ) -> CoordinatorStepRecord:
        return CoordinatorStepRecord(
            stage="worker",
            agent_id="finance-investigator",
            attempt=attempt,
            summary=f"Attempt {attempt} draft with feedback={len(feedback)}",
            evidence_references=(f"draft:v{attempt}",),
            findings={"attempt": attempt, "refund_checked": attempt >= 2},
        )

    async def _verify_pass_on_2(
        obj: str, work: CoordinatorStepRecord, attempt: int
    ) -> CoordinatorStepRecord:
        if attempt == 1:
            return CoordinatorStepRecord(
                stage="verify",
                agent_id="result-reviewer",
                attempt=attempt,
                summary="Missing refund ceiling check",
                verdict=VerificationVerdict.FAIL,
                evidence_references=("verify:fail-1",),
            )
        return CoordinatorStepRecord(
            stage="verify",
            agent_id="result-reviewer",
            attempt=attempt,
            summary="All invariants verified",
            verdict=VerificationVerdict.PASS,
            evidence_references=("verify:pass-2",),
        )

    async def _verify_always_fail(
        obj: str, work: CoordinatorStepRecord, attempt: int
    ) -> CoordinatorStepRecord:
        return CoordinatorStepRecord(
            stage="verify",
            agent_id="result-reviewer",
            attempt=attempt,
            summary=f"Still invalid at attempt {attempt}",
            verdict=VerificationVerdict.FAIL,
        )

    async def _run() -> None:
        coord = CoordinatorOrchestrator(max_rework_rounds=2)

        # Case 1: Fails attempt 1 -> bounded rework -> PASS on attempt 2
        ok = await coord.execute(
            "Handle ORD-1024 exchange",
            explore_fn=_explore,
            plan_fn=_plan,
            worker_fn=_worker,
            verify_fn=_verify_pass_on_2,
        )
        assert ok.delivered is True
        assert ok.verdict is VerificationVerdict.PASS
        assert ok.rework_rounds == 1
        assert [s.stage for s in ok.steps] == [
            "explore",
            "plan",
            "worker",
            "verify",
            "worker",
            "verify",
        ]
        assert "verify:pass-2" in ok.evidence_references

        # Case 2: Always fails -> stops cleanly after max_rework_rounds=2 (3 total worker/verify pairs)
        failed = await coord.execute(
            "Invalid task",
            explore_fn=_explore,
            plan_fn=_plan,
            worker_fn=_worker,
            verify_fn=_verify_always_fail,
        )
        assert failed.delivered is False
        assert failed.verdict is VerificationVerdict.FAIL
        assert failed.rework_rounds == 2
        assert len(failed.failure_reasons) == 3

    asyncio.run(_run())
