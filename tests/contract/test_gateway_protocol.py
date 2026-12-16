import asyncio
import json
import random
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from nexus.core.messages import FinishReason, Role, TextBlock
from nexus.core.model import Availability
from nexus.model.config import ProviderSettings, compose_gateway, load_provider
from nexus.model.errors import GatewayError
from nexus.model.gateway import Capabilities, RetryPolicy, Support, collect_stream
from nexus.model.protocol import request_payload
from nexus.model.providers import HTTPProviderOptions
from nexus.model.smoke import FixtureBytes, request, result_history
from nexus.model.sse import SSEParser
from nexus.model.telemetry import InMemoryTelemetry
from nexus.model.transport import HttpTransport
from nexus.model.usage import Rates, usage

FIXTURES = Path(__file__).parents[1] / "fixtures" / "model"
DIALECTS = pytest.mark.parametrize("dialect", ["anthropic", "chat"])


def gateway(dialect, transport, telemetry=None, attempts=1):
    settings = ProviderSettings(
        HTTPProviderOptions(
            dialect,
            dialect,
            "https://fixture.invalid/v1",
            {"fixture": "native"},
            SecretStr("fixture-secret"),
        ),
        Capabilities(dialect, streaming=Support.SUPPORTED, tools=Support.SUPPORTED),
        "fixture",
    )
    return compose_gateway(
        settings,
        transport,
        observer=telemetry,
        retry=RetryPolicy(attempts=attempts, initial=0, maximum=0, jitter=0),
    )


def sync(call):
    return asyncio.run(call)


def complete_body(dialect, *, tools=False):
    calls = [
        ("call-a", "query_order", {"order_id": "ORD-1024"}),
        ("call-b", "get_policy", {"order_id": "ORD-1024"}),
    ]
    if dialect == "anthropic":
        return {
            "id": "native-a",
            "role": "assistant",
            "model": "native",
            "type": "message",
            "content": [
                {"type": "text", "text": "hello"},
                *(
                    {"type": "tool_use", "id": id_, "name": name, "input": args}
                    for id_, name, args in (calls if tools else [])
                ),
            ],
            "stop_reason": "tool_use" if tools else "end_turn",
            "usage": {"input_tokens": 5, "output_tokens": 3},
        }
    return {
        "id": "native-b",
        "model": "native",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if tools else "stop",
                "message": {
                    "role": "assistant",
                    "content": "hello",
                    "tool_calls": [
                        {
                            "id": id_,
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                        for id_, name, args in (calls if tools else [])
                    ],
                },
            }
        ],
        "usage": {
            "prompt_tokens": 5,
            "completion_tokens": 3,
            "total_tokens": 8,
            "prompt_tokens_details": {"cached_tokens": 0},
        },
    }


@DIALECTS
def test_MP_01_text_nonstream_response(dialect):
    async def case():
        async def handler(req):
            body = json.loads(req.content)
            assert body["model"] == "native" and body["stream"] is False
            assert req.url.host == "fixture.invalid"
            return httpx.Response(
                200, json=complete_body(dialect), headers={"request-id": "request-native"}
            )

        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            result = await gateway(dialect, transport).complete(request("fixture", "text"))
        assert result.message.blocks[0].text == "hello"
        assert result.finish_reason is FinishReason.STOP
        assert result.provider_request_id == "request-native"
        assert result.usage.total_tokens == 8

    sync(case())


