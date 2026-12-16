import asyncio
from contextlib import aclosing
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from nexus.core.budget import BudgetLimit
from nexus.core.messages import FinishReason
from nexus.core.stream import MessageComplete, TextDelta
from nexus.model.config import ProviderSettings, compose_gateway
from nexus.model.errors import GatewayError
from nexus.model.gateway import (
    Capabilities,
    ModelBudget,
    ModelGateway,
    ModelRouter,
    ProviderRegistry,
    RetryPolicy,
    Support,
    collect_stream,
)
from nexus.model.providers import HTTPProviderOptions, ScriptedModel
from nexus.model.smoke import FixtureBytes, request
from nexus.model.telemetry import InMemoryTelemetry
from nexus.model.transport import HttpTransport, Limits

RAW = (Path(__file__).parents[1] / "fixtures/model/chat_tool.sse").read_bytes()
CAPS = Capabilities("chat", streaming=Support.SUPPORTED, tools=Support.SUPPORTED)
NO_WAIT = RetryPolicy(attempts=2, initial=0, maximum=0, jitter=0)


def gateway(transport, observer=None, retry=NO_WAIT):
    cfg = ProviderSettings(
        HTTPProviderOptions(
            "chat",
            "chat",
            "https://fixture.invalid/v1",
            {"fixture": "test"},
            SecretStr("synthetic"),
        ),
        CAPS,
        alias="fixture",
    )
    return compose_gateway(cfg, transport, observer=observer, retry=retry)


def response(stream):
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=stream)


def test_MP_23_connect_timeout_retries():
    async def case():
        hits = 0

        async def handler(req):
            nonlocal hits
            hits += 1
            raise httpx.ConnectTimeout("sensitive URL", request=req)

        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            with pytest.raises(GatewayError, match="CONNECTION_TIMEOUT") as error:
                await gateway(transport).complete(request("fixture", "connect"))
        assert hits == 2 and "sensitive" not in str(error.value)

    asyncio.run(case())


@pytest.mark.parametrize(
    ("first", "idle", "timeout", "code"),
    [
        (0.015, 1, 1, "FIRST_CONTENT_TIMEOUT"),
        (1, 1, 0.015, "DEADLINE_TIMEOUT"),
        (1, 0.015, 1, "READ_IDLE_TIMEOUT"),
    ],
)
def test_MP_24_heartbeat_cannot_extend_timeouts(first, idle, timeout, code):
    async def case():
        class Stalled(httpx.AsyncByteStream):
            closed = False

            async def __aiter__(self):
                if code == "READ_IDLE_TIMEOUT":
                    yield b'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
                while True:
                    yield b": heartbeat\n\n"
                    await asyncio.sleep(0.002)

            async def aclose(self):
                self.closed = True

        seen = []

        async def handler(req):
            stalled = Stalled()
            seen.append(stalled)
            return response(stalled)

        async with HttpTransport(
            Limits(first_content=first, content_idle=idle), transport=httpx.MockTransport(handler)
        ) as transport:
            with pytest.raises(GatewayError, match=code):
                await collect_stream(
                    gateway(transport), request("fixture", "idle").evolve(timeout_seconds=timeout)
                )
        assert seen and all(body.closed for body in seen)

    asyncio.run(case())


@pytest.mark.parametrize("early", [True, False])
def test_MP_25_retry_only_before_publication(early):
    async def case():
        seen = []

        async def handler(req):
            stream = FixtureBytes((b": early\n\n" if early else RAW[:-24]) if not seen else RAW)
            seen.append(stream)
            return response(stream)

        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            api = gateway(transport)
            req = request("fixture", "delivery", tools=("query_order",))
            if early:
                assert (await collect_stream(api, req)).message.tool_calls
                assert len(seen) == 2
            else:
                with pytest.raises(GatewayError) as error:
                    await collect_stream(api, req)
                assert error.value.emitted and len(seen) == 1
        assert all(stream.closed for stream in seen)

    asyncio.run(case())


