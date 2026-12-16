"""Repeatable synthetic failures, HTTP loopback oracle, and overhead samples."""

import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import json
import os
import platform
import statistics
import subprocess
import tracemalloc
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter

from nexus.core.budget import BudgetLimit
from nexus.core.tools import (
    CancellationContext,
    EffectClass,
    ToolCall,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from nexus.core.wire import RunContext, TraceContext

from .adapters import HttpPolicy, HTTPTool
from .batch import dispatch_batch
from .builtins import definition
from .dispatcher import RunBinding, ToolBudget, ToolDispatcher
from .fixtures import FakeTool, FixtureLedger, MockWrite
from .journal import ExecutionRecord, MemoryJournal
from .middleware import ToolHooks
from .permissions import PermissionEngine, RunGrant
from .registry import ToolRegistry
from .scheduler import ToolScheduler
from .types import ExecutionPolicy, SyncTool, ToolImplementation, ToolOutcome


@asynccontextmanager
async def fault_server(ledger: FixtureLedger) -> AsyncIterator[str]:
    tasks: set[asyncio.Task[None]] = set()

    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        tasks.add(task)
        try:
            header = await reader.readuntil(b"\r\n\r\n")
            parts = header.split(b"\r\n")
            _, route, _ = parts[0].split(b" ", 2)
            length = next(
                (
                    int(line.partition(b":")[2])
                    for line in parts[1:]
                    if line.lower().startswith(b"content-length:")
                ),
                0,
            )
            if length:
                await reader.readexactly(length)
            if route == b"/write-lost":
                ledger.commit("same-fixture-intent")
                writer.transport.abort()
                return
            if route == b"/slow":
                await asyncio.sleep(0.15)
            code = int(route[8:]) if route.startswith(b"/status/") else 200
            data = b'{"synthetic":true}'
            if route == b"/invalid":
                data = b"{invalid"
            if route == b"/large":
                data = b"x" * 4096
            if route == b"/redirect":
                code = 307
            extra = b"Location: https://untrusted.invalid/\r\n" if code == 307 else b""
            result = (
                f"HTTP/1.1 {code} Fixture\r\nContent-Length: {len(data)}\r\n"
                "Content-Type: application/json\r\nConnection: close\r\n"
            ).encode()
            writer.write(result + extra + b"\r\n" + data)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            return
        finally:
            tasks.discard(task)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    try:
        async with server:
            address = server.sockets[0].getsockname()
            yield f"http://127.0.0.1:{address[1]}"
    finally:
        if tasks:
            await asyncio.gather(*tuple(tasks), return_exceptions=True)


def setup(
    implementations: dict[str, ToolImplementation],
    *,
    effect: EffectClass = EffectClass.READ_ONLY,
    allow: bool = True,
    concurrency: int = 4,
    journal: MemoryJournal | None = None,
    timeout: float = 0.3,
) -> tuple[ToolDispatcher, RunBinding, MemoryJournal]:
    registry = ToolRegistry()
    permissions = PermissionEngine()
    for name, implementation in implementations.items():
        registry.register(
            definition(name, "Deterministic local fixture.", {}, effect=effect, timeout=timeout),
            implementation,
            policy=ExecutionPolicy(queue_timeout=1),
        )
    context = RunContext(
        session_id="experiment-session",
        run_id="experiment-run",
        trace=TraceContext(trace_id="5" * 32, span_id="6" * 16),
    )
    grant = RunGrant(
        context,
        "experiment-actor",
        "experiment-tenant",
        frozenset(implementations) if allow else frozenset(),
        allow_effects=frozenset({effect}),
    )
    binding = RunBinding(
        grant,
        permissions.discover(registry, grant),
        ToolBudget(BudgetLimit(tool_calls=10_000, automatic_seconds=120)),
        "experiment-cancel",
    )
    store = journal or MemoryJournal()
    engine = ToolDispatcher(
        registry, permissions, ToolScheduler(concurrency, 64), store, middleware=(ToolHooks(),)
    )
    engine.bind(binding)
    return engine, binding, store


def pair(binding: RunBinding, name: str, call_id: str) -> tuple[ToolCall, ToolExecutionContext]:
    scope = binding.grant
    return (
        ToolCall(
            call_id=call_id,
            name=name,
            message_id="message",
            run_id=scope.context.run_id,
            complete=True,
            arguments={},
            intent_ref="same-fixture-intent",
        ),
        ToolExecutionContext(
            actor_ref=scope.actor,
            tenant_ref=scope.tenant,
            run=scope.context,
            call_id=call_id,
            cancellation=CancellationContext(token_ref=binding.cancellation_ref),
            intent_ref="same-fixture-intent",
        ),
    )


async def fault_matrix(output: Path) -> list[dict[str, object]]:
    output.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, object]] = []
    for scenario in ("T01", "T02", "T03", "T04", "T05", "T06-A", "T06-B", "T07"):
        ledger = FixtureLedger(output / f"{scenario}.sqlite")
        effect = EffectClass.READ_ONLY if scenario == "T04" else EffectClass.WRITE
        target = {"T06-A": "starting", "T06-B": "success"}.get(scenario)

        class FaultJournal(MemoryJournal):
            def append(self, record: ExecutionRecord, *, fail_state: str | None = target) -> None:
                if record.state == fail_state:
                    raise OSError("fixture journal failure")
                super().append(record)

        store = FaultJournal()
        result: tuple[ToolResult, ...]
        if scenario == "T03":
            async with (
                fault_server(ledger) as origin,
                HTTPTool(
                    HttpPolicy(
                        origin + "/write-lost",
                        "127.0.0.1",
                        frozenset({origin}),
                        method="POST",
                        allow_test_loopback=True,
                    ),
                    effect=effect,
                ) as tool,
            ):
                engine, binding, _ = setup({"write": tool}, effect=effect, journal=store)
                result = (await engine.dispatch(*pair(binding, "write", "call")),)
        else:
            writer = SyncTool(
                MockWrite(
                    ledger, mode="late" if scenario == "T05" else "confirm", delay=0.20
                ).execute_sync
            )
            fixture: ToolImplementation = (
                FakeTool(delay=0.015, result={"ok": True}) if scenario == "T04" else writer
            )
            entries = {"write": fixture}
            if scenario == "T07":
                entries["other_write"] = writer
            engine, binding, _ = setup(
                entries, effect=effect, allow=scenario != "T01", journal=store
            )
            if scenario == "T04":
                result = (
                    await dispatch_batch(
                        engine, [pair(binding, "write", f"call-{i}") for i in range(9)]
                    )
                ).results
            elif scenario == "T05":
                task = asyncio.create_task(engine.dispatch(*pair(binding, "write", "call")))
                async with asyncio.timeout(1):
                    while not any(row.state == "starting" for row in store.records()):
                        await asyncio.sleep(0.001)
                binding.cancellation.set()
                result = (await task,)
            elif scenario == "T07":
                result = tuple(
                    await asyncio.gather(
                        engine.dispatch(*pair(binding, "write", "call-a")),
                        engine.dispatch(*pair(binding, "other_write", "call-b")),
                    )
                )
            else:
                result = (await engine.dispatch(*pair(binding, "write", "call")),)
        drained = await engine.scheduler.drain()
        effects = ledger.read()
        expected = {
            "T01": 0,
            "T02": 1,
            "T03": 1,
            "T04": 0,
            "T05": 1,
            "T06-A": 0,
            "T06-B": 1,
            "T07": 2,
        }[scenario]
        assert len(effects) == expected and drained and engine.scheduler.active == 0
        store.export(output / f"{scenario}-journal.jsonl")
        results.append(
            {
                "case": scenario,
                "effects": effects,
                "peak_tool_execution": engine.scheduler.peak,
                "drained": drained,
                "tool_results": [row.model_dump(mode="json") for row in result],
                "journal_attempts": sum(row.state == "starting" for row in store.records()),
            }
        )
    (output / "oracle-results.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return results


async def _direct_batch(
    fake: FakeTool,
    calls: list[tuple[ToolCall, ToolExecutionContext]],
    width: int,
) -> list[float]:
    permits = asyncio.Semaphore(width)

    async def direct(context: ToolExecutionContext) -> float:
        began = perf_counter()
        async with permits:
            await fake.execute({}, context)
        return perf_counter() - began

    return await asyncio.gather(*(direct(context) for _, context in calls))


async def benchmark(output: Path, repetitions: int = 12) -> None:
    output.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = []
    for concurrency in (1, 5, 10, 20):
        for mode in ("direct", "sequential", "parallel"):
            for sample in range(repetitions + 1):
                fake = FakeTool(delay=0.025, result={"ok": True})
                engine, binding, store = setup({"read": fake}, concurrency=concurrency)
                calls = [pair(binding, "read", f"call-{i}") for i in range(20)]
                tracemalloc.start()
                start = perf_counter()
                failures = 0
                direct_latencies: list[float] = []
                if mode == "direct":
                    direct_latencies = await _direct_batch(fake, calls, concurrency)
                else:
                    batch = await dispatch_batch(
                        engine, calls, parallel=mode == "parallel", width=20
                    )
                    failures = sum(r.status is not ToolStatus.SUCCESS for r in batch.results)
                elapsed = perf_counter() - start
                _, peak_memory = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                if sample:
                    records = [r for r in store.records() if r.state == "success"]
                    latencies = sorted(
                        direct_latencies or [r.elapsed_seconds for r in records]
                    ) or [elapsed]

                    rows.append(
                        dict(
                            mode=mode,
                            concurrency=concurrency,
                            sample=sample,
                            calls=len(calls),
                            wall_s=elapsed,
                            throughput=len(calls) / elapsed,
                            failures=failures,
                            peak_active=fake.peak,
                            peak_python_bytes=peak_memory,
                            p50_s=latencies[round((len(latencies) - 1) * 0.50)],
                            p95_s=latencies[round((len(latencies) - 1) * 0.95)],
                            p99_s=latencies[round((len(latencies) - 1) * 0.99)],
                            median_queue_s=statistics.median(r.queue_seconds for r in records)
                            if records
                            else 0,
                        )
                    )
    fake = FakeTool(result={"ok": True})
    engine, binding, store = setup({"read": fake})
    item = engine.registry.get("read")
    tool, context = pair(binding, "read", "measure")
    known = (await engine.dispatch(tool, context)).execution_id
    sample_record = next(r for r in store.records() if r.execution_id == known)
    for case in (
        "direct_one",
        "schema",
        "permission",
        "middleware",
        "journal",
        "dispatch_one",
        "timeout",
        "cancel",
    ):
        for sample in range(repetitions):
            start = perf_counter()
            if case == "direct_one":
                await fake.execute({}, context)
            elif case == "schema":
                item.inputs.validate({})
            elif case == "permission":
                engine.permissions.decide(item, binding.grant)
            elif case == "middleware":
                from .middleware import ExecutionFrame, call_chain

                args = ExecutionFrame("read", "1", "measure", {}, context)

                async def execute() -> ToolOutcome:
                    return ToolOutcome()

                await call_chain(engine.middleware, args, execute)
            elif case == "journal":
                store.append(sample_record)
            elif case in {"timeout", "cancel"}:
                sleepy, scope, _ = setup({"read": FakeTool(delay=0.03)}, timeout=0.01)
                current = asyncio.create_task(sleepy.dispatch(*pair(scope, "read", "fault")))
                if case == "cancel":
                    while sleepy.scheduler.active == 0:
                        await asyncio.sleep(0)
                    start = perf_counter()
                    scope.cancellation.set()
                await current
                assert await sleepy.scheduler.drain()
            else:
                await engine.dispatch(*pair(binding, "read", f"overhead-{sample}"))
            elapsed = perf_counter() - start
            rows.append(
                dict(
                    mode=case,
                    concurrency=1,
                    sample=sample,
                    calls=1,
                    wall_s=elapsed,
                    throughput=1 / elapsed,
                    failures=0,
                    peak_active=engine.scheduler.active,
                    peak_python_bytes=None,
                    p50_s=None,
                    p95_s=None,
                    p99_s=None,
                    median_queue_s=None,
                )
            )
    with (output / "tool-benchmark.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    meta = {
        "git_base": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "python": platform.python_version(),
        "os": platform.platform(),
        "logical_cpu": os.cpu_count(),
        "dependencies": {
            name: importlib.metadata.version(name) for name in ("httpx", "pydantic", "jsonschema")
        },
        "source_sha256": {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(Path(__file__).parent.glob("*.py"))
        },
        "data": "synthetic",
        "repetitions": repetitions,
        "seed": None,
        "warmup_per_batch_config": 1,
        "tool_delay_seconds": 0.025,
        "rows": len(rows),
    }
    (output / "environment.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("faults", "benchmark"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.kind == "faults":
        asyncio.run(fault_matrix(args.output))
    else:
        asyncio.run(benchmark(args.output))


if __name__ == "__main__":
    main()
