"""Compose the existing runtime with SQLite and a bounded local CLI."""

import argparse
import asyncio
import getpass
import os
import signal
import sqlite3
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from nexus.core.budget import BudgetLimit
from nexus.core.messages import TextBlock
from nexus.core.model import ModelRequest
from nexus.core.wire import RunContext
from nexus.model.config import compose_gateway, load_provider
from nexus.model.errors import GatewayError
from nexus.model.gateway import ModelGateway, RetryPolicy
from nexus.model.protocol import Dialect
from nexus.model.transport import HttpTransport
from nexus.persistence.sqlite import SQLiteStore
from nexus.runtime.context import ContextBuilder, PromptRegistry
from nexus.runtime.demo import (
    COMMERCE,
    FixtureModel,
    Script,
    commerce_plan,
    gateway_for,
    summary,
    text_reply,
)
from nexus.runtime.engine import AgentRuntime, RuntimeDependencies
from nexus.runtime.metrics import metrics
from nexus.runtime.policy import AgentConfig, Outcome, RunRequest, RunResult, TrustedActor
from nexus.tools.builtins import install_builtins
from nexus.tools.dispatcher import ToolDispatcher
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.results import ResultNormalizer
from nexus.tools.scheduler import ToolScheduler

from .render import Renderer, encode, safe

AGENT = "nexus-local"
TOOLS = COMMERCE | {"calculator", "get_current_time"}
HELP = (
    "/new · /sessions · /resume ID · /runs · /rename TITLE · /archive · /status RUN · /help · /exit"
)


def offline() -> ModelGateway:
    def plan(request: ModelRequest) -> Script:
        if any(
            "ORD-1024" in block.text
            for message in request.messages
            if message.run_id == request.context.run_id
            for block in message.blocks
            if isinstance(block, TextBlock)
        ):
            return commerce_plan(request)
        return text_reply("Nexus 离线演示已接收输入。输入 ORD-1024 可运行合成订单调查。")

    return gateway_for(FixtureModel(plan))


@asynccontextmanager
async def configured_gateway(provider: Dialect | None) -> AsyncIterator[ModelGateway]:
    if provider is None:
        yield offline()
        return
    async with HttpTransport() as transport:
        yield compose_gateway(load_provider(provider), transport, retry=RetryPolicy(attempts=1))


def compose(store: SQLiteStore, gateway: ModelGateway, *, live: bool) -> AgentRuntime:
    registry = ToolRegistry()
    install_builtins(registry)
    dispatcher = ToolDispatcher(
        registry,
        PermissionEngine(),
        ToolScheduler(),
        store,
        events=store,
        normalizer=ResultNormalizer(artifacts=store),
    )
    config = AgentConfig(
        AGENT,
        "live-model" if live else "fixture",
        frozenset(TOOLS),
        budget=BudgetLimit(model_rounds=6, tool_calls=16, automatic_seconds=45),
        model_attempts=6,
        output_tokens=192,
    )
    return AgentRuntime(
        RuntimeDependencies(gateway, dispatcher, store, store, ContextBuilder(PromptRegistry())),
        (config,),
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
) -> RunResult:
    if not text.strip():
        raise ValueError("Input cannot be empty")
    if len(text.encode("utf8")) > 16_000:
        raise ValueError("Input exceeds the local input limit")
    run_id = "run-" + uuid4().hex
    request = RunRequest(
        RunContext(session_id=session_id, run_id=run_id),
        AGENT,
        text,
        TrustedActor(
            store.actor, store.tenant, frozenset(TOOLS), domains=frozenset({"synthetic-commerce"})
        ),
    )
    store.reserve(run_id, session_id, AGENT)
    renderer = Renderer(as_json)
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
    store.save_result(run_id, {**report, "metrics": observations})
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


async def repl(store: SQLiteStore, runtime: AgentRuntime, session_id: str | None) -> int:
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
            elif line.startswith("/"):
                print(HELP)
            else:
                current = current or create(store)
                await turn(store, runtime, current, line, as_json=False)
        except (KeyError, ValueError, RuntimeError) as error:
            print(safe(str(error)), file=sys.stderr)


async def execute(store: SQLiteStore, args: argparse.Namespace) -> int:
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
        with args.path.open("x", encoding="utf8", newline="\n") as stream:
            for event in events:
                stream.write(event.model_dump_json() + "\n")
        return 0
    async with configured_gateway(args.provider) as gateway:
        runtime = compose(store, gateway, live=args.provider is not None)
        if args.command == "chat":
            return await repl(store, runtime, args.session)
        session = args.session or create(store)
        result = await turn(store, runtime, session, args.text, as_json=args.json)
        if result.outcome is Outcome.CANCELLED:
            return 130
        return int(result.outcome in {Outcome.FAILED, Outcome.EXTERNAL_OUTCOME_UNKNOWN})


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="nexus", description=__doc__)
    cli.add_argument(
        "--db",
        type=Path,
        default=Path(os.environ.get("NEXUS_DB", Path.home() / ".nexus" / "sessions.sqlite3")),
    )
    cli.add_argument(
        "--provider", choices=("anthropic", "chat"), help="opt in to a configured real model"
    )
    commands = cli.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("text")
    run.add_argument("--session")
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
    export.add_argument("path", type=Path)
    return cli


def main() -> None:
    args = parser().parse_args()
    try:
        with SQLiteStore(args.db, "local", getpass.getuser()) as store:
            code = asyncio.run(execute(store, args))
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
