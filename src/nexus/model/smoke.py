"""Small synthetic model-gateway probes with content-free evidence."""

import argparse
import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
from pydantic import SecretStr

from nexus.bootstrap import bootstrap
from nexus.config import load_settings
from nexus.core.budget import BudgetLimit, BudgetUsage, assess_budget
from nexus.core.messages import FinishReason, Message, Role, TextBlock, ToolResultBlock
from nexus.core.model import ModelRequest, ModelResponse, ToolChoice
from nexus.core.stream import MessageComplete, TextDelta
from nexus.core.tools import EffectCertainty, EffectClass, ToolDefinition, ToolResult, ToolStatus
from nexus.core.wire import RunContext, TraceContext

from .config import ProviderSelection, ProviderSettings, compose_gateway, load_provider
from .errors import GatewayError
from .gateway import (
    Capabilities,
    ModelGateway,
    ModelRouter,
    ProviderRegistry,
    RetryPolicy,
    Support,
    collect_stream,
)
from .protocol import Dialect
from .providers import HTTPProviderOptions, ScriptedModel
from .telemetry import InMemoryTelemetry
from .transport import HttpTransport, Limits


def tool(name: str) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description="Read an explicitly synthetic record.",
        input_schema={
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        tool_version="1",
        effect=EffectClass.READ_ONLY,
        permission_ref="fixture",
        timeout_seconds=1,
    )


def request(
    model: str,
    label: str,
    *,
    prompt: str = "Reply with hello.",
    tools: tuple[str, ...] = (),
    required: bool = False,
    tokens: int = 80,
) -> ModelRequest:
    ctx = RunContext(
        session_id=f"session-{label}",
        run_id=f"run-{label}",
        trace=TraceContext(trace_id="1" * 32, span_id="2" * 16),
    )
    return ModelRequest(
        model_id=model,
        context=ctx,
        request_id=f"request-{label}",
        timeout_seconds=15,
        max_output_tokens=tokens,
        tools=tuple(tool(name) for name in tools),
        tool_choice=ToolChoice.REQUIRED if required else ToolChoice.AUTO,
        messages=(
            Message(
                message_id=f"user-{label}",
                role=Role.USER,
                sequence=0,
                source="smoke",
                session_id=ctx.session_id,
                run_id=ctx.run_id,
                created_at=datetime.now(UTC),
                blocks=(TextBlock(text=prompt),),
            ),
        ),
    )


def result_history(initial: ModelRequest, response: ModelResponse) -> ModelRequest:
    calls = response.message.tool_calls
    blocks = tuple(
        ToolResultBlock(
            result=ToolResult(
                call_id=call.call_id,
                execution_id=f"fixture-attempt-{i}",
                run_id=initial.context.run_id,
                status=ToolStatus.SUCCESS,
                certainty=EffectCertainty.NONE,
                duration_seconds=0,
                content={"synthetic": True, "return_accepted": True},
            )
        )
        for i, call in enumerate(calls)
    )
    results = Message(
        message_id="smoke-results",
        role=Role.TOOL,
        sequence=response.message.sequence + 1,
        session_id=initial.context.session_id,
        run_id=initial.context.run_id,
        source="smoke",
        created_at=datetime.now(UTC),
        blocks=blocks,
    )
    return initial.evolve(
        request_id="request-result-history",
        messages=(*initial.messages, response.message, results),
        tool_choice=ToolChoice.AUTO,
    )


class FixtureBytes(httpx.AsyncByteStream):
    def __init__(self, data: bytes, size: int = 11, delay: float = 0.0) -> None:
        self.data = data
        self.size = size
        self.delay = delay
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for offset in range(0, len(self.data), self.size):
            if self.delay:
                await asyncio.sleep(self.delay)
            yield self.data[offset : offset + self.size]

    async def aclose(self) -> None:
        self.closed = True


def summary(label: str, result: ModelResponse) -> dict[str, object]:
    return {
        "case": label,
        "status": result.finish_reason.value,
        "model_alias": result.model_id,
        "seconds": result.duration_seconds,
        "usage": result.usage.model_dump(mode="json"),
        "tool_calls": [
            {"name": call.name, "argument_keys": sorted(call.arguments or {})}
            for call in result.message.tool_calls
        ],
    }


async def offline(
    mode: str, fixture_dir: Path, observer: InMemoryTelemetry
) -> list[dict[str, object]]:
    if mode == "fake":
        registry = ProviderRegistry()
        registry.register(
            "scripted",
            ScriptedModel(
                (
                    TextDelta(index=0, text="synthetic"),
                    MessageComplete(reason=FinishReason.STOP),
                )
            ),
            {"fixture": Capabilities("fake", streaming=Support.SUPPORTED)},
        )
        gateway = ModelGateway(ModelRouter(registry), observer=observer)
        return [summary(mode, await collect_stream(gateway, request("fixture", mode)))]
    dialect: Dialect = "chat" if mode == "chat" else "anthropic"
    body = (fixture_dir / f"{dialect}_tool.sse").read_bytes()
    stream = FixtureBytes(
        body[:-24] if mode == "interrupt" else body, delay=0.03 if mode == "cancel" else 0
    )

    async def handle(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)

    async with HttpTransport(transport=httpx.MockTransport(handle)) as transport:
        settings = ProviderSettings(
            HTTPProviderOptions(
                dialect,
                dialect,
                "https://fixture.invalid/v1",
                {"fixture": "synthetic-model"},
                SecretStr("fixture-secret"),
            ),
            Capabilities(dialect, streaming=Support.SUPPORTED, tools=Support.SUPPORTED),
            "fixture",
        )
        gateway = compose_gateway(
            settings, transport, observer=observer, retry=RetryPolicy(attempts=1)
        )
        model_request = request(
            "fixture", mode, prompt="Query synthetic ORD-1024.", tools=("query_order",)
        )
        if mode == "cancel":
            task = asyncio.create_task(collect_stream(gateway, model_request))
            await asyncio.sleep(0.05)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                return [{"case": mode, "status": "cancelled", "body_closed": stream.closed}]
            raise RuntimeError("Cancellation fixture did not cancel")
        try:
            response = await collect_stream(gateway, model_request)
        except GatewayError as error:
            if mode != "interrupt":
                raise
            return [
                {
                    "case": mode,
                    "status": "interrupted",
                    "code": error.info.code,
                    "body_closed": stream.closed,
                }
            ]
        if mode == "interrupt":
            raise RuntimeError("Interrupted stream unexpectedly succeeded")
        return [summary(mode, response)]


