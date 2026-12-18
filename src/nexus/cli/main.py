"""Compose the existing runtime with SQLite and a bounded local CLI."""

import argparse
import asyncio
import getpass
import re
import signal
import sqlite3
import sys
from contextlib import AsyncExitStack, contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from nexus.automation import AutomationRegistry, AutomationScheduler, AutomationStore
from nexus.bootstrap.local import (
    AGENT,
    TOOLS,
    Launch,
    compose,
    configured_gateway,
    default_agent_registry,
    default_hook_dispatcher,
    default_skill_registry,
    load_launch,
    provider_config,
)
from nexus.context import (
    ContextBudgetConfig,
    ContextCompactor,
    CriticalStateProtector,
    SessionSummary,
    TokenBudgetManager,
)
from nexus.core.events import Event
from nexus.core.messages import ToolResultBlock
from nexus.core.tools import EffectClass
from nexus.core.wire import JsonObject, RunContext
from nexus.delegation import SQLiteTaskStore
from nexus.integrations.commerce_agent import (
    AGENT_ID,
    CommerceVerifier,
    configuration,
    context_facts,
)
from nexus.integrations.transactions import PLAN_WRITES, READ_FIELDS, TOOL_NAMES, transaction_tools
from nexus.mcp import MCPClientManager, MCPToolAdapter
from nexus.memory import MemoryExtractor, MemoryPolicyError, MemoryRetriever, SQLiteMemoryStore
from nexus.model.errors import GatewayError
from nexus.persistence.sqlite import SQLiteStore
from nexus.plugins import PluginRegistry
from nexus.runtime.demo import summary
from nexus.runtime.engine import AgentRuntime
from nexus.runtime.metrics import metrics
from nexus.runtime.policy import AgentConfig, Outcome, RunRequest, RunResult, TrustedActor
from nexus.skills import SkillActivationManager
from nexus.tools.commerce import commerce_registry

from .commerce import INTENT_ID, Cases, show_case
from .commerce import repl as commerce_repl
from .render import Renderer, encode, safe

HELP = (
    "/new · /sessions · /resume ID · /runs · /rename TITLE · /archive · /status RUN "
    "· /context [stats|inspect] · /compact · /memory [search|add|forget|clear] · /budget "
    "· /skills · /skill [inspect|use|disable|reload] · /hooks · /hook [inspect|enable|disable] "
    "· /mcp [servers|inspect|connect|disconnect|tools|resources|prompts] "
    "· /plugins · /plugin [inspect|install|enable|disable|uninstall] "
    "· /agents · /agent inspect ID · /tasks · /task [inspect|tree] "
    "· /automations · /automation [inspect|enable|pause|resume|run] · /jobs · /job [inspect|cancel|report] "
    "· /notifications · /extensions · /help · /exit"
)