def test_MP_26_loopback_socket_cancellation_releases_connection():
    async def case():
        connected, closed = asyncio.Event(), asyncio.Event()

        async def handle(reader, writer):
            try:
                head = await reader.readuntil(b"\r\n\r\n")
                length = next(
                    int(line.partition(b":")[2])
                    for line in head.lower().splitlines()
                    if line.startswith(b"content-length:")
                )
                await reader.readexactly(length)
                data = b'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                    b"Transfer-Encoding: chunked\r\n\r\n"
                    + f"{len(data):x}\r\n".encode()
                    + data
                    + b"\r\n"
                )
                await writer.drain()
                connected.set()
                assert await reader.read() == b""
                closed.set()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        async with server, HttpTransport() as transport:
            port = server.sockets[0].getsockname()[1]
            cfg = ProviderSettings(
                HTTPProviderOptions(
                    "chat",
                    "chat",
                    f"http://127.0.0.1:{port}/v1",
                    {"fixture": "test"},
                    SecretStr("synthetic"),
                ),
                CAPS,
                "fixture",
            )
            telemetry = InMemoryTelemetry()
            api = compose_gateway(cfg, transport, observer=telemetry)
            content = asyncio.Event()

            async def consume():
                async with aclosing(api.stream(request("fixture", "disconnect"))) as events:
                    async for event in events:
                        if isinstance(event.payload, TextDelta):
                            content.set()

            task = asyncio.create_task(consume())
            await asyncio.wait_for(connected.wait(), 3)
            await asyncio.wait_for(content.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(closed.wait(), 3)
            assert api.active == 0
            assert telemetry.counters[("chat", "logical", "cancelled")] == 1

    asyncio.run(case())


def test_concurrency_and_consumer_backpressure():
    async def case():
        entered = 0
        released = 0
        peak = 0
        release = asyncio.Event()
        first = asyncio.Event()

        class Pausing(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
                await release.wait()
                yield b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'

            async def aclose(self):
                nonlocal released
                released += 1

        async def handler(req):
            nonlocal entered, peak
            entered += 1
            peak = max(peak, entered - released)
            return response(Pausing())

        async with HttpTransport(
            Limits(connections=1), transport=httpx.MockTransport(handler)
        ) as transport:
            api = gateway(transport)

            async def consume():
                async with aclosing(api.stream(request("fixture", "first"))) as events:
                    async for event in events:
                        if isinstance(event.payload, TextDelta):
                            first.set()
                            await release.wait()

            task1 = asyncio.create_task(consume())
            await asyncio.wait_for(first.wait(), 1)
            task2 = asyncio.create_task(collect_stream(api, request("fixture", "queued")))
            await asyncio.sleep(0.01)
            assert entered == 1 and api.active == 1
            release.set()
            await asyncio.gather(task1, task2)
            assert peak == 1 and released == 2 and api.active == 0

    asyncio.run(case())


def test_retry_after_larger_than_budget_never_sleeps():
    async def case():
        hits = 0

        async def handler(req):
            nonlocal hits
            hits += 1
            return httpx.Response(429, headers={"Retry-After": "120"}, json={})

        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            with pytest.raises(GatewayError, match="RATE_LIMIT") as error:
                await gateway(transport).complete(request("fixture", "rate"))
        assert hits == 1 and error.value.retry_after == 120

    asyncio.run(case())


def test_model_budget_unknown_charges_and_route_bound():
    async def case():
        registry = ProviderRegistry()
        registry.register(
            "fake",
            ScriptedModel(
                (
                    TextDelta(index=0, text="a"),
                    MessageComplete(reason=FinishReason.STOP),
                )
            ),
            {"fixture": CAPS},
        )
        api = ModelGateway(ModelRouter(registry))
        req = request("fixture", "budget")
        budget = ModelBudget(BudgetLimit())
        await collect_stream(api, req, budget=budget)
        assert budget.attempts == 1 and budget.usage.unknown_usage_calls == 1
        with pytest.raises(GatewayError, match="MODEL_BUDGET_EXHAUSTED"):
            await collect_stream(api, req, budget=budget)
        with pytest.raises(GatewayError, match="MODEL_BUDGET_RUN_MISMATCH"):
            await api.complete(request("fixture", "other"), budget=budget)
        with pytest.raises(GatewayError, match="UNSUPPORTED_CAPABILITY"):
            api.router.route(req, streaming=True, required=("structured_output",))
        with pytest.raises(GatewayError, match="DUPLICATE_PROVIDER_OR_MODEL"):
            registry.register("different", registry.provider("fake"), {"fixture": CAPS})

    asyncio.run(case())


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("read", "READ_IDLE_TIMEOUT"),
        ("pool", "TRANSPORT_TIMEOUT"),
        ("network", "CONNECTION_ERROR"),
        ("encoding", "UNSUPPORTED_RESPONSE_ENCODING"),
        ("large", "RESPONSE_BODY_LIMIT"),
        ("mime", "EXPECTED_EVENT_STREAM"),
    ],
)
def test_transport_resource_bounds_and_error_types(kind, code):
    async def case():
        async def handler(req):
            if kind == "read":
                raise httpx.ReadTimeout("secret", request=req)
            if kind == "pool":
                raise httpx.PoolTimeout("secret", request=req)
            if kind == "network":
                raise httpx.ConnectError("secret", request=req)
            if kind == "encoding":
                return httpx.Response(
                    200, headers={"Content-Encoding": "gzip"}, stream=FixtureBytes(b"bytes")
                )
            if kind == "mime":
                return httpx.Response(200, json={})
            return response(FixtureBytes(b" " * 1025))

        async with HttpTransport(
            Limits(response_bytes=512), transport=httpx.MockTransport(handler)
        ) as transport:
            api = gateway(transport, retry=RetryPolicy(attempts=1))
            with pytest.raises(GatewayError, match=code):
                if kind in {"large", "mime"}:
                    await collect_stream(api, request("fixture", "limits"))
                else:
                    await api.complete(request("fixture", "limits"))

    asyncio.run(case())


