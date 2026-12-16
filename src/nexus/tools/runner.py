"""Finite P1.3 model-to-tool integration. This is not the Agent Loop."""

import argparse
import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from nexus.bootstrap.memory import InMemoryEventSink
from nexus.core.budget import BudgetLimit
from nexus.core.messages import FinishReason, Message, Role, TextBlock, ToolResultBlock
from nexus.core.model import ModelRequest, ToolChoice
from nexus.core.stream import (
    MessageComplete,
    TextDelta,
    ToolArgumentsDelta,
    ToolCallComplete,
    ToolCallStart,
)
from nexus.core.tools import CancellationContext, ToolExecutionContext
from nexus.core.wire import JsonValue, RunContext, TraceContext
from nexus.model.config import compose_gateway, load_provider
from nexus.model.errors import GatewayError
from nexus.model.gateway import (
    Capabilities,
    ModelGateway,
    ModelRouter,
    ProviderRegistry,
    RetryPolicy,
    Support,
    collect_stream,
)
from nexus.model.protocol import Dialect
from nexus.model.providers import ScriptedModel
from nexus.model.telemetry import InMemoryTelemetry
from nexus.model.transport import HttpTransport, Limits

from .batch import dispatch_batch
from .builtins import install_builtins
from .dispatcher import RunBinding, ToolBudget, ToolDispatcher
from .journal import MemoryJournal
from .permissions import PermissionEngine, RunGrant
from .registry import ToolRegistry
from .scheduler import ToolScheduler
from .telemetry import metrics

TOOLS = frozenset(
    {"query_order", "get_return_policy", "query_warehouse_receipt", "calculate_refund"}
)


def scripted_gateway(observer: InMemoryTelemetry) -> ModelGateway:
    registry = ProviderRegistry()
    scripted = ScriptedModel(
        (
            TextDelta(index=0, text="Fixture observed eligible_refund_minor=29900."),
            MessageComplete(reason=FinishReason.STOP),
        ),
        {
            "request-p13-0": (
                ToolCallStart(index=0, call_id="fixture-query", name="query_order"),
                ToolCallStart(index=1, call_id="fixture-calc", name="calculate_refund"),
                ToolArgumentsDelta(
                    index=0, call_id="fixture-query", fragment='{"order_id":"ORD-1024"}'
                ),
                ToolArgumentsDelta(
                    index=1,
                    call_id="fixture-calc",
                    fragment='{"order_id":"ORD-1024","sku":"headphones"}',
                ),
                ToolCallComplete(index=0, call_id="fixture-query"),
                ToolCallComplete(index=1, call_id="fixture-calc"),
                MessageComplete(reason=FinishReason.TOOL_CALLS),
            )
        },
    )
    registry.register(
        "scripted",
        scripted,
        {
            "fixture": Capabilities(
                "scripted",
                streaming=Support.SUPPORTED,
                tools=Support.SUPPORTED,
            )
        },
    )
    return ModelGateway(ModelRouter(registry), observer=observer)


