"""Independent supplemental checks for actual late commit and SDK activity retry."""
import argparse
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Event

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

with workflow.unsafe.imports_passed_through():
    from lab import AMOUNT, dispatch_attempt, init, oracle


@activity.defn
async def refund_with_retry(root):
    first = activity.info().attempt == 1
    result = await asyncio.to_thread(
        dispatch_attempt, Path(root), "A", "contract", "approval-1", AMOUNT,
        "refund", 1, "lost_response" if first else "none", 0,
    )
    if result["outcome"] == "timeout":
        raise TimeoutError("Simulated lost payment response after commit")
    return dict(result, sdk_attempt=activity.info().attempt)


@workflow.defn
class RetryProbe:
    @workflow.run
    async def run(self, root):
        return await workflow.execute_activity(
            refund_with_retry, root, start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )


def late_commit(root):
    init(root, "E01")
    commit = Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        def late_provider():
            if not commit.wait(5):
                raise TimeoutError("late-provider gate was not released")
            return dispatch_attempt(root, "A", "contract", "approval-1", AMOUNT,
                                    "refund", 1, "none", 0)

        pending = executor.submit(late_provider)
        before = oracle(root)[0]
        commit.set()
        provider = pending.result(timeout=5)
    after = oracle(root)[0]
    if before["transactions"] or len(after["transactions"]) != 1:
        raise AssertionError("Expected the provider to commit after the simulated caller timeout")
    (root / "trace.json").write_text(
        json.dumps(dict(before=before, after=after, provider=provider), indent=2), encoding="utf-8"
    )


async def temporal_retry(root, binary):
    init(root, "E01")
    async with await WorkflowEnvironment.start_local(dev_server_existing_path=binary) as environment:
        async with Worker(environment.client, task_queue="nexus-phase0-retry-probe",
                          workflows=[RetryProbe], activities=[refund_with_retry]):
            handle = await environment.client.start_workflow(
                RetryProbe.run, str(root), id="nexus-phase0-retry-probe",
                task_queue="nexus-phase0-retry-probe",
            )
            result = await handle.result()
            history = await handle.fetch_history()
    snapshot, total, duplicate, *_ = oracle(root)
    if result["sdk_attempt"] != 2 or duplicate or total != AMOUNT:
        raise AssertionError("Expected SDK retry and exactly one authoritative payment")
    (root / "temporal-history.json").write_text(history.to_json(), encoding="utf-8")
    (root / "trace.json").write_text(
        json.dumps(dict(result=result, oracle=snapshot), indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--temporal-binary", required=True)
    args = parser.parse_args()
    late_commit(args.output / "late-commit")
    asyncio.run(temporal_retry(args.output / "temporal-retry", args.temporal_binary))
    print("Late commit and Temporal retry probes passed.")