@DIALECTS
def test_MP_02_03_04_instruction_history_and_definitions(dialect):
    initial = request("fixture", "mapping", tools=("query_order",), required=True)
    user = initial.messages[0]
    system = user.evolve(
        role=Role.SYSTEM, sequence=0, message_id="system", blocks=(TextBlock(text="instruction"),)
    )
    past = user.evolve(role=Role.USER, sequence=1, message_id="past")
    reply = user.evolve(
        role=Role.ASSISTANT, sequence=2, message_id="reply", finish_reason=FinishReason.STOP
    )
    initial = initial.evolve(messages=(system, past, reply, user.evolve(sequence=3)))
    data = request_payload(
        initial,
        dialect,
        "native",
        streaming=True,
        stream_usage=True,
        parallel_tools=False,
        cache_system=True,
    )
    assert (
        data["tools"][0].get("name", data["tools"][0].get("function", {}).get("name"))
        == "query_order"
    )
    if dialect == "anthropic":
        assert data["system"][0] == {
            "type": "text",
            "text": "instruction",
            "cache_control": {"type": "ephemeral"},
        }
        assert data["tool_choice"] == {"type": "any", "disable_parallel_tool_use": True}
        assert [item["role"] for item in data["messages"]] == ["user", "assistant", "user"]
    else:
        assert data["messages"][0]["role"] == "system"
        assert data["stream_options"] == {"include_usage": True}
        assert data["parallel_tool_calls"] is False


@DIALECTS
def test_MP_05_06_nonstream_tools_and_result_mapping(dialect):
    async def case():
        initial = request("fixture", "tools", tools=("query_order", "get_policy"))
        async with HttpTransport(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=complete_body(dialect, tools=True))
            )
        ) as transport:
            result = await gateway(dialect, transport).complete(initial)
        assert [call.name for call in result.message.tool_calls] == ["query_order", "get_policy"]
        assert result.message.blocks[0].text == "hello"
        history = result_history(initial, result)
        data = request_payload(history, dialect, "native", streaming=False)
        if dialect == "anthropic":
            results = data["messages"][-1]["content"]
            assert [block["tool_use_id"] for block in results] == ["call-a", "call-b"]
        else:
            assert [message["tool_call_id"] for message in data["messages"][-2:]] == [
                "call-a",
                "call-b",
            ]

    sync(case())


def parse_chunks(parts, *, cap=256_000):
    parser = SSEParser(cap)
    frames = [frame for part in parts for frame in parser.feed(part)]
    parser.finish()
    return frames


@pytest.mark.parametrize("chunk_size", [1, 2, 7, 4096])
def test_MP_08_09_10_11_bytes_utf8_multiline_and_controls(chunk_size):
    blob = "\ufeff:ping\r\nid: abc\revent: test\ndata: 你\r\ndata: 好\r\rdata: tail\n\n".encode()
    result = parse_chunks(blob[i : i + chunk_size] for i in range(0, len(blob), chunk_size))
    assert [(x.data, x.event, x.event_id) for x in result] == [
        ("你\n好", "test", "abc"),
        ("tail", "message", "abc"),
    ]


@DIALECTS
def test_chunk_partition_property(dialect):
    raw = (FIXTURES / f"{dialect}_tool.sse").read_bytes()
    expected = parse_chunks([raw])
    for seed in range(30):
        rng = random.Random(seed)
        points = [0, *sorted(rng.sample(range(1, len(raw)), 25)), len(raw)]
        assert parse_chunks(raw[a:b] for a, b in zip(points, points[1:], strict=False)) == expected


def test_parser_limits_and_malformed_frames():
    with pytest.raises(GatewayError, match="SSE_EVENT_LIMIT"):
        parse_chunks([b"data: 123456789"], cap=10)
    with pytest.raises(GatewayError, match="SSE_INCOMPLETE_FRAME"):
        parse_chunks([b"data: no-frame"])
    with pytest.raises(GatewayError, match="SSE_INVALID_UTF8"):
        parse_chunks([b"data: \xff"])


def chat_event(delta, reason=None):
    return (
        "data: "
        + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": reason}]})
        + "\n\n"
    ).encode()


def anthropic_event(kind, **fields):
    return ("event: " + kind + "\ndata: " + json.dumps({"type": kind, **fields}) + "\n\n").encode()


