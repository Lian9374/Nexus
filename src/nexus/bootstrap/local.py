"""Composition root for the installed Nexus CLI and local embedding."""

import os
import tomllib
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path

from nexus.agents import AgentRegistry
from nexus.config import Settings, load_settings
from nexus.core.budget import BudgetLimit
from nexus.core.messages import Role, TextBlock
from nexus.core.model import ModelRequest
from nexus.core.wire import JsonObject
from nexus.hooks import HookDispatcher, HookMiddleware, HookRegistry, install_builtin_hooks
from nexus.integrations.commerce_agent import (
    PROMPT,
    PROMPT_VERSION,
    CommerceVerifier,
    configuration,
)
from nexus.integrations.transactions import TOOL_NAMES, TransactionMiddleware, TransactionVerifier
from nexus.memory import MemoryRetriever, SQLiteMemoryStore
from nexus.model.config import ProviderSettings, compose_gateway, load_provider
from nexus.model.gateway import ModelGateway, RetryPolicy
from nexus.model.transport import HttpTransport
from nexus.model.usage import Rates
from nexus.persistence.sqlite import SQLiteStore
from nexus.runtime.commerce_agent_fixture import commerce_agent_plan
from nexus.runtime.commerce_fixture import commerce_http_plan
from nexus.runtime.context import ContextBuilder, PromptRegistry
from nexus.runtime.demo import (
    COMMERCE,
    FixtureModel,
    Script,
    calls_reply,
    commerce_plan,
    feedback,
    gateway_for,
    text_reply,
)
from nexus.runtime.engine import AgentRuntime, RuntimeDependencies
from nexus.runtime.policy import AgentConfig, GeneralVerifier
from nexus.runtime.transaction_fixture import transaction_plan
from nexus.skills import SkillActivationManager, SkillContextContributor, SkillRegistry
from nexus.tools.builtins import install_builtins
from nexus.tools.commerce import TOOL_FIELDS
from nexus.tools.dispatcher import ToolDispatcher
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.results import ResultNormalizer
from nexus.tools.scheduler import ToolScheduler

AGENT = "nexus-local"
TOOLS = COMMERCE | TOOL_FIELDS.keys() | TOOL_NAMES | {"calculator", "get_current_time"}
DEFAULTS = Settings(
    model_id="fixture",
    runtime_name=AGENT,
    max_output_tokens=192,
    budget=BudgetLimit(model_rounds=6, tool_calls=16, automatic_seconds=45),
)


@dataclass(frozen=True)
class Launch:
    settings: Settings = DEFAULTS
    rates: Rates | None = None

    @property
    def database(self) -> Path:
        return Path(self.settings.session_database or Path.home() / ".nexus" / "sessions.sqlite3")


def load_launch(
    path: Path | None = None,
    *,
    explicit: Mapping[str, object] | None = None,
    environ: Mapping[str, str] | None = None,
) -> Launch:
    env = os.environ if environ is None else environ
    configured = tomllib.loads(path.read_text(encoding="utf8")) if path else {}
    raw_prices = configured.pop("rates", None)
    if raw_prices is None:
        rates = None
    else:
        try:
            if set(raw_prices) != {"version", "input", "output", "cache_read", "cache_write"}:
                raise ValueError
            rates = Rates(
                str(raw_prices["version"]),
                Decimal(str(raw_prices["input"])),
                Decimal(str(raw_prices["output"])),
                Decimal(str(raw_prices["cache_read"])),
                Decimal(str(raw_prices["cache_write"])),
            )
        except (ValueError, TypeError, InvalidOperation):
            raise ValueError("Invalid versioned rates") from None
    values = dict(explicit or {})
    if (
        env.get("NEXUS_DB")
        and "session_database" not in values
        and not env.get("NEXUS_SESSION_DATABASE")
    ):
        values["session_database"] = env["NEXUS_DB"]
    settings = load_settings(configured=configured, explicit=values, environ=env, defaults=DEFAULTS)
    if settings.model_provider not in {"scripted", "anthropic", "chat"}:
        raise ValueError("Unsupported model provider")
    return Launch(settings, rates)


def provider_config(
    launch: Launch, environ: Mapping[str, str] | None = None
) -> ProviderSettings | None:
    baseline = os.environ if environ is None else environ
    env = dict(baseline)
    settings = launch.settings
    provider = settings.model_provider
    if provider == "scripted":
        return None
    if provider != "anthropic" and provider != "chat":
        raise ValueError("Unsupported model provider")
    if settings.model_id != "fixture":
        env["NEXUS_MODEL_NATIVE_ID"] = settings.model_id
    if settings.model_base_url:
        env["NEXUS_MODEL_BASE_URL"] = settings.model_base_url
    profile = load_provider("anthropic" if provider == "anthropic" else "chat", environ=env)
    return replace(
        profile,
        capabilities=replace(profile.capabilities, max_output_tokens=settings.max_output_tokens),
    )


