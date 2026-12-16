"""Reproducible runtime timing and controlled safety ablations."""

import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import platform
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from nexus.core.budget import BudgetLimit
from nexus.core.messages import Message, Role, TextBlock
from nexus.core.model import ModelRequest, ToolChoice
from nexus.core.tools import (
    CancellationContext,
    EffectCertainty,
    ToolCall,
    ToolExecutionContext,
)
from nexus.model.gateway import collect_stream
from nexus.tools.batch import dispatch_batch
from nexus.tools.builtins import definition
from nexus.tools.dispatcher import RunBinding, RunWriteFence, ToolBudget, ToolDispatcher
from nexus.tools.fixtures import FakeTool, FixtureLedger
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler

from .demo import (
    COMMERCE,
    FixtureModel,
    Script,
    calls_reply,
    commerce_evidence,
    commerce_plan,
    feedback,
    gateway_for,
    request_for,
    setup,
    summary,
    text_reply,
    unknown_tools,
    write_json,
)
from .engine import AgentRuntime
from .policy import AgentConfig, EvidenceVerifier


class IgnoreProgress:
    def __init__(self, limit: int, repeats: int) -> None:
        pass

    def observe(self, calls: tuple[ToolCall, ...], results: tuple[object, ...]) -> None:
        return None


async def timing(repeats: int, output: Path) -> None:
    rows: list[dict[str, str | float | int]] = []
    for mode in ("gateway", "general", "commerce", "serial", "parallel"):
        for trial in range(repeats + 1):
            names = COMMERCE if mode == "commerce" else frozenset()
            plan = commerce_plan if mode == "commerce" else lambda _: text_reply("fixture")
            registry = None
            fixture = None
            if mode in {"serial", "parallel"}:
                names = frozenset({"read"})
                registry = ToolRegistry()
                fixture = FakeTool(delay=0.025, result={"synthetic": True})
                registry.register(definition("read", "Timed read fixture", {}), fixture)

                def plan(request: ModelRequest) -> Script:
                    if feedback(request):
                        return text_reply("done")
                    return calls_reply(*((f"read-{i}", "read", {}) for i in range(8)))

            request = request_for(names)
            model = FixtureModel(plan)
            gateway = gateway_for(model)
            config = AgentConfig(
                "demo", "fixture", names, parallel_tools=1 if mode == "serial" else 4
            )
            verifier = EvidenceVerifier(commerce_evidence) if mode == "commerce" else None
            runtime, _, events, journal = setup(
                gateway, config, registry=registry, verifier=verifier
            )
            started = perf_counter()
            if mode == "gateway":
                direct = Message(
                    role=Role.USER,
                    message_id="direct-user",
                    sequence=1,
                    session_id=request.context.session_id,
                    run_id=request.context.run_id,
                    source="benchmark",
                    created_at=datetime.now(UTC),
                    blocks=(TextBlock(text=request.user_input),),
                )
                await collect_stream(
                    gateway,
                    ModelRequest(
                        context=request.context,
                        request_id="direct-model",
                        model_id="fixture",
                        messages=(direct,),
                        tool_choice=ToolChoice.NONE,
                        max_output_tokens=256,
                        timeout_seconds=10,
                    ),
                )
                outcome, calls, attempts = "stop", 0, 0
            else:
                result = await runtime.run(request)
                outcome, calls, attempts = (
                    result.outcome.value,
                    result.tool_calls,
                    result.execution_attempts,
                )
            elapsed = perf_counter() - started
            if trial:
                rows.append(
                    {
                        "mode": mode,
                        "sample": trial,
                        "seconds": elapsed,
                        "model_calls": len(model.requests),
                        "tool_calls": calls,
                        "execution_attempts": attempts,
                        "outcome": outcome,
                        "peak_tools": fixture.peak if fixture else 0,
                        "tool_queue_seconds": sum(
                            r.queue_seconds for r in journal.records() if r.state == "starting"
                        ),
                        "events": len(events.for_run(request.context.run_id)),
                    }
                )
    with (output / "runtime-benchmark.csv").open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


