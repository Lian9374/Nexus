"""Durable framework comparisons on the same Scripted Agent and payment fixture."""
import argparse
import asyncio
import csv
from pathlib import Path

from lab import dispatch_attempt, run


def langgraph_dispatch():
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.func import entrypoint, task
    from langgraph.types import Command, interrupt

    @task
    def provider_attempt(args):
        return dispatch_attempt(Path(args[0]), *args[1:])

    def dispatch(root, *args):
        with SqliteSaver.from_conn_string(str(root / f"langgraph-{args[4]}-{args[5]}.db")) as saver:
            @entrypoint(checkpointer=saver)
            def execute(spec):
                observation = provider_attempt(spec).result()
                interrupt({"phase": "after_tool", "observed": observation["outcome"]})
                return observation

            config = {"configurable": {"thread_id": f"{args[4]}-{args[5]}"}}
            payload = [str(root), *args]
            paused = execute.invoke(payload, config=config, durability="sync")
            if not paused.get("__interrupt__"):
                raise RuntimeError("Expected durable interruption after the saved tool task")
        # A fresh checkpoint connection and graph instance resume from disk.
        with SqliteSaver.from_conn_string(str(root / f"langgraph-{args[4]}-{args[5]}.db")) as saver:
            @entrypoint(checkpointer=saver)
            def execute(spec):
                observation = provider_attempt(spec).result()
                interrupt({"phase": "after_tool", "observed": observation["outcome"]})
                return observation

            return execute.invoke(Command(resume=True), config=config, durability="sync")

    return dispatch


def matrix(output, trials, label, dispatch):
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for scenario in ("E01", "E02", "E02-distinct", "E03", "E03-balance"):
        for mode in "ABCD":
            for seed in range(trials):
                name = f"{scenario}_{mode}_{label}_{seed:03}"
                row = run(output / name, scenario, mode, "contract", seed, dispatch)
                rows.append(dict(row, policy=label))
    with (output / "BASELINE_RESULTS.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} trials recorded at {output}")


async def temporal_matrix(output, trials, address, binary):
    from temporalio.client import Client
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from temporal_workflow import ToolAttemptWorkflow, provider_attempt

    async def execute(client):
        loop = asyncio.get_running_loop()

        async def invoke(root, args):
            identifier = f"{output.name}-{root.name}-{args[4]}-{args[5]}"
            handle = await client.start_workflow(
                ToolAttemptWorkflow.run, [str(root.relative_to(Path.cwd()) if root.is_relative_to(Path.cwd()) else root), *args], id=identifier, task_queue="nexus-phase0",
            )
            result = await handle.result()
            history = await handle.fetch_history()
            (root / f"history-{args[4]}-{args[5]}.json").write_text(
                history.to_json(), encoding="utf-8",
            )
            return result

        def dispatch(root, *args):
            future = asyncio.run_coroutine_threadsafe(invoke(root, args), loop)
            return future.result(timeout=60)

        async with Worker(client, task_queue="nexus-phase0", workflows=[ToolAttemptWorkflow],
                          activities=[provider_attempt]):
            await asyncio.to_thread(matrix, output, trials, "B3", dispatch)

    if address:
        await execute(await Client.connect(address))
    else:
        async with await WorkflowEnvironment.start_local(
            dev_server_existing_path=binary,
            dev_server_download_version="1.5.0",
        ) as env:
            await execute(env.client)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("framework", choices=["B2", "B3"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--temporal-address")
    parser.add_argument("--temporal-binary")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("trials must be positive")
    output = args.output.resolve()
    if args.framework == "B2":
        matrix(output, args.trials, "B2", langgraph_dispatch())
    else:
        asyncio.run(temporal_matrix(output, args.trials, args.temporal_address, args.temporal_binary))


if __name__ == "__main__":
    main()
