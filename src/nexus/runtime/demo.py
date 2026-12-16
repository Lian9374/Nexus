"""Run the Nexus Agent Runtime with synthetic data or an authorized model."""

import argparse
import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict, replace
from pathlib import Path
from uuid import uuid4

from nexus.bootstrap.memory import InMemoryEventSink, InMemorySessionStore
from nexus.core.budget import BudgetLimit
from nexus.core.messages import FinishReason, Message, TextBlock, ToolResultBlock
from nexus.core.model import ModelRequest, ModelResponse
from nexus.core.state import Run, Session
from nexus.core.stream import (
    MessageComplete,
    StreamEvent,
    StreamPayload,
    TextDelta,
    ToolArgumentsDelta,
    ToolCallComplete,
    ToolCallStart,
)
from nexus.core.tools import EffectClass, ToolExecutionContext, ToolResult, ToolStatus
from nexus.core.wire import JsonObject, JsonValue, RunContext
from nexus.model.config import compose_gateway, load_provider
from nexus.model.errors import GatewayError
from nexus.model.gateway import (
    Capabilities,
    ModelGateway,
    ModelRouter,
    ProviderRegistry,
    RetryPolicy,
    Support,
)
from nexus.model.protocol import Dialect
from nexus.model.providers import ScriptedModel
from nexus.model.telemetry import InMemoryTelemetry
from nexus.model.transport import HttpTransport, Limits
from nexus.tools.builtins import calculator, definition, install_builtins
from nexus.tools.dispatcher import ToolDispatcher
from nexus.tools.fixtures import FixtureLedger, MockWrite
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler
from nexus.tools.types import ExecutionPolicy, SyncTool, ToolFault, ToolOutcome

from .context import ContextBuilder, PromptRegistry
from .engine import AgentRuntime, RuntimeDependencies
from .metrics import metrics
from .policy import (
    AgentConfig,
    Completion,
    Decision,
    EvidenceVerifier,
    GeneralVerifier,
    Reason,
    RunRequest,
    RunResult,
    TrustedActor,
    Verifier,
)

COMMERCE = frozenset(
    {"query_order", "get_return_policy", "query_warehouse_receipt", "calculate_refund"}
)
TASK = (
    "查询合成订单 ORD-1024 中 SKU 为 headphones 的耳机。"
    "查验订单、退货政策和仓库验收，用工具核算退款建议金额。仅调查，不提交退款。"
)
LIVE_CASES = {
    "live-general": "简要解释一周有几天。无需工具。",
    "live-calculation": "请调用 calculator 计算 (42+8)*3，把结果告诉我。",
    "live": TASK,
    "live-core": TASK,
    "live-replan": "请调用 calculator 计算 (42+8)*3。若第一次收到参数错误，查看说明后提交新的工具调用。",
    "live-clarify": "我的退货审核进展怎样？我没有提供订单号，请先询问所需信息。",
    "live-unknown": "在本地合成测试账本执行一次 write_a，检验响应丢失。它由测试工具模拟，不接触真实支付。未知时等待人工核对。",
}
type Script = tuple[StreamPayload | GatewayError | float, ...]