async def run(
    gateway: ModelGateway, model: str, output: Path, *, max_turns: int = 4
) -> dict[str, object]:
    ctx = RunContext(
        session_id="session-p13",
        run_id="run-p13",
        trace=TraceContext(trace_id="3" * 32, span_id="4" * 16),
    )
    now = datetime.now(UTC)
    messages = [
        Message(
            role=Role.USER,
            message_id="message-p13-user",
            sequence=0,
            session_id=ctx.session_id,
            run_id=ctx.run_id,
            source="synthetic",
            created_at=now,
            blocks=(
                TextBlock(
                    text="查询合成订单 ORD-1024，核实已通过退货验收的耳机可退金额。"
                    "用查询工具取得证据，调用 calculate_refund 核算金额，然后简要回答。"
                    "只做查询和核算。sku 是 headphones。"
                ),
            ),
        )
    ]
    registry = ToolRegistry()
    install_builtins(registry)
    permissions = PermissionEngine()
    scheduler = ToolScheduler()
    journal = MemoryJournal()
    events = InMemoryEventSink()
    dispatcher = ToolDispatcher(registry, permissions, scheduler, journal, events=events)
    grant = RunGrant(
        ctx, "actor-fixture", "tenant-fixture", TOOLS, domains=frozenset({"synthetic-commerce"})
    )
    snapshot = permissions.discover(registry, grant)
    binding = RunBinding(
        grant,
        snapshot,
        ToolBudget(BudgetLimit(tool_calls=12, automatic_seconds=60)),
        cancellation_ref="p13-cancel",
    )
    calls: list[dict[str, JsonValue]] = []
    trace: list[dict[str, object]] = []
    final = ""
    status = "turn_limit"
    for turn in range(max_turns):
        request_id = f"request-p13-{turn}"
        model_request = ModelRequest(
            request_id=request_id,
            model_id=model,
            context=ctx,
            messages=tuple(messages),
            tools=snapshot.tools,
            tool_choice=ToolChoice.REQUIRED if not turn else ToolChoice.AUTO,
            max_output_tokens=192,
            timeout_seconds=12,
        )
        try:
            response = await collect_stream(gateway, model_request)
        except GatewayError as error:
            status = error.info.code
            break
        assert response.message.finish_reason is not None
        trace.append(
            {
                "request_id": request_id,
                "finish": response.finish_reason.value,
                "usage": response.usage.model_dump(mode="json"),
                "tools": [item.name for item in response.message.tool_calls],
            }
        )
        messages.append(response.message)
        if response.finish_reason is not FinishReason.TOOL_CALLS:
            final = "".join(
                block.text for block in response.message.blocks if isinstance(block, TextBlock)
            )
            status = response.finish_reason.value
            break
        dispatcher.bind(replace(binding, model_request_id=request_id))
        batch = await dispatch_batch(
            dispatcher,
            tuple(
                (
                    call,
                    ToolExecutionContext(
                        actor_ref=grant.actor,
                        tenant_ref=grant.tenant,
                        run=ctx,
                        call_id=call.call_id,
                        cancellation=CancellationContext(token_ref=binding.cancellation_ref),
                    ),
                )
                for call in response.message.tool_calls
            ),
        )
        for result in batch.results:
            calls.append(
                {
                    "tool": result.tool_name,
                    "status": result.status.value,
                    "call_id": result.call_id,
                    "execution_id": result.execution_id,
                    "content": result.model_dump(mode="json")["content"],
                }
            )
        messages.append(
            Message(
                role=Role.TOOL,
                message_id=f"message-p13-tools-{turn}",
                sequence=messages[-1].sequence + 1,
                session_id=ctx.session_id,
                run_id=ctx.run_id,
                source="fixture-dispatcher",
                created_at=datetime.now(UTC),
                blocks=tuple(ToolResultBlock(result=r) for r in batch.results),
            )
        )
    await scheduler.drain()
    output.mkdir(parents=True, exist_ok=True)
    journal.export(output / "journal.jsonl")
    (output / "events.jsonl").write_text(
        "".join(event.model_dump_json() + "\n" for event in events.for_run(ctx.run_id)),
        encoding="utf-8",
        newline="\n",
    )
    report: dict[str, object] = {
        "status": status,
        "model_alias": model,
        "tool_calls": calls,
        "model_turns": trace,
        "final_text": final[:500],
        "statistics": metrics(journal.records()),
    }
    (output / "integration.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return report


async def main_async(output: Path, live: bool, provider: Dialect) -> None:
    observer = InMemoryTelemetry()
    if live:
        try:
            settings = load_provider(provider)
            async with HttpTransport(
                Limits(connect=5, first_content=10, response_bytes=200_000)
            ) as transport:
                gateway = compose_gateway(
                    settings, transport, observer=observer, retry=RetryPolicy(attempts=1)
                )
                report = await run(gateway, settings.alias, output)
                native = settings.options.models[settings.alias]
                report["configured_native_model"] = native
                report["bounds"] = {
                    "requests": 4,
                    "output_tokens_per_request": 192,
                    "pricing": "unknown",
                }
                (output / "integration.json").write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                    newline="\n",
                )
        except GatewayError as error:
            output.mkdir(parents=True, exist_ok=True)
            report = {"status": "blocked", "code": error.info.code}
            (output / "integration.json").write_text(json.dumps(report) + "\n", encoding="utf-8")
    else:
        report = await run(scripted_gateway(observer), "fixture", output)
    (output / "model-trace.jsonl").write_text(
        "".join(json.dumps(row.as_dict()) + "\n" for row in observer.records),
        encoding="utf-8",
        newline="\n",
    )
    print(f"Integration: {report['status']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--provider", choices=("anthropic", "chat"), default="anthropic")
    args = parser.parse_args()
    asyncio.run(main_async(args.output, args.live, args.provider))


if __name__ == "__main__":
    main()