def test_recovery_records_failure_and_success_independently():
    async def case():
        invocations = 0

        async def handler(req):
            nonlocal invocations
            invocations += 1
            if invocations == 1:
                return httpx.Response(503, json={})
            return httpx.Response(
                200,
                json={
                    "id": "fixture-response",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "OK"},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

        observer = InMemoryTelemetry()
        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            result = await gateway(transport, observer).complete(request("fixture", "recovered"))
        assert result.message.blocks[0].text == "OK"
        assert [row.outcome for row in observer.records if row.event == "attempt"] == [
            "failed",
            "completed",
        ]
        assert observer.counters[("chat", "logical", "completed")] == 1

    asyncio.run(case())


def test_unobservable_calls_do_not_fail_the_model():
    def fail_observer(item):
        raise OSError("not available")

    async def case():
        registry = ProviderRegistry()
        registry.register(
            "fake",
            ScriptedModel(
                (
                    TextDelta(index=0, text="a"),
                    MessageComplete(reason=FinishReason.STOP),
                )
            ),
            {"fixture": CAPS},
        )
        api = ModelGateway(ModelRouter(registry), observer=fail_observer)
        result = await api.complete(request("fixture", "observer"))
        assert result.finish_reason is FinishReason.STOP and api.telemetry_failures == 2

    asyncio.run(case())


def test_slow_consumer_does_not_trigger_read_idle():
    async def case():
        async with HttpTransport(
            Limits(content_idle=0.02),
            transport=httpx.MockTransport(lambda req: response(FixtureBytes(RAW, size=len(RAW)))),
        ) as transport:
            api = gateway(transport)
            last = None
            async with aclosing(
                api.stream(request("fixture", "slow", tools=("query_order",)))
            ) as events:
                async for item in events:
                    if isinstance(item.payload, TextDelta):
                        await asyncio.sleep(0.045)
                    last = item
            assert isinstance(last.payload, MessageComplete)

    asyncio.run(case())


def test_scripted_responses_can_be_selected_by_request_without_shared_cursor():
    async def case():
        scripts = ScriptedModel(
            (TextDelta(index=0, text="default"), MessageComplete(reason=FinishReason.STOP)),
            {
                "request-second": (
                    TextDelta(index=0, text="other"),
                    MessageComplete(reason=FinishReason.STOP),
                )
            },
        )
        first, second = await asyncio.gather(
            scripts.complete(request("fixture", "first")),
            scripts.complete(request("fixture", "second")),
        )
        assert (first.message.blocks[0].text, second.message.blocks[0].text) == ("default", "other")

    asyncio.run(case())


@pytest.mark.parametrize(
    "bad",
    [
        {"model_timeout": -1},
        {"connections": 0},
        {"event_chars": 0},
    ],
)
def test_invalid_transport_bounds(bad):
    if "model_timeout" in bad:
        bad = {"read": bad["model_timeout"]}
    with pytest.raises(ValueError, match="Invalid transport limits"):
        Limits(**bad)


def test_configured_route_limit_and_unknown_provider():
    registry = ProviderRegistry()
    with pytest.raises(GatewayError, match="UNKNOWN_PROVIDER"):
        registry.provider("missing")
    with pytest.raises(GatewayError, match="INVALID_MODEL_CAPABILITIES"):
        Capabilities("chat", context_window=0)
    registry.register(
        "fake",
        ScriptedModel(()),
        {
            "fixture": Capabilities(
                "fake",
                streaming=Support.SUPPORTED,
                max_output_tokens=1,
            )
        },
    )
    with pytest.raises(GatewayError, match="MODEL_OUTPUT_LIMIT"):
        ModelRouter(registry).route(request("fixture", "bound"), streaming=True)
    with pytest.raises(ValueError, match="Invalid retry policy"):
        RetryPolicy(attempts=0)
