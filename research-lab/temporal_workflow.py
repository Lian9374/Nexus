"""Temporal activity adapter and deterministic workflow."""
import asyncio
from datetime import timedelta
from pathlib import Path

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from lab import dispatch_attempt


@activity.defn
async def provider_attempt(args):
    return await asyncio.to_thread(dispatch_attempt, Path(args[0]), *args[1:])


@workflow.defn
class ToolAttemptWorkflow:
    @workflow.run
    async def run(self, args):
        return await workflow.execute_activity(
            provider_attempt, args, start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