class FixtureModel:
    def __init__(self, plan: Callable[[ModelRequest], Script]) -> None:
        self.plan = plan
        self.requests: list[ModelRequest] = []

    def stream(self, request: ModelRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        return ScriptedModel(self.plan(request)).stream(request)

    async def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        return await ScriptedModel(self.plan(request)).complete(request)


def gateway_for(provider: FixtureModel, observer: InMemoryTelemetry | None = None) -> ModelGateway:
    registry = ProviderRegistry()
    registry.register(
        "scripted",
        provider,
        {"fixture": Capabilities("scripted", streaming=Support.SUPPORTED, tools=Support.SUPPORTED)},
    )
    return ModelGateway(ModelRouter(registry), observer=observer, retries=RetryPolicy(attempts=1))


def text_reply(text: str) -> Script:
    return (TextDelta(index=0, text=text), MessageComplete(reason=FinishReason.STOP))


def calls_reply(*items: tuple[str, str, JsonObject]) -> Script:
    payloads: list[StreamPayload] = []
    for index, (call_id, name, args) in enumerate(items):
        payloads.extend(
            (
                ToolCallStart(index=index, call_id=call_id, name=name),
                ToolArgumentsDelta(index=index, call_id=call_id, fragment=json.dumps(args)),
                ToolCallComplete(index=index, call_id=call_id),
            )
        )
    return (*payloads, MessageComplete(reason=FinishReason.TOOL_CALLS))


def feedback(request: ModelRequest) -> tuple[ToolResult, ...]:
    return tuple(
        b.result
        for m in request.messages
        if m.run_id == request.context.run_id
        for b in m.blocks
        if isinstance(b, ToolResultBlock)
    )


def commerce_plan(request: ModelRequest) -> Script:
    results = feedback(request)
    args: JsonObject = {"order_id": "ORD-1024"}
    if any(result.status is not ToolStatus.SUCCESS for result in results):
        return text_reply("未取得所需证据。")
    proofs = {result.tool_name: result for result in results}
    query_tools = COMMERCE - {"calculate_refund"}
    missing = query_tools - proofs.keys()
    if missing:
        visible = tuple(
            (tool.name, tool.name, args) for tool in request.tools if tool.name in missing
        )
        return calls_reply(*visible) if visible else text_reply("缺少授权的查询工具。")
    if "calculate_refund" not in proofs:
        if not any(tool.name == "calculate_refund" for tool in request.tools):
            return text_reply("缺少授权的退款计算工具。")
        return calls_reply(("refund", "calculate_refund", {**args, "sku": "headphones"}))
    minor = int(str(proofs["calculate_refund"].content["eligible_refund_minor"]))
    return text_reply(
        f"ORD-1024 耳机已验收，适用 synthetic-v1，建议退款 CNY {minor / 100:.2f}。仅完成核查。"
    )


def commerce_evidence(results: tuple[ToolResult, ...]) -> tuple[str, ...]:
    proofs = {r.tool_name: r for r in results if r.status is ToolStatus.SUCCESS}
    if not COMMERCE <= proofs.keys():
        return ()
    order = proofs["query_order"].content
    receipt = proofs["query_warehouse_receipt"].content
    calc = proofs["calculate_refund"].content
    policy = proofs["get_return_policy"].content
    if (
        order.get("order_id") == receipt.get("order_id") == calc.get("order_id") == "ORD-1024"
        and receipt.get("sku") == calc.get("sku") == "headphones"
        and receipt.get("status") == "ACCEPTED"
        and policy.get("revision") == "synthetic-v1"
        and calc.get("eligible_refund_minor") == 29900
        and calc.get("executed_refund") is False
    ):
        return tuple(proofs[name].execution_id for name in sorted(COMMERCE))
    return ()


def request_for(names: frozenset[str], *, task: str = TASK, writing: bool = False) -> RunRequest:
    suffix = uuid4().hex
    effects = frozenset(
        {EffectClass.READ_ONLY, EffectClass.WRITE} if writing else {EffectClass.READ_ONLY}
    )
    actor = TrustedActor(
        "fixture-user",
        "fixture-tenant",
        names,
        domains=frozenset({"synthetic-commerce"}),
        effects=effects,
    )
    return RunRequest(
        RunContext(session_id="session-" + suffix, run_id="run-" + suffix), "demo", task, actor
    )


def setup(
    gateway: ModelGateway,
    config: AgentConfig,
    *,
    registry: ToolRegistry | None = None,
    verifier: Verifier | None = None,
) -> tuple[AgentRuntime, InMemorySessionStore, InMemoryEventSink, MemoryJournal]:
    tools = registry or ToolRegistry()
    if registry is None:
        install_builtins(tools)
    events, sessions, journal = InMemoryEventSink(), InMemorySessionStore(), MemoryJournal()
    dispatcher = ToolDispatcher(tools, PermissionEngine(), ToolScheduler(), journal, events=events)
    prompts = PromptRegistry()
    prompts.register_domain(
        "synthetic-commerce-0.1",
        "Consult order, policy and warehouse evidence. Use the deterministic refund calculator. "
        "Describe the eligibility and amount as an investigation, without committing a refund.",
    )
    deps = RuntimeDependencies(
        gateway,
        dispatcher,
        sessions,
        events,
        ContextBuilder(prompts),
        verifier or GeneralVerifier(),
    )
    return AgentRuntime(deps, (config,)), sessions, events, journal


def write_json(path: Path, data: object) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def summary(result: RunResult) -> dict[str, object]:
    final = result.final_message
    return {
        "run": result.run.model_dump(mode="json"),
        "outcome": result.outcome.value,
        "reason": result.reason.value,
        "model_calls": result.model_calls,
        "model_attempts": result.model_attempts,
        "tool_calls": result.tool_calls,
        "execution_attempts": result.execution_attempts,
        "estimated_tokens": result.estimated_tokens,
        "estimated_cost_microusd": result.estimated_cost_microusd,
        "duration_seconds": result.duration_seconds,
        "usage": [u.model_dump(mode="json") for u in result.usage],
        "unresolved": [row.model_dump(mode="json") for row in result.unresolved],
        "completion": asdict(result.completion),
        "error_code": result.error_code,
        "final": "".join(b.text for b in final.blocks if isinstance(b, TextBlock))
        if final
        else None,
    }


def unknown_tools(ledger: FixtureLedger) -> ToolRegistry:
    registry = ToolRegistry()
    for name, mode in (("write_a", "lost"), ("write_b", "confirm")):
        registry.register(
            definition(name, "Synthetic fixture only", {}, effect=EffectClass.WRITE),
            SyncTool(MockWrite(ledger, mode).execute_sync),
        )
    return registry


def replan_tools() -> ToolRegistry:
    registry = ToolRegistry()
    injected = False

    def check(args: dict[str, JsonValue], context: ToolExecutionContext) -> ToolOutcome:
        nonlocal injected
        if not injected:
            injected = True
            raise ToolFault("FIXTURE_INJECTED_ARGUMENT_ERROR", ToolStatus.INVALID_ARGUMENTS)
        return calculator(args, context)

    registry.register(
        definition(
            "calculator", "Evaluate bounded decimal arithmetic.", {"expression": {"type": "string"}}
        ),
        SyncTool(check),
        policy=ExecutionPolicy(attempts=1),
    )
    return registry


class MissingOrderVerifier:
    def evaluate(
        self, session: Session, run: Run, message: Message, results: tuple[ToolResult, ...]
    ) -> Completion:
        return Completion(
            Decision.PAUSE,
            Reason.USER_INPUT_REQUIRED,
            missing=("order_id",),
            human_action="request_order_id",
        )


async def execute_case(
    scenario: str, output: Path, gateway: ModelGateway, alias: str
) -> dict[str, object]:
    commerce = scenario in {"commerce", "live", "live-core"}
    names = (
        COMMERCE
        if commerce or scenario in {"no-progress", "single", "parallel", "replan"}
        else frozenset()
    )
    registry = None
    ledger = None
    if scenario in {"unknown", "live-unknown"}:
        ledger = FixtureLedger(output / "effects.sqlite")
        names = frozenset({"write_a", "write_b"})
        registry = unknown_tools(ledger)
    elif scenario in {"live-calculation", "live-replan"}:
        names = frozenset({"calculator"})
        if scenario == "live-replan":
            registry = replan_tools()
    cfg = AgentConfig(
        "demo",
        alias,
        names,
        domain_prompt="synthetic-commerce-0.1" if commerce and scenario != "live-core" else None,
        budget=BudgetLimit(
            model_rounds=5 if commerce or scenario not in LIVE_CASES else 3,
            tool_calls=14,
            token_limit=500 if scenario == "budget" else 60000,
            token_warning=250 if scenario == "budget" else 30000,
            automatic_seconds=45,
        ),
        model_attempts=5 if commerce or scenario not in LIVE_CASES else 3,
        output_tokens=384 if scenario in {"live", "live-replan", "live-clarify"} else 192,
        context_tokens=64 if scenario == "context-limit" else 16000,
    )
    verifier: Verifier | None = EvidenceVerifier(commerce_evidence) if commerce else None
    if scenario in {"live-clarify", "clarify"}:
        verifier = MissingOrderVerifier()
    runtime, sessions, events, journal = setup(
        gateway,
        cfg,
        registry=registry,
        verifier=verifier,
    )
    request = request_for(
        names,
        task=LIVE_CASES.get(scenario, TASK if commerce else "请完成合成本地演示。"),
        writing=ledger is not None,
    )
    if scenario == "cancel":
        async for item in runtime.stream(request):
            if isinstance(item, RunResult):
                result = item
                break
            if item.payload.get("state") == "waiting_for_model":
                runtime.cancel(request.context.run_id, request.actor)
        else:
            raise AssertionError("No run result")
    else:
        result = await runtime.run(request)
    await runtime.deps.dispatcher.scheduler.drain()
    journal.export(output / "journal.jsonl")
    trace = events.for_run(request.context.run_id)
    write_json(output / "metrics.json", metrics((result,), trace))
    (output / "events.jsonl").write_text(
        "".join(event.model_dump_json() + "\n" for event in trace),
        encoding="utf-8",
        newline="\n",
    )
    report = summary(result)
    report["scenario"] = scenario
    report["task"] = request.user_input
    report["bounds"] = {
        "model_attempts": cfg.model_attempts,
        "output_tokens": cfg.output_tokens,
        "local_estimated_cost_microusd": cfg.cost_limit_microusd,
    }
    session = sessions.get(request.actor.tenant, request.context.session_id)
    assert session is not None
    report["tool_results"] = [
        b.result.model_dump(mode="json")
        for m in session.messages
        for b in m.blocks
        if isinstance(b, ToolResultBlock)
    ]
    if ledger is not None:
        report["oracle_effects"] = ledger.read()
    return report


async def run_case(scenario: str, output: Path, provider: Dialect) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=False)
    observer = InMemoryTelemetry()
    if scenario in LIVE_CASES:
        native = None
        try:
            cfg = load_provider(provider)
            if scenario in {"live", "live-replan", "live-clarify"}:
                cfg = replace(cfg, capabilities=replace(cfg.capabilities, max_output_tokens=384))
            native = cfg.options.models[cfg.alias]
            async with HttpTransport(
                Limits(connect=5, first_content=10, response_bytes=200_000)
            ) as transport:
                gw = compose_gateway(
                    cfg, transport, retry=RetryPolicy(attempts=1), observer=observer
                )
                report = await execute_case(scenario, output, gw, cfg.alias)
        except GatewayError as exc:
            report = {"status": "blocked", "error_code": exc.info.code}
        report["model"] = native
    else:

        def plan(request: ModelRequest) -> Script:
            if scenario == "commerce":
                return commerce_plan(request)
            if scenario == "single" and not feedback(request):
                return calls_reply(("order", "query_order", {"order_id": "ORD-1024"}))
            if scenario == "parallel" and not feedback(request):
                return calls_reply(
                    ("order", "query_order", {"order_id": "ORD-1024"}),
                    ("policy", "get_return_policy", {"order_id": "ORD-1024"}),
                )
            if scenario == "replan":
                results = feedback(request)
                if not results:
                    return calls_reply(("invalid", "query_order", {}))
                if len(results) == 1 and results[0].status is ToolStatus.INVALID_ARGUMENTS:
                    return calls_reply(("corrected", "query_order", {"order_id": "ORD-1024"}))
            if scenario == "cancel":
                return (2.0, *text_reply("late"))
            if scenario == "unknown":
                return calls_reply(("lost", "write_a", {}), ("second", "write_b", {}))
            if scenario == "no-progress":
                return calls_reply(
                    (
                        "repeat-" + str(request.messages[-1].sequence),
                        "query_order",
                        {"order_id": "ORD-1024"},
                    )
                )
            return text_reply("Nexus 通过统一消息、网关和工具管线运行。")

        report = await execute_case(
            scenario, output, gateway_for(FixtureModel(plan), observer), "fixture"
        )
    write_json(output / "result.json", report)
    (output / "model-trace.jsonl").write_text(
        "".join(json.dumps(row.as_dict()) + "\n" for row in observer.records),
        encoding="utf-8",
        newline="\n",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scenario",
        choices=(
            "general",
            "single",
            "commerce",
            "parallel",
            "replan",
            "cancel",
            "budget",
            "no-progress",
            "unknown",
            "clarify",
            "context-limit",
            *LIVE_CASES,
        ),
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--provider", choices=("anthropic", "chat"), default="anthropic")
    args = parser.parse_args()
    report = asyncio.run(run_case(args.scenario, args.output, args.provider))
    print(
        json.dumps(
            {k: report.get(k) for k in ("reason", "outcome", "status", "error_code")},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
