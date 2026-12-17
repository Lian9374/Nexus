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

from nexus.bootstrap.local import (
    AGENT,
    TOOLS,
    Launch,
    compose,
    configured_gateway,
    load_launch,
    provider_config,
)
from nexus.core.events import Event
from nexus.core.tools import EffectClass
from nexus.core.wire import RunContext
from nexus.integrations.transactions import PLAN_WRITES, READ_FIELDS, TOOL_NAMES, transaction_tools
from nexus.model.errors import GatewayError
from nexus.persistence.sqlite import SQLiteStore
from nexus.runtime.demo import summary
from nexus.runtime.engine import AgentRuntime
from nexus.runtime.metrics import metrics
from nexus.runtime.policy import Outcome, RunRequest, RunResult, TrustedActor
from nexus.tools.commerce import commerce_registry

from .render import Renderer, encode, safe

HELP = (
    "/new · /sessions · /resume ID · /runs · /rename TITLE · /archive · /status RUN · /help · /exit"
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
) -> RunResult:
    if not text.strip():
        raise ValueError("Input cannot be empty")
    if len(text.encode("utf8")) > 16_000:
        raise ValueError("Input exceeds the local input limit")
    run_id = "run-" + uuid4().hex
    permitted = TOOLS - TOOL_NAMES
    if transactions:
        permitted |= READ_FIELDS.keys() | ({"execute_refund"} if intent_ref else PLAN_WRITES)
    request = RunRequest(
        RunContext(session_id=session_id, run_id=run_id),
        AGENT,
        text,
        TrustedActor(
            store.actor,
            store.tenant,
            frozenset(permitted),
            domains=frozenset({"synthetic-commerce", "commerce", "transaction"}),
            effects=frozenset(
                {EffectClass.READ_ONLY, EffectClass.WRITE}
                if transactions
                else {EffectClass.READ_ONLY}
            ),
        ),
        trusted_intent_ref=intent_ref,
    )
    store.reserve(run_id, session_id, AGENT)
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


def create(store: SQLiteStore, title: str = "Nexus session") -> str:
    session_id = "session-" + uuid4().hex
    store.create(session_id, title=title, agent=AGENT)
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
            elif line.startswith("/") and command != "/calc":
                print(HELP)
            else:
                current = current or create(store)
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
        except (KeyError, ValueError, RuntimeError) as error:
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