def offline() -> ModelGateway:
    def plan(request: ModelRequest) -> Script:
        texts = [
            block.text
            for m in request.messages
            if m.run_id == request.context.run_id and m.role is Role.USER
            for block in m.blocks
            if isinstance(block, TextBlock)
        ]
        if any("ORD-1024" in text for text in texts):
            return commerce_plan(request)
        if texts and texts[-1].startswith("/calc "):
            prior = feedback(request)
            if prior:
                return text_reply(str(prior[-1].content.get("value", "无法计算")))
            args: JsonObject = {"expression": texts[-1][6:].strip()}
            return calls_reply(("calc", "calculator", args))
        return text_reply("Nexus 离线演示已接收输入。输入 ORD-1024 可运行合成订单调查。")

    return gateway_for(FixtureModel(plan))


@asynccontextmanager
async def configured_gateway(
    launch: Launch,
    provider: ProviderSettings | None,
    *,
    commerce: bool = False,
    transactions: bool = False,
    commerce_agent: bool = False,
) -> AsyncIterator[ModelGateway]:
    if provider is None:
        if commerce_agent:
            yield gateway_for(FixtureModel(commerce_agent_plan))
        elif commerce:
            yield gateway_for(
                FixtureModel(transaction_plan if transactions else commerce_http_plan)
            )
        else:
            yield offline()
        return
    prices = {provider.alias: launch.rates} if launch.rates else {}
    async with HttpTransport() as transport:
        yield compose_gateway(provider, transport, retry=RetryPolicy(attempts=1), rates=prices)


def default_agent_registry() -> AgentRegistry:
    repo_root = Path(__file__).resolve().parents[3]
    registry = AgentRegistry(
        builtin_dir=repo_root / "agents",
        project_dir=Path.cwd() / ".nexus" / "agents",
    )
    registry.discover()
    return registry


def default_skill_registry() -> SkillRegistry:
    repo_root = Path(__file__).resolve().parents[3]
    registry = SkillRegistry(
        builtin_dir=repo_root / "skills",
        project_dir=Path.cwd() / ".nexus" / "skills",
    )
    registry.discover()
    return registry


def default_hook_dispatcher() -> HookDispatcher:
    registry = HookRegistry()
    install_builtin_hooks(registry)
    return HookDispatcher(registry)


def compose(
    store: SQLiteStore,
    gateway: ModelGateway,
    *,
    live: bool,
    launch: Launch | None = None,
    registry: ToolRegistry | None = None,
    transactions: bool = False,
    intent_ref: str | None = None,
    commerce_verifier: CommerceVerifier | None = None,
    case: JsonObject | None = None,
    facts: JsonObject | None = None,
    skill_manager: SkillActivationManager | None = None,
    hook_dispatcher: HookDispatcher | None = None,
) -> AgentRuntime:
    launch = launch or Launch()
    settings = launch.settings
    model_id = "live-model" if live else "fixture"
    if registry is None:
        registry = ToolRegistry()
        install_builtins(registry)
    active_hooks = hook_dispatcher or default_hook_dispatcher()
    active_skills = skill_manager or SkillActivationManager(default_skill_registry())
    middlewares = (
        (HookMiddleware(active_hooks), TransactionMiddleware(registry))
        if transactions
        else (HookMiddleware(active_hooks),)
    )
    dispatcher = ToolDispatcher(
        registry,
        PermissionEngine(),
        ToolScheduler(settings.tool_concurrency),
        store,
        events=store,
        middleware=middlewares,
        normalizer=ResultNormalizer(artifacts=store),
    )
    prompts = PromptRegistry()
    if commerce_verifier:
        prompts.register_domain(PROMPT_VERSION, PROMPT)
    elif transactions:
        prompts.register_domain(
            "commerce-transaction-0.1",
            "Use the authoritative Commerce quote. Let the user approve through the independent UI or API. "
            "Only execute the supplied trusted intent. Never invent authorization, amount, or refund evidence. "
            "Report success only for COMMITTED with a refund ID. Do not retry an unknown effect.",
        )
    config = AgentConfig(
        AGENT,
        model_id,
        frozenset(TOOLS),
        domain_prompt="commerce-transaction-0.1" if transactions else None,
        budget=settings.budget,
        model_attempts=settings.budget.model_rounds,
        output_tokens=settings.max_output_tokens,
        parallel_tools=settings.tool_concurrency,
        request_timeout=settings.model_timeout_seconds,
        cost_limit_microusd=settings.cost_limit_microusd,
    )
    if commerce_verifier:
        config = configuration(config, intent=intent_ref, case=case or {})
    prices = {model_id: launch.rates} if launch.rates else {}
    return AgentRuntime(
        RuntimeDependencies(
            gateway,
            dispatcher,
            store,
            store,
            ContextBuilder(
                prompts,
                facts,
                memory_retriever=MemoryRetriever(SQLiteMemoryStore(store.db)),
                contributors=(SkillContextContributor(active_skills),),
                summary_loader=store.latest_summary,
                summary_saver=store.save_summary,
            ),
            verifier=commerce_verifier
            or (
                TransactionVerifier(intent_ref)
                if transactions and intent_ref
                else GeneralVerifier()
            ),
            rates=prices,
            after_tools=commerce_verifier.after_tools if commerce_verifier else None,
            hooks=active_hooks,
        ),
        (config,),
    )
