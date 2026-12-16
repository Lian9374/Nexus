"""Repeatable offline protocol measurements over the same HTTPX fixture bytes."""

import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import tracemalloc
from collections.abc import Awaitable, Callable
from pathlib import Path
from time import perf_counter

import httpx
from pydantic import SecretStr

from nexus.core.stream import StreamAssembler

from .config import ProviderSettings, compose_gateway
from .gateway import Capabilities, RetryPolicy, Support, close_stream, collect_stream
from .protocol import request_payload
from .providers import HTTPProviderOptions
from .smoke import FixtureBytes, request
from .sse import SSEParser
from .telemetry import InMemoryTelemetry
from .transport import HttpTransport, Limits


def _frame(content: dict[str, object], reason: str | None = None) -> bytes:
    payload = {"choices": [{"index": 0, "delta": content, "finish_reason": reason}]}
    return ("data: " + json.dumps(payload) + "\n\n").encode()


def _fixtures(tool: bytes) -> dict[str, bytes]:
    tool_frames = tool.split(b"\n\n")
    terminal = b"data: [DONE]\n\n"
    stop = _frame({}, "stop") + terminal
    return {
        "text": _frame({"content": "Hello"}) + stop,
        "large_text": _frame({"content": "text " * 400}) * 24 + stop,
        "one_tool": tool,
        "parallel_tools": tool.replace(
            next(frame for frame in tool_frames if b'"finish_reason":"tool_calls"' in frame),
            _frame(
                {
                    "tool_calls": [
                        {
                            "index": 1,
                            "id": "call-b",
                            "function": {
                                "name": "get_policy",
                                "arguments": '{"order_id":"ORD-1024"}',
                            },
                        }
                    ]
                }
            )
            + next(frame for frame in tool_frames if b'"finish_reason":"tool_calls"' in frame),
        ),
        "large_arguments": _frame(
            {
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call-a",
                        "function": {
                            "name": "query_order",
                            "arguments": json.dumps({"order_id": "A" * 32_768}),
                        },
                    }
                ]
            }
        )
        + _frame({}, "tool_calls")
        + terminal,
    }


async def measure(
    mode: str, now: Callable[[], Awaitable[int]], repetitions: int
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for sample in range(repetitions):
        begin = perf_counter()
        units = await now()
        duration = perf_counter() - begin
        rows.append(
            {
                "mode": mode,
                "sample": sample,
                "seconds": duration,
                "units": units,
                "events_per_second": units / duration
                if duration and mode in {"parse", "assemble"}
                else None,
            }
        )
    return rows


async def _cell(
    scenario: str,
    raw: bytes,
    size: int,
    repetitions: int,
) -> list[dict[str, object]]:
    all_rows: list[dict[str, object]] = []
    active = 0
    peak = 0

    async def handler(req: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)

        class Wire(FixtureBytes):
            async def aclose(self) -> None:
                nonlocal active
                if not self.closed:
                    active -= 1
                await super().aclose()

        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Wire(raw, size=size)
        )

    mock = httpx.MockTransport(handler)
    settings = ProviderSettings(
        HTTPProviderOptions(
            "chat",
            "chat",
            "https://bench.invalid/v1",
            {"fixture": "bench"},
            SecretStr("fixture"),
        ),
        Capabilities("chat", streaming=Support.SUPPORTED, tools=Support.SUPPORTED),
        "fixture",
    )
    req = request("fixture", "bench", tools=("query_order", "get_policy"))
    direct_payload = request_payload(req, "chat", "bench", streaming=True)
    telemetry = InMemoryTelemetry()
    async with (
        HttpTransport(Limits(), transport=mock) as transport,
        httpx.AsyncClient(transport=mock) as direct,
    ):
        gateway = compose_gateway(
            settings, transport, observer=telemetry, retry=RetryPolicy(attempts=1)
        )
        async with close_stream(gateway.stream(req)) as stream:
            fixture_events = [event async for event in stream]

        async def parse() -> int:
            parser = SSEParser()
            count = sum(
                1
                for offset in range(0, len(raw), size)
                for _ in parser.feed(raw[offset : offset + size])
            )
            parser.finish()
            return count

        async def assemble() -> int:
            assembler = StreamAssembler()
            for event in fixture_events:
                assembler.push(event)
            return len(fixture_events)

        async def direct_http() -> int:
            async with direct.stream(
                "POST",
                "https://bench.invalid/v1/chat/completions",
                json=direct_payload,
            ) as result:
                return len(await result.aread())

        async def routed() -> int:
            result = await collect_stream(gateway, req)
            return len(result.message.blocks)

        async def concurrent() -> int:
            requests = [req.evolve(request_id=f"bench-{i}") for i in range(16)]
            return len(await asyncio.gather(*(collect_stream(gateway, r) for r in requests)))

        for mode, callback in (
            ("parse", parse),
            ("assemble", assemble),
            ("direct_http", direct_http),
            ("gateway", routed),
            ("concurrent_16", concurrent),
        ):
            if mode == "concurrent_16" and (scenario != "one_tool" or size != 1024):
                continue
            peak = 0
            rows = await measure(mode, callback, repetitions)
            tracemalloc.start()
            await callback()
            _, peak_memory = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            all_rows.extend(
                dict(
                    row,
                    scenario=scenario,
                    chunk_bytes=size,
                    response_bytes=len(raw),
                    peak_python_bytes=peak_memory,
                    peak_connections=peak,
                )
                for row in rows
            )

        if scenario == "one_tool" and size == 1024:

            async def cancel_cleanup() -> int:
                async with close_stream(gateway.stream(req)) as stream:
                    await anext(stream)
                return int(active == 0 and gateway.active == 0)

            rows = await measure("consumer_close", cancel_cleanup, repetitions)
            all_rows.extend(
                dict(
                    row,
                    scenario=scenario,
                    chunk_bytes=size,
                    response_bytes=len(raw),
                    peak_python_bytes=None,
                    peak_connections=peak,
                )
                for row in rows
            )
    return all_rows


async def benchmark(args: argparse.Namespace) -> None:
    all_rows: list[dict[str, object]] = []
    inputs = _fixtures((args.fixtures / "chat_tool.sse").read_bytes())
    for scenario, raw in inputs.items():
        for size in (64, 1024, 8192):
            all_rows.extend(await _cell(scenario, raw, size, args.repetitions))
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "model-gateway.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    (args.output / "environment.json").write_text(
        json.dumps(
            {
                "git_base": commit,
                "working_tree_benchmark": True,
                "source_sha256": {
                    file.name: hashlib.sha256(file.read_bytes()).hexdigest()
                    for file in sorted(Path(__file__).parent.glob("*.py"))
                },
                "python": platform.python_version(),
                "platform": platform.platform(),
                "processor": platform.processor(),
                "logical_cpu": os.cpu_count(),
                "dependencies": {
                    name: importlib.metadata.version(name)
                    for name in ("httpx", "httpcore", "pydantic")
                },
                "repetitions": args.repetitions,
                "seed": None,
                "fixture": "P1.2 SSE v1; deterministic",
                "transport": "HTTPX MockTransport, no provider or network latency",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(all_rows)} measurements")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=Path("tests/fixtures/model"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=15)
    options = parser.parse_args()
    if options.repetitions < 1:
        parser.error("repetitions must be positive")
    asyncio.run(benchmark(options))


if __name__ == "__main__":
    main()