@contextmanager
def interrupt(runtime: AgentRuntime, request: RunRequest) -> Iterator[None]:
    loop = asyncio.get_running_loop()

    def cancel() -> None:
        try:
            runtime.cancel(request.context.run_id, request.actor)
        except KeyError:
            pass

    def handler(signum: int, frame: object) -> None:
        loop.call_soon_threadsafe(cancel)

    previous = signal.signal(signal.SIGINT, handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


async def turn(
    store: SQLiteStore,
    runtime: AgentRuntime,
    session_id: str,
    text: str,
    *,
    as_json: bool,
    provider: str = "scripted",
    model: str = "fixture",
    log_level: str = "INFO",
    transactions: bool = False,
    intent_ref: str | None = None,
    agent: str = AGENT,
    allowed_tools: frozenset[str] | None = None,
    run_id: str | None = None,
) -> RunResult:
    if not text.strip():
        raise ValueError("Input cannot be empty")
    if len(text.encode("utf8")) > 16_000:
        raise ValueError("Input exceeds the local input limit")
    run_id = run_id or "run-" + uuid4().hex
    permitted = TOOLS - TOOL_NAMES
    if transactions:
        permitted |= READ_FIELDS.keys() | ({"execute_refund"} if intent_ref else PLAN_WRITES)
    request = RunRequest(
        RunContext(session_id=session_id, run_id=run_id),
        agent,
        text,
        TrustedActor(
            store.actor,
            store.tenant,
            frozenset(permitted) if allowed_tools is None else allowed_tools,
            domains=frozenset({"synthetic-commerce", "commerce", "transaction"}),
            effects=frozenset(
                {EffectClass.READ_ONLY, EffectClass.WRITE}
                if transactions
                else {EffectClass.READ_ONLY}
            ),
        ),
        trusted_intent_ref=intent_ref,
    )
    store.reserve(run_id, session_id, agent)
    renderer = Renderer(as_json, provider=provider, model=model, log_level=log_level)
    result = None
    with interrupt(runtime, request):
        async for item in runtime.stream(request):
            if isinstance(item, RunResult):
                result = item
            else:
                renderer.event(item)
    if result is None:
        raise RuntimeError("Runtime did not return a result")
    report = summary(result)
    report.pop("final", None)
    report.pop("unresolved", None)
    observations = metrics((result,), store.for_run(run_id))
    store.save_result(
        run_id, {**report, "metrics": observations, "provider": provider, "model": model}
    )
    renderer.result(result, observations)
    return result


def create(store: SQLiteStore, title: str = "Nexus session", *, agent: str = AGENT) -> str:
    session_id = "session-" + uuid4().hex
    store.create(session_id, title=title, agent=agent)
    return session_id


def list_sessions(store: SQLiteStore, *, as_json: bool) -> None:
    rows = store.sessions()
    if as_json:
        print(encode([asdict(row) for row in rows]))
    else:
        for row in rows:
            print(
                safe(f"{row.session_id}\t{'archived' if row.archived else 'active'}\t{row.title}")
            )


async def repl(
    store: SQLiteStore,
    runtime: AgentRuntime,
    session_id: str | None,
    *,
    provider: str,
    model: str,
    log_level: str,
) -> int:
    current = session_id
    if current and store.get(store.tenant, current) is None:
        raise KeyError("Session unavailable")
    agent_registry = default_agent_registry()
    task_store = SQLiteTaskStore(store.db)
    auto_db = Path(store.db.execute("PRAGMA database_list").fetchone()[2]).with_name("automation.sqlite3")
    auto_store = AutomationStore(auto_db if str(auto_db) != "automation.sqlite3" else ":memory:")
    auto_registry = AutomationRegistry(auto_store)
    auto_registry.load_directory(Path(__file__).resolve().parents[3] / "automations", owner=store.actor, tenant_id=store.tenant)
    auto_scheduler = AutomationScheduler(auto_store, auto_registry)
    skill_manager = SkillActivationManager(default_skill_registry())
    hook_dispatcher = runtime.deps.hooks or default_hook_dispatcher()
    mcp_manager = MCPClientManager(hooks=hook_dispatcher)
    mcp_adapter = MCPToolAdapter(mcp_manager, runtime.deps.dispatcher.registry)
    plugin_registry = PluginRegistry(
        skill_registry=skill_manager.registry,
        hook_registry=hook_dispatcher.registry,
        mcp_manager=mcp_manager,
        mcp_adapter=mcp_adapter,
        hook_dispatcher=hook_dispatcher,
    )
    print(HELP)
    while True:
        try:
            line = input(f"nexus[{current or 'new'}]> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        command, _, argument = line.partition(" ")
        try:
            if command == "/exit":
                return 0
            if command == "/help":
                print(HELP)
            elif command == "/new":
                current = create(store, argument or "Nexus session")
                print(current)
            elif command == "/sessions":
                list_sessions(store, as_json=False)
            elif command == "/resume":
                if store.get(store.tenant, argument) is None:
                    raise KeyError("Session unavailable")
                current = argument
            elif command == "/status":
                print(encode(store.inspect(argument)))
            elif command == "/runs" and current:
                print(encode(store.runs(current)))
            elif command == "/rename" and current and argument:
                store.update_session(current, title=argument)
            elif command == "/archive" and current:
                store.update_session(current, archive=True)
                current = None
            elif command in {"/context", "/budget"}:
                session_obj = store.get(store.tenant, current) if current else None
                msgs = session_obj.messages if session_obj else ()
                mgr = TokenBudgetManager(ContextBudgetConfig())
                snap = mgr.assess(msgs, (), context_window_limit=32_000, output_reserve=4096)
                latest_sum = store.latest_summary(current) if current else None
                mem_store = SQLiteMemoryStore(store.db)
                active_mems = mem_store.list(tenant_id=store.tenant, owner_id=store.actor)
                protected = CriticalStateProtector().extract(
                    msgs, tenant=store.tenant, actor=store.actor
                )
                print(
                    encode(
                        {
                            "model": model,
                            "session_id": current,
                            "context_window": snap.context_window_limit,
                            "output_reserve": snap.output_reserve,
                            "input_budget": snap.context_input_budget,
                            "estimated_input": snap.estimated_input,
                            "trigger": snap.trigger.value,
                            "messages": len(msgs),
                            "summary_version": latest_sum["summary_version"] if latest_sum else 0,
                            "active_memories": len(active_mems),
                            "protected_states": protected.count,
                        }
                    )
                )
            elif command == "/compact":
                if not current:
                    raise ValueError("No active session to compact")
                session_obj = store.get(store.tenant, current)
                if session_obj is None:
                    raise KeyError("Session unavailable")
                raw_prev = store.latest_summary(current)
                prev_sum = SessionSummary.from_dict(raw_prev) if raw_prev else None
                compactor = ContextCompactor()
                res = compactor.compact(
                    current,
                    session_obj.messages,
                    (),
                    active_run_id="manual-" + uuid4().hex,
                    previous_summary=prev_sum,
                    tenant=store.tenant,
                    actor=store.actor,
                    trigger="MANUAL",
                )
                if res.summary is not None and res.compacted:
                    store.save_summary(
                        current,
                        res.summary.to_dict(),
                        expected_version=prev_sum.summary_version if prev_sum else 0,
                    )
                print(
                    encode(
                        {
                            "compacted": res.compacted,
                            "estimated_before": res.estimated_before,
                            "estimated_after": res.estimated_after,
                            "compaction_model_tokens": res.compaction_model_tokens,
                            "protected_state_count": res.protected_state_count,
                            "summary_version": res.summary.summary_version if res.summary else 0,
                        }
                    )
                )
            elif command == "/memory":
                mem_store = SQLiteMemoryStore(store.db)
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if not sub or sub == "list":
                    rows = mem_store.list(tenant_id=store.tenant, owner_id=store.actor)
                    print(encode([r.to_dict() for r in rows]))
                elif sub == "search" and rest:
                    hits = MemoryRetriever(mem_store).retrieve(
                        rest, tenant_id=store.tenant, owner_id=store.actor, agent_scope=AGENT
                    )
                    print(encode([{"score": round(h.score, 3), **h.record.to_dict()} for h in hits]))
                elif sub == "add" and rest:
                    rec = MemoryExtractor().create_explicit(
                        rest,
                        tenant_id=store.tenant,
                        owner_id=store.actor,
                        agent_scope=AGENT,
                        session_id=current,
                    )
                    saved = mem_store.create(rec)
                    print(encode(saved.to_dict()))
                elif sub == "forget" and rest:
                    deleted = mem_store.delete(rest, tenant_id=store.tenant, owner_id=store.actor)
                    print(encode({"memory_id": rest, "deleted": deleted}))
                elif sub == "clear":
                    if rest != "--confirm":
                        print("请使用 `/memory clear --confirm` 确认清除当前用户的全部长期记忆（原始会话历史与业务审计记录不受影响）。")
                    else:
                        count = mem_store.clear_owner(tenant_id=store.tenant, owner_id=store.actor)
                        print(encode({"cleared": count}))
                else:
                    print("用法: /memory [list|search QUERY|add CONTENT|forget ID|clear --confirm]")
            elif command == "/skills":
                print(encode([s.to_metadata_dict() for s in skill_manager.registry.list()]))
            elif command == "/skill":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    print(encode(skill_manager.registry.inspect(rest)))
                elif sub == "use" and rest:
                    current = current or create(store)
                    act = skill_manager.activate(
                        rest,
                        session_id=current,
                        activation_source="manual",
                        activation_reason="cli_user_command",
                    )
                    print(
                        encode(
                            {
                                "activation_id": act.activation_id,
                                "skill_id": act.skill_id,
                                "skill_version": act.skill_version,
                                "status": act.status.value,
                                "instructions_tokens": act.instructions_tokens,
                            }
                        )
                    )
                elif sub == "disable" and rest:
                    disabled = skill_manager.registry.disable(rest)
                    if current:
                        skill_manager.deactivate(rest, session_id=current)
                    print(encode({"skill_id": disabled.skill_id, "status": disabled.status.value}))
                elif sub == "reload":
                    reloaded = skill_manager.registry.reload()
                    print(encode({"reloaded": len(reloaded)}))
                else:
                    print("用法: /skill [inspect NAME|use NAME|disable NAME|reload]")
            elif command == "/hooks":
                print(encode([h.to_metadata_dict() for h in hook_dispatcher.registry.list()]))
            elif command == "/hook":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    print(encode(hook_dispatcher.registry.inspect(rest)))
                elif sub == "enable" and rest:
                    updated = hook_dispatcher.registry.enable(rest)
                    print(encode({"hook_id": updated.hook_id, "enabled": updated.enabled}))
                elif sub == "disable" and rest:
                    updated = hook_dispatcher.registry.disable(rest)
                    print(encode({"hook_id": updated.hook_id, "enabled": updated.enabled}))
                else:
                    print("用法: /hook [inspect ID|enable ID|disable ID]")
            elif command == "/mcp":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if not sub or sub == "servers":
                    print(encode(mcp_manager.list_servers()))
                elif sub == "inspect" and rest:
                    print(encode(mcp_manager.inspect_server(rest)))
                elif sub == "connect" and rest:
                    caps = await mcp_manager.connect(rest, tenant_id=store.tenant)
                    print(encode({"server_id": rest, "protocol_version": caps.protocol_version, "status": "READY"}))
                elif sub == "disconnect" and rest:
                    await mcp_manager.disconnect(rest)
                    print(encode({"server_id": rest, "status": "DISCONNECTED"}))
                elif sub == "tools" and rest:
                    tools = await mcp_manager.list_tools(rest)
                    print(encode([{"tool_id": t.internal_tool_id, "effect": t.effect_classification.value, "audited": t.audited} for t in tools]))
                elif sub == "resources" and rest:
                    resources = await mcp_manager.list_resources(rest)
                    print(encode([{"uri": r.uri, "name": r.name, "mime_type": r.mime_type} for r in resources]))
                elif sub == "prompts" and rest:
                    prompts = await mcp_manager.list_prompts(rest)
                    print(encode([{"name": p.name, "description": p.description} for p in prompts]))
                else:
                    print("用法: /mcp [servers|inspect ID|connect ID|disconnect ID|tools ID|resources ID|prompts ID]")
            elif command == "/plugins":
                print(encode([p.to_summary_dict() for p in plugin_registry.list()]))
            elif command == "/plugin":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    print(encode(plugin_registry.inspect(rest)))
                elif sub == "install" and rest:
                    installed_p = plugin_registry.install(Path(rest))
                    print(encode(installed_p.to_summary_dict()))
                elif sub == "enable" and rest:
                    rec_opt = plugin_registry.get(rest)
                    if rec_opt is None:
                        raise KeyError(f"Unknown plugin: {rest}")
                    enabled = await plugin_registry.enable(
                        rest, approved_permissions=frozenset(rec_opt.manifest.requested_permissions)
                    )
                    print(encode(enabled.to_summary_dict()))
                elif sub == "disable" and rest:
                    disabled_p = await plugin_registry.disable(rest)
                    print(encode(disabled_p.to_summary_dict()))
                elif sub == "uninstall" and rest:
                    removed = await plugin_registry.uninstall(rest)
                    print(encode({"plugin_id": rest, "uninstalled": removed}))
                else:
                    print("用法: /plugin [inspect ID|install PATH|enable ID|disable ID|uninstall ID]")
            elif command == "/agents":
                print(encode([a.to_summary_dict() for a in agent_registry.list()]))
            elif command == "/agent":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    print(encode(agent_registry.inspect(rest)))
                else:
                    print("用法: /agent inspect AGENT_ID")
            elif command == "/tasks":
                task_rows = task_store.list_for_actor(tenant_id=store.tenant, actor_id=store.actor)
                print(encode(task_rows))
            elif command == "/task":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    found = task_store.get(rest, tenant_id=store.tenant, actor_id=store.actor)
                    if found is None:
                        raise KeyError(f"Task unavailable: {rest}")
                    print(encode(found))
                elif sub == "tree":
                    tree_rows = task_store.list_for_actor(
                        tenant_id=store.tenant,
                        actor_id=store.actor,
                        root_run_id=rest or None,
                    )
                    if not tree_rows:
                        print("No delegated tasks persisted.")
                    else:
                        root_label = tree_rows[0]["root_run_id"]
                        print(f"Root Run ({root_label})")
                        for idx, r in enumerate(tree_rows):
                            branch = "└──" if idx == len(tree_rows) - 1 else "├──"
                            print(f"{branch} {r['target_agent']} ({r['task_id']}) — {r['state']}")
                else:
                    print("用法: /task [inspect TASK_ID|tree [ROOT_RUN_ID]]")
            elif command == "/automations":
                print(encode([a.to_summary_dict() for a in auto_registry.list(tenant_id=store.tenant)]))
            elif command == "/automation":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    found_a = auto_registry.get(rest)
                    if found_a is None or found_a.tenant_id != store.tenant:
                        raise KeyError(f"Automation unavailable: {rest}")
                    print(encode(found_a.to_summary_dict()))
                elif sub == "enable" and rest:
                    print(encode(auto_registry.enable(rest).to_summary_dict()))
                elif sub == "pause" and rest:
                    print(encode(auto_registry.pause(rest).to_summary_dict()))
                elif sub == "resume" and rest:
                    print(encode(auto_registry.enable(rest).to_summary_dict()))
                elif sub == "run" and rest:
                    enq = auto_scheduler.trigger_manual(rest, idempotency_key="cli-" + uuid4().hex[:10])
                    print(encode(enq.to_dict() if enq else {"deduplicated": True}))
                else:
                    print("用法: /automation [inspect ID|enable ID|pause ID|resume ID|run ID]")
            elif command == "/jobs":
                print(encode([j.to_dict() for j in auto_store.list_jobs(tenant_id=store.tenant)]))
            elif command == "/job":
                sub, _, rest = argument.strip().partition(" ")
                rest = rest.strip()
                if sub == "inspect" and rest:
                    j_obj = auto_store.get_job(rest)
                    if j_obj is None or j_obj.tenant_id != store.tenant:
                        raise KeyError(f"Job unavailable: {rest}")
                    print(encode(j_obj.to_dict()))
                elif sub == "cancel" and rest:
                    print(encode({"job_id": rest, "cancelled": auto_store.cancel_job(rest)}))
                elif sub == "report" and rest:
                    rep = auto_store.get_report(rest)
                    if rep is None:
                        raise KeyError(f"Report unavailable: {rest}")
                    print(encode(rep))
                else:
                    print("用法: /job [inspect JOB_ID|cancel JOB_ID|report JOB_ID]")
            elif command == "/notifications":
                print(encode(auto_store.list_notifications(tenant_id=store.tenant, actor_id=store.actor)))
            elif command == "/extensions":
                print(
                    encode(
                        {
                            "skills": [s.to_metadata_dict() for s in skill_manager.registry.list()],
                            "hooks": [h.to_metadata_dict() for h in hook_dispatcher.registry.list()],
                            "mcp_servers": mcp_manager.list_servers(),
                            "plugins": [p.to_summary_dict() for p in plugin_registry.list()],
                            "skill_metrics": skill_manager.metrics.to_dict(),
                            "hook_metrics": hook_dispatcher.metrics.to_dict(),
                            "mcp_metrics": mcp_manager.metrics.to_dict(),
                            "plugin_metrics": plugin_registry.metrics.to_dict(),
                        }
                    )
                )
            elif line.startswith("/") and command != "/calc":
                print(HELP)
            else:
                current = current or create(store)
                # Auto-extract explicit user preference memories (filtered by MemoryExtractor)
                try:
                    extracted = MemoryExtractor().extract_from_user_message(
                        line,
                        tenant_id=store.tenant,
                        owner_id=store.actor,
                        agent_scope=AGENT,
                        session_id=current,
                        source_reference=f"session:{current}",
                    )
                    if extracted is not None:
                        SQLiteMemoryStore(store.db).create(extracted)
                except MemoryPolicyError:
                    pass
                await turn(
                    store,
                    runtime,
                    current,
                    line,
                    as_json=False,
                    provider=provider,
                    model=model,
                    log_level=log_level,
                )
        except (KeyError, ValueError, RuntimeError, PermissionError) as error:
            print(safe(str(error)), file=sys.stderr)


def replay(path: Path) -> dict[str, object]:
    previous: Event | None = None
    count = 0
    with path.open(encoding="utf8") as stream:
        for line in stream:
            event = Event.model_validate_json(line)
            if event.sequence != count or (
                previous is not None
                and (
                    previous.run_id != event.run_id
                    or previous.session_id != event.session_id
                    or previous.timestamp > event.timestamp
                )
            ):
                raise ValueError("Invalid run trace sequence or scope")
            previous = event
            count += 1
    if previous is None:
        raise ValueError("Run trace is empty")
    return {"events": count, "run_id": previous.run_id, "last_event": previous.type.value}


async def commerce_chat(
    store: SQLiteStore, origin: str, session_id: str | None, launch: Launch
) -> int:
    provider = provider_config(launch)
    name = launch.settings.model_provider
    model = provider.options.models[provider.alias] if provider else "fixture"
    cases = Cases(origin)
    print(safe(f"Provider: {name}, model: {model}"), file=sys.stderr)
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(cases.client)
        registry = await stack.enter_async_context(
            commerce_registry(origin, store.actor, store.tenant)
        )
        await stack.enter_async_context(
            transaction_tools(registry, origin, store.actor, store.tenant, cases=True)
        )
        gateway = await stack.enter_async_context(
            configured_gateway(launch, provider, commerce_agent=True)
        )

        async def converse(session: str | None, text: str, case: JsonObject, resume: bool) -> str:
            current = session or create(store, "Commerce", agent=AGENT_ID)
            run_id = "run-" + uuid4().hex
            intent: str | None = None
            if case and resume:
                selected = str(case["id"])
                authorized = await cases.request(f"/cases/{selected}/intent", {})
                identifier = authorized.get("id")
                if not isinstance(identifier, str) or not INTENT_ID.fullmatch(identifier):
                    raise RuntimeError("INVALID_COMMERCE_INTENT")
                case = await cases.get(selected)
                if case.get("status") != "AUTHORIZED" or case.get("intent_id") != identifier:
                    raise RuntimeError("CASE_NOT_AUTHORIZED")
                intent = identifier
                text = "/execute " + intent
            if case:
                await cases.request(
                    f"/cases/{case['id']}/runs", {"session_ref": current, "run_ref": run_id}
                )
            limits = configuration(AgentConfig(AGENT_ID, model), intent=intent, case=case)
            verifier = CommerceVerifier(intent)
            runtime = compose(
                store,
                gateway,
                live=provider is not None,
                launch=launch,
                registry=registry,
                transactions=True,
                intent_ref=intent,
                commerce_verifier=verifier,
                case=case,
                facts=context_facts(store.actor, store.tenant, case, intent),
            )
            result = await turn(
                store,
                runtime,
                current,
                text,
                as_json=False,
                provider=name,
                model=model,
                log_level=launch.settings.log_level,
                transactions=True,
                intent_ref=intent,
                agent=AGENT_ID,
                allowed_tools=limits.allowed_tools,
                run_id=run_id,
            )
            if not case:
                persisted = store.get(store.tenant, current)
                if persisted:
                    for message in persisted.messages:
                        if message.run_id != run_id:
                            continue
                        for block in message.blocks:
                            if (
                                isinstance(block, ToolResultBlock)
                                and block.result.tool_name == "create_refund_proposal"
                            ):
                                value = block.result.content.get("id")
                                if isinstance(value, str) and value.startswith("case-"):
                                    verifier.case_ids.add(value)
            for identity in sorted(verifier.case_ids):
                show_case(await cases.get(identity))
            if verifier.quote is not None:
                fields = (
                    "order_id",
                    "order_item_id",
                    "refund_amount_minor",
                    "currency",
                    "policy_version",
                )
                print(
                    "QUOTE_VERIFIED", encode({field: verifier.quote.get(field) for field in fields})
                )
            print(
                "COMMERCE_RUN",
                encode(
                    {
                        "run_id": run_id,
                        "session_id": current,
                        "outcome": result.outcome.value,
                        "reason": result.reason.value,
                        "tool_calls": result.tool_calls,
                        "model_calls": result.model_calls,
                    }
                ),
            )
            return current

        return await commerce_repl(store, cases, session_id, converse)


async def execute(store: SQLiteStore, args: argparse.Namespace, launch: Launch) -> int:
    if args.command == "sessions":
        list_sessions(store, as_json=args.json)
        return 0
    if args.command == "new":
        print(create(store, args.title))
        return 0
    if args.command in {"rename", "archive"}:
        store.update_session(
            args.session, title=getattr(args, "title", None), archive=args.command == "archive"
        )
        return 0
    if args.command == "history":
        item = store.get(store.tenant, args.session)
        if item is None:
            raise KeyError("Session unavailable")
        print(encode(item.model_dump(mode="json")))
        return 0
    if args.command == "status":
        print(encode(store.inspect(args.run_id)))
        return 0
    if args.command == "runs":
        print(encode(store.runs(args.session)))
        return 0
    if args.command == "export":
        events = store.for_run(args.run_id)
        path = args.path or launch.settings.trace_export
        if path is None:
            raise ValueError("Provide an export destination or configure trace_export")
        with Path(path).open("x", encoding="utf8", newline="\n") as stream:
            for event in events:
                stream.write(event.model_dump_json() + "\n")
        return 0
    if args.command == "artifact":
        directory = launch.settings.artifact_directory
        if not directory or not re.fullmatch(r"artifact-[0-9a-f]{32}", args.ref):
            raise ValueError("Configure artifact_directory and supply a valid artifact reference")
        data = store.read(args.ref, tenant=store.tenant, session=args.session, actor=store.actor)
        if data is None:
            raise KeyError("Artifact unavailable")
        target = Path(directory) / (args.ref + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
        print(safe(str(target)))
        return 0
    if args.command == "commerce":
        if not args.commerce_url or args.transactions:
            raise ValueError("Use --commerce-url with the commerce command")
        return await commerce_chat(store, args.commerce_url, args.session, launch)
    provider = provider_config(launch)
    name = launch.settings.model_provider
    model = provider.options.models[provider.alias] if provider else "fixture"
    level = launch.settings.log_level
    intent = getattr(args, "execute_intent", None)
    if args.transactions and (not args.commerce_url or args.command != "run"):
        raise ValueError("Transaction tools require --commerce-url and a noninteractive run")
    if intent and (not args.transactions or not re.fullmatch(r"intent-[0-9a-f-]{36}", intent)):
        raise ValueError("Supply a valid trusted intent with --transactions")
    if args.command == "chat" or (args.command == "run" and not args.json):
        print(safe(f"Provider: {name}, model: {model}"), file=sys.stderr)
    async with AsyncExitStack() as stack:
        registry = (
            await stack.enter_async_context(
                commerce_registry(args.commerce_url, store.actor, store.tenant)
            )
            if args.commerce_url
            else None
        )
        if args.transactions and registry is not None:
            await stack.enter_async_context(
                transaction_tools(registry, args.commerce_url, store.actor, store.tenant)
            )
        gateway = await stack.enter_async_context(
            configured_gateway(
                launch, provider, commerce=registry is not None, transactions=args.transactions
            )
        )
        runtime = compose(
            store,
            gateway,
            live=provider is not None,
            launch=launch,
            registry=registry,
            transactions=args.transactions,
            intent_ref=intent,
        )
        if args.command == "chat":
            return await repl(
                store, runtime, args.session, provider=name, model=model, log_level=level
            )
        session = args.session or create(store)
        result = await turn(
            store,
            runtime,
            session,
            args.text,
            as_json=args.json,
            provider=name,
            model=model,
            log_level=level,
            transactions=args.transactions,
            intent_ref=intent,
        )
        if result.outcome is Outcome.CANCELLED:
            return 130
        return int(result.outcome in {Outcome.FAILED, Outcome.EXTERNAL_OUTCOME_UNKNOWN})


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="nexus", description=__doc__)
    cli.add_argument("--config", type=Path, help="validated TOML configuration")
    cli.add_argument("--db", type=Path)
    cli.add_argument("--commerce-url", help="opt in to Commerce HTTP read tools")
    cli.add_argument(
        "--transactions", action="store_true", help="enable isolated Commerce transaction tools"
    )
    cli.add_argument("--model")
    cli.add_argument("--provider", choices=("scripted", "anthropic", "chat"))
    commands = cli.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("text")
    run.add_argument("--session")
    run.add_argument("--execute-intent", help="bind one trusted approved intent to this run")
    run.add_argument("--json", action="store_true")
    commands.add_parser("commerce", help="Commerce Agent and human approvals").add_argument(
        "--session"
    )
    chat = commands.add_parser("chat")
    chat.add_argument("--session")
    commands.add_parser("sessions").add_argument("--json", action="store_true")
    commands.add_parser("new").add_argument("--title", default="Nexus session")
    rename = commands.add_parser("rename")
    rename.add_argument("session")
    rename.add_argument("title")
    commands.add_parser("archive").add_argument("session")
    commands.add_parser("history").add_argument("session")
    commands.add_parser("status").add_argument("run_id")
    commands.add_parser("runs").add_argument("session")
    export = commands.add_parser("export")
    export.add_argument("run_id")
    export.add_argument("path", type=Path, nargs="?")
    artifact = commands.add_parser("artifact")
    artifact.add_argument("session")
    artifact.add_argument("ref")
    commands.add_parser("replay").add_argument("path", type=Path)
    return cli


def main() -> None:
    args = parser().parse_args()
    try:
        if args.command == "replay":
            print(encode(replay(args.path)))
            code = 0
        else:
            explicit = {
                key: value
                for key, value in {
                    "session_database": str(args.db) if args.db else None,
                    "model_provider": args.provider,
                    "model_id": args.model,
                }.items()
                if value is not None
            }
            launch = load_launch(args.config, explicit=explicit)
            scope = ("demo", "alice") if args.commerce_url else ("local", getpass.getuser())
            with SQLiteStore(launch.database, *scope) as store:
                code = asyncio.run(execute(store, args, launch))
    except GatewayError as error:
        print(safe(error.info.code), file=sys.stderr)
        code = 2
    except (KeyError, ValueError, OSError, RuntimeError) as error:
        print(safe(str(error)), file=sys.stderr)
        code = 2
    except sqlite3.Error:
        print("Local database operation failed", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        code = 130
    raise SystemExit(code)