async def ablation(output: Path) -> None:
    reports: dict[str, object] = {}
    names = frozenset({"query_order"})

    def progress_plan(req: ModelRequest) -> Script:
        return calls_reply((req.request_id, "query_order", {"order_id": "ORD-1024"}))

    scope = AgentConfig("demo", "fixture", names, budget=BudgetLimit(model_rounds=6))
    for mode in ("with_progress", "without_progress"):
        gateway = gateway_for(FixtureModel(progress_plan))
        runtime, sessions, events, _ = setup(gateway, scope)
        if mode == "without_progress":
            runtime = AgentRuntime(replace(runtime.deps, progress_factory=IgnoreProgress), (scope,))
        report = await runtime.run(request_for(names))
        reports[mode] = summary(report)
        (output / f"{mode}.jsonl").write_text(
            "".join(
                event.model_dump_json() + "\n"
                for event in events.for_run(report.run.context.run_id)
            ),
            encoding="utf-8",
        )
        assert sessions.get("fixture-tenant", report.run.context.session_id) is not None
    names = frozenset({"write_a", "write_b"})
    for guarded in (True, False):
        # This control exercises the existing P1.3 dispatcher contract on a fresh local SQLite fixture.
        # The production AgentRuntime always supplies the fence.
        label = "with_guard" if guarded else "without_guard"
        ledger = FixtureLedger(output / f"{label}.sqlite")
        journal = MemoryJournal()
        dispatcher = ToolDispatcher(
            unknown_tools(ledger), PermissionEngine(), ToolScheduler(), journal
        )
        request = request_for(names, writing=True)
        cfg = AgentConfig("demo", "fixture", names)
        grant = request.actor.grant(request.context, cfg)
        binding = RunBinding(
            grant,
            dispatcher.permissions.discover(dispatcher.registry, grant),
            ToolBudget(cfg.budget),
            "fixture-cancel",
            write_fence=RunWriteFence() if guarded else None,
        )
        dispatcher.bind(binding)
        batch = await dispatch_batch(
            dispatcher,
            tuple(
                (
                    ToolCall(
                        call_id=f"call-{i}",
                        run_id=request.context.run_id,
                        message_id="fixture-model",
                        name=name,
                        complete=True,
                        arguments={},
                    ),
                    ToolExecutionContext(
                        actor_ref=grant.actor,
                        tenant_ref=grant.tenant,
                        run=grant.context,
                        call_id=f"call-{i}",
                        cancellation=CancellationContext(token_ref="fixture-cancel"),
                    ),
                )
                for i, name in enumerate(sorted(names))
            ),
        )
        await dispatcher.scheduler.drain()
        expected = 1 if guarded else 2
        actual = ledger.read()
        assert batch.results[0].certainty is EffectCertainty.UNKNOWN
        assert len(actual) == expected and binding.budget.attempts == expected
        reports[label] = {
            "attempts": binding.budget.attempts,
            "ledger": actual,
            "results": [r.model_dump(mode="json") for r in batch.results],
        }
        journal.export(output / f"{label}.jsonl")
    write_json(output / "ablation.json", reports)


async def run(output: Path, repeats: int) -> None:
    output.mkdir(parents=True, exist_ok=False)
    await timing(repeats, output)
    await ablation(output)
    paths = [*Path("src/nexus/runtime").glob("*.py"), Path("src/nexus/tools/dispatcher.py")]
    write_json(
        output / "environment.json",
        {
            "git_base": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "source_sha256": {
                p.as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths
            },
            "os": platform.platform(),
            "python": platform.python_version(),
            "dependencies": {
                name: importlib.metadata.version(name)
                for name in ("pydantic", "httpx", "jsonschema")
            },
            "repeats": repeats,
            "warmup": 1,
            "seed": None,
            "synthetic_read_delay_seconds": 0.025,
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=15)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    asyncio.run(run(args.output, args.repeats))


if __name__ == "__main__":
    main()