def add_tool(dialect, raw):
    if dialect == "anthropic":
        # Interleave two official content blocks to exercise independent indices.
        frames = raw.split(b"\n\n")
        first = next(
            frame
            for frame in frames
            if b"event: content_block_start" in frame and b'"index":1' in frame
        )
        close = next(
            frame
            for frame in frames
            if b"event: content_block_stop" in frame and b'"index":1' in frame
        )
        second = anthropic_event(
            "content_block_start",
            index=2,
            content_block={
                "type": "tool_use",
                "id": "call-b",
                "name": "get_policy",
                "input": {},
            },
        )
        delta = anthropic_event(
            "content_block_delta", index=2, delta={"type": "input_json_delta", "partial_json": "{}"}
        )
        close_second = anthropic_event("content_block_stop", index=2)
        return raw.replace(first + b"\n\n", first + b"\n\n" + second + delta).replace(
            close + b"\n\n",
            close + b"\n\n" + close_second,
        )
    before = chat_event(
        {
            "tool_calls": [
                {
                    "index": 1,
                    "id": "call-b",
                    "function": {
                        "name": "get_policy",
                        "arguments": "{}",
                    },
                }
            ]
        }
    )
    target = next(frame for frame in raw.split(b"\n\n") if b'"finish_reason":"tool_calls"' in frame)
    return raw.replace(target, before + target)


@DIALECTS
@pytest.mark.parametrize("multi", [False, True])
def test_MP_12_13_14_15_16_stream_tool_blocks(dialect, multi):
    raw = (FIXTURES / f"{dialect}_tool.sse").read_bytes()
    raw = (anthropic_event("ping") if dialect == "anthropic" else b": heartbeat\n\n") + raw
    if multi:
        raw = add_tool(dialect, raw)

    async def case():
        carrier = FixtureBytes(raw, size=1)
        async with HttpTransport(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    stream=carrier,
                )
            )
        ) as transport:
            result = await collect_stream(
                gateway(dialect, transport),
                request("fixture", "toolstream", tools=("query_order", "get_policy")),
            )
        assert carrier.closed
        assert result.message.blocks[0].text == "查询中"
        assert [call.call_id for call in result.message.tool_calls] == (
            ["call-a", "call-b"] if multi else ["call-a"]
        )
        assert result.message.tool_calls[0].arguments == {"order_id": "ORD-1024"}
        assert result.usage.total_tokens == 20

    sync(case())


@DIALECTS
@pytest.mark.parametrize("variant", ["invalid", "cut", "duplicate", "unknown_reason"])
def test_MP_17_18_19_no_success_for_invalid_or_cut_stream(dialect, variant):
    raw = (FIXTURES / f"{dialect}_tool.sse").read_bytes()
    if variant == "invalid":
        mutated = raw.replace(b"ORD-1024" + bytes((92, 34, 125)), b"ORD-1024" + bytes((92, 34)))
        assert mutated != raw
        raw = mutated
    elif variant == "cut":
        raw = raw[:-24]
    elif variant == "duplicate":
        raw += anthropic_event("message_stop") if dialect == "anthropic" else b"data: [DONE]\n\n"
    else:
        raw = (
            raw.replace(b'"stop_reason":"tool_use"', b'"stop_reason":"new"')
            if dialect == "anthropic"
            else raw.replace(
                b'"finish_reason":"tool_calls"',
                b'"finish_reason":"new"',
            )
        )
    assert raw

    async def case():
        carrier = FixtureBytes(raw)
        async with HttpTransport(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    stream=carrier,
                )
            )
        ) as transport:
            with pytest.raises(GatewayError):
                await collect_stream(
                    gateway(dialect, transport),
                    request("fixture", "broken", tools=("query_order",)),
                )
        assert carrier.closed

    sync(case())