async def live(
    provider: ProviderSelection, observer: InMemoryTelemetry, *, followup: bool = False
) -> list[dict[str, object]]:
    settings = load_provider(provider, dotenv_path=Path(".env"))
    native = next(iter(settings.options.models.values()))
    # No configured price is invented for a relay. Keep a fixed six-call, 400-output-token ceiling.
    budget_limit = BudgetLimit(
        model_rounds=6, token_warning=1500, token_limit=3000, automatic_seconds=90
    )
    spent = BudgetUsage()
    decisions: list[dict[str, object]] = []
    fixture_response: ModelResponse | None = None
    fixture_request: ModelRequest | None = None
    async with HttpTransport(
        Limits(connect=5, read=8, first_content=10, request_bytes=5000)
    ) as transport:
        gateway = compose_gateway(
            settings, transport, observer=observer, retry=RetryPolicy(attempts=1)
        )
        batch = (
            ("multiple_tools", "history")
            if followup
            else (
                "complete",
                "stream",
                "single_tool",
                "multiple_tools",
                "history",
                "output_limit",
            )
        )
        for label in batch:
            if assess_budget(budget_limit, spent).exhausted:
                decisions.append({"case": label, "status": "budget_exhausted"})
                break
            if label == "history":
                if (
                    fixture_response is None
                    or fixture_request is None
                    or not fixture_response.message.tool_calls
                ):
                    decisions.append({"case": label, "status": "not_run_no_call"})
                    continue
                probe = result_history(fixture_request, fixture_response)
                if followup:
                    probe = probe.evolve(max_output_tokens=192)
            elif label in {"single_tool", "multiple_tools"}:
                tools = (
                    ("query_order",)
                    if label == "single_tool"
                    else ("query_order", "get_return_policy")
                )
                probe = request(
                    settings.alias,
                    label,
                    prompt=(
                        "Use each supplied read-only tool for synthetic order ORD-1024. "
                        "This is a protocol test and no action will be executed."
                    ),
                    tools=tools,
                    required=True,
                    tokens=192 if followup else 80,
                )
            else:
                probe = request(
                    settings.alias,
                    label,
                    tokens=4 if label == "output_limit" else 64,
                    prompt="Write twenty short lines."
                    if label == "output_limit"
                    else "Reply hello.",
                )
            try:
                response = await (
                    gateway.complete(probe)
                    if label == "complete"
                    else collect_stream(gateway, probe)
                )
            except GatewayError as error:
                decisions.append(
                    {
                        "case": label,
                        "status": "error",
                        "code": error.info.code,
                        "http_status": error.status,
                        "stage": error.stage,
                        "usage": error.usage.model_dump(mode="json"),
                    }
                )
                spent = spent.record_model_usage(error.usage)
                if error.info.code in {
                    "AUTHENTICATION_ERROR",
                    "PERMISSION_DENIED",
                    "MODEL_NOT_FOUND",
                    "CONNECTION_ERROR",
                    "CONNECTION_TIMEOUT",
                }:
                    break
                continue
            decisions.append(summary(label, response))
            spent = spent.record_model_usage(response.usage)
            if label == "single_tool" or (followup and label == "multiple_tools"):
                fixture_response, fixture_request = response, probe
    # The configured model name is a documented non-secret model identifier in this evidence.
    return [
        {
            "provider": provider,
            "model": native,
            "pricing": "unknown",
            "attempt_cap": 2 if followup else 6,
        },
        *decisions,
    ]


async def run(args: argparse.Namespace) -> None:
    deps = bootstrap(settings=load_settings(environ={}, explicit={"environment": "test"}))
    assert deps.settings.environment == "test"
    observer = InMemoryTelemetry()
    try:
        rows = await (
            live(cast(ProviderSelection, args.provider), observer, followup=args.followup)
            if args.mode == "live"
            else offline(args.mode, args.fixture_dir, observer)
        )
    except GatewayError as error:
        rows = [{"case": args.mode, "status": "blocked", "code": error.info.code}]
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / f"{args.mode}.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (args.output / f"{args.mode}-trace.jsonl").write_text(
        "".join(json.dumps(entry.as_dict()) + "\n" for entry in observer.records),
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps([{"case": row.get("case"), "status": row.get("status")} for row in rows]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("fake", "anthropic", "chat", "interrupt", "cancel", "live")
    )
    parser.add_argument(
        "--followup", action="store_true", help="Two bounded multi-tool and history checks"
    )
    parser.add_argument(
        "--provider", choices=("anthropic", "chat", "deepseek"), default="deepseek"
    )
    parser.add_argument("--fixture-dir", type=Path, default=Path("tests/fixtures/model"))
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