@DIALECTS
def test_MP_07_plain_text_stream(dialect):
    raw = (
        (
            anthropic_event("message_start", message={"role": "assistant"})
            + anthropic_event(
                "content_block_start", index=0, content_block={"type": "text", "text": "hello"}
            )
            + anthropic_event("content_block_stop", index=0)
            + anthropic_event("message_delta", delta={"stop_reason": "end_turn"})
            + anthropic_event("message_stop")
        )
        if dialect == "anthropic"
        else chat_event({"content": "hello"}) + chat_event({}, "stop") + b"data: [DONE]\n\n"
    )

    async def case():
        async with HttpTransport(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    stream=FixtureBytes(raw),
                )
            )
        ) as transport:
            result = await collect_stream(
                gateway(dialect, transport), request("fixture", "text-stream")
            )
        assert result.message.blocks[0].text == "hello"
        assert result.usage.availability is Availability.UNKNOWN

    sync(case())


@pytest.mark.parametrize(
    ("status", "calls", "code"),
    [
        (401, 1, "AUTHENTICATION_ERROR"),
        (429, 2, "RATE_LIMIT"),
        (503, 2, "PROVIDER_OVERLOADED"),
    ],
)
@DIALECTS
def test_MP_20_21_22_bounded_http_retries(dialect, status, calls, code):
    async def case():
        telemetry = InMemoryTelemetry()
        invoked = 0

        async def handler(req):
            nonlocal invoked
            invoked += 1
            return httpx.Response(
                status,
                headers={"Retry-After": "0"},
                json={"error": {"message": "do-not-record-secret"}},
            )

        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            with pytest.raises(GatewayError, match=code):
                await gateway(dialect, transport, telemetry, attempts=2).complete(
                    request("fixture", "retry")
                )
        assert invoked == calls
        assert len([item for item in telemetry.records if item.event == "retry"]) == calls - 1
        assert "do-not-record-secret" not in repr(telemetry.records)

    sync(case())


def test_MP_27_28_usage_cache_cost_and_unknown():
    price = Rates("synthetic-rate", Decimal("2"), Decimal("6"), Decimal("0.5"), Decimal("3"))
    result = usage(
        {
            "input_tokens": 10,
            "output_tokens": 7,
            "cache_read_input_tokens": 2,
            "cache_creation_input_tokens": 1,
        },
        anthropic=True,
        rates=price,
    )
    assert (result.total_tokens, result.cached_input_tokens, result.cost_microusd) == (20, 2, 66)
    result = usage({"prompt_tokens": 13, "completion_tokens": 7}, anthropic=False, rates=price)
    assert result.availability is Availability.UNKNOWN
    assert result.input_tokens == 13 and result.cost_microusd is None
    precise = usage(
        {"prompt_tokens": 1, "completion_tokens": 0, "prompt_cache_hit_tokens": 1},
        anthropic=False,
        rates=price,
    )
    assert precise.cost_microusd == 1


def test_MP_29_30_config_credentials_and_trace():
    env = {
        "OPENAI_API_KEY": "fallback-secret",
        "NEXUS_MODEL_API_KEY": "preferred-secret",
        "OPENAI_MODEL": "fixture-name",
        "OPENAI_BASE_URL": "https://fixture.invalid/v1",
    }
    config = load_provider("chat", environ=env)
    assert config.options.credential.get_secret_value() == "preferred-secret"
    assert "preferred-secret" not in repr(config)

    async def case():
        telemetry = InMemoryTelemetry()
        hits = []

        async def handler(req):
            hits.append(req.url.host)
            assert req.headers["authorization"] == "Bearer preferred-secret"
            return httpx.Response(302, headers={"location": "https://untrusted.invalid"})

        async with HttpTransport(transport=httpx.MockTransport(handler)) as transport:
            api = compose_gateway(config, transport, observer=telemetry)
            with pytest.raises(GatewayError, match="UNKNOWN_MODEL"):
                await api.complete(request("unregistered", "route"))
            original = request(config.alias, "secure")
            with pytest.raises(GatewayError, match="UNEXPECTED_HTTP_STATUS"):
                await api.complete(original)
        assert hits == ["fixture.invalid"]
        assert telemetry.records[-1].trace_id == original.context.trace.trace_id
        assert "preferred-secret" not in repr(telemetry.records)

    sync(case())


@pytest.mark.parametrize(
    ("event", "code"),
    [
        (
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "x"}}),
            "PROVIDER_START_MISSING",
        ),
        (("message_start", {"message": {"role": "user"}}), "INVALID_PROVIDER_START"),
        (("message_start", {"message": {"role": "assistant"}}), "DUPLICATE_PROVIDER_START"),
        (("new_critical_event", {}), "UNKNOWN_ANTHROPIC_EVENT"),
        (("content_block_stop", {"index": 4}), "PROVIDER_BLOCK_PHASE"),
        (
            ("content_block_start", {"index": 1000, "content_block": {"type": "text"}}),
            "CONTENT_BLOCK_LIMIT",
        ),
        (
            ("content_block_start", {"index": 0, "content_block": {"type": "unsupported"}}),
            "UNKNOWN_ANTHROPIC_BLOCK",
        ),
    ],
)
def test_anthropic_fail_closed_on_inconsistent_state(event, code):
    from nexus.model.normalizers import Normalizer
    from nexus.model.sse import Frame

    normalizer = Normalizer("anthropic", 16, None)
    kind, payload = event
    if code not in {"PROVIDER_START_MISSING", "INVALID_PROVIDER_START"}:
        normalizer.feed(
            Frame(json.dumps({"type": "message_start", "message": {"role": "assistant"}}))
        )
    with pytest.raises(GatewayError, match=code):
        normalizer.feed(Frame(json.dumps({"type": kind, **payload})))


def test_anthropic_thinking_discarded_and_provider_error_classified():
    from nexus.model.normalizers import Normalizer
    from nexus.model.sse import Frame

    state = Normalizer("anthropic", 16, None)
    for data in (
        {"type": "message_start", "message": {"role": "assistant"}},
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "thinking", "thinking": "secret"},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "secret"},
        },
        {"type": "content_block_stop", "index": 0},
    ):
        assert state.feed(Frame(json.dumps(data))) == []
    assert state.ignored_extensions == 1
    with pytest.raises(GatewayError, match="PROVIDER_OVERLOADED") as exc:
        state.feed(Frame('{"type":"error","error":{"type":"overloaded_error","message":"secret"}}'))
    assert "secret" not in str(exc.value)
    assert exc.value.provider_code == "overloaded_error"


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"index": 1}, "UNSUPPORTED_CHAT_CHOICES"),
        ({"delta": {"role": "user"}}, "UNEXPECTED_CHAT_ROLE"),
        ({"delta": {"audio": {"id": "sample"}}}, "UNSUPPORTED_CHAT_DELTA"),
        ({"delta": {"tool_calls": [{"index": 0, "type": "retrieval"}]}}, "UNSUPPORTED_CHAT_TOOL"),
        (
            {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}},
            "CHAT_TOOL_IDENTITY_MISSING",
        ),
    ],
)
def test_chat_fail_closed_on_wrong_choice_and_tool_delta(patch, code):
    from nexus.model.normalizers import Normalizer
    from nexus.model.sse import Frame

    state = Normalizer("chat", 16, None)
    choice = {"index": 0, "delta": {}, **patch}
    with pytest.raises(GatewayError, match=code):
        state.feed(Frame(json.dumps({"choices": [choice]})))


def test_chat_tool_identity_can_fragment_before_body_then_cannot_change():
    from nexus.model.normalizers import Normalizer
    from nexus.model.sse import Frame

    state = Normalizer("chat", 16, None)

    def send(data):
        return state.feed(
            Frame(json.dumps({"choices": [{"index": 0, "delta": {"tool_calls": [data]}}]}))
        )

    assert send({"index": 0, "id": "call-", "function": {"name": "query_"}}) == []
    events = send({"index": 0, "id": "a", "function": {"name": "order", "arguments": "{}"}})
    assert events[0].name == "query_order" and events[0].call_id == "call-a"
    with pytest.raises(GatewayError, match="CHAT_TOOL_IDENTITY_CHANGED"):
        send({"index": 0, "id": "new-id", "function": {"arguments": " "}})
