import pytest
from pydantic import ValidationError

from nexus.core.errors import ErrorCategory, ErrorInfo, NexusError
from nexus.core.messages import FinishReason
from nexus.core.model import TokenUsage
from nexus.core.stream import (
    MessageComplete,
    MessageStart,
    StreamAssembler,
    StreamError,
    StreamEvent,
    TextDelta,
    ToolArgumentsDelta,
    ToolCallComplete,
    ToolCallStart,
    UsageUpdate,
)


@pytest.fixture
def stream(now, context):
    return MessageStart(context=context, message_sequence=1, timestamp=now, source="adapter")


def push(assembler, sequence, payload, request="request"):
    event = StreamEvent(
        request_id=request, message_id="message", sequence=sequence, payload=payload
    )
    return assembler.push(StreamEvent.from_json(event.model_dump_json()))


def test_interleaved_tools_sort_by_content_index(stream):
    assembler = StreamAssembler()
    payloads = (
        stream,
        ToolCallStart(index=2, call_id="second", name="lookup"),
        ToolCallStart(index=1, call_id="first", name="lookup"),
        ToolArgumentsDelta(index=2, call_id="second", fragment='{"cost":'),
        TextDelta(index=0, text="before "),
        ToolArgumentsDelta(index=1, call_id="first", fragment="{}"),
        ToolCallComplete(index=1, call_id="first"),
        TextDelta(index=0, text="calls"),
        ToolArgumentsDelta(index=2, call_id="second", fragment="5}"),
        ToolCallComplete(index=2, call_id="second"),
        UsageUpdate(usage=TokenUsage()),
    )
    for sequence, payload in enumerate(payloads):
        assert push(assembler, sequence, payload) is None
    result = push(assembler, len(payloads), MessageComplete(reason=FinishReason.TOOL_CALLS))
    assert result.blocks[0].text == "before calls"
    assert [call.call_id for call in result.tool_calls] == ["first", "second"]
    assert result.tool_calls[1].arguments["cost"] == 5
    with pytest.raises(NexusError, match="STREAM_EVENT_ORDER"):
        push(assembler, len(payloads) + 1, TextDelta(index=0, text="late"))


@pytest.mark.parametrize("fragment", ["{", "[]", '{"x":1,"x":2}', '{"x":NaN}'])
def test_reject_incomplete_non_object_or_ambiguous_json(stream, fragment):
    assembler = StreamAssembler()
    push(assembler, 0, stream)
    push(assembler, 1, ToolCallStart(index=0, call_id="call", name="lookup"))
    push(assembler, 2, ToolArgumentsDelta(index=0, call_id="call", fragment=fragment))
    with pytest.raises(NexusError, match="STREAM_INVALID_ARGUMENTS"):
        push(assembler, 3, ToolCallComplete(index=0, call_id="call"))


def test_stream_start_sequence_correlation_and_arguments_limit(stream):
    assembler = StreamAssembler(max_argument_chars=3)
    start = ToolCallStart(index=0, call_id="call", name="lookup")
    with pytest.raises(ValueError):
        StreamAssembler(max_argument_chars=0)
    with pytest.raises(NexusError, match="STREAM_START_REQUIRED"):
        push(assembler, 0, start)
    push(assembler, 0, stream)
    with pytest.raises(NexusError, match="STREAM_EVENT_ORDER"):
        push(assembler, 4, start)
    with pytest.raises(NexusError, match="STREAM_CORRELATION"):
        push(assembler, 1, start, request="other")
    with pytest.raises(NexusError, match="STREAM_DUPLICATE_START"):
        push(assembler, 1, stream)
    push(assembler, 1, start)
    for payload, code in [
        (start, "STREAM_DUPLICATE_TOOL"),
        (TextDelta(index=0, text="x"), "STREAM_BLOCK_TYPE"),
        (ToolArgumentsDelta(index=0, call_id="other", fragment="{}"), "STREAM_TOOL_PHASE"),
        (ToolArgumentsDelta(index=0, call_id="call", fragment="    "), "STREAM_ARGUMENT_LIMIT"),
        (MessageComplete(reason=FinishReason.TOOL_CALLS), "STREAM_UNFINISHED_TOOL"),
    ]:
        with pytest.raises(NexusError, match=code):
            push(assembler, 2, payload)


@pytest.mark.parametrize(
    "finish", [FinishReason.OUTPUT_LIMIT, FinishReason.ERROR, FinishReason.CANCELLED]
)
def test_abnormal_stream_never_publishes_executable_tools(stream, finish):
    assembler = StreamAssembler()
    push(assembler, 0, stream)
    push(assembler, 1, ToolCallStart(index=0, call_id="call", name="lookup"))
    push(assembler, 2, ToolArgumentsDelta(index=0, call_id="call", fragment="{}"))
    push(assembler, 3, ToolCallComplete(index=0, call_id="call"))
    error = ErrorInfo(category=ErrorCategory.MODEL, code="PROVIDER_FAILURE")
    payload = (
        StreamError(error=error) if finish is FinishReason.ERROR else MessageComplete(reason=finish)
    )
    result = push(assembler, 4, payload)
    assert result.finish_reason is finish
    assert not result.tool_calls
    assert assembler.error == (error if finish is FinishReason.ERROR else None)


def test_complete_stop_cannot_hide_tools(stream):
    assembler = StreamAssembler()
    push(assembler, 0, stream)
    push(assembler, 1, ToolCallStart(index=0, call_id="call", name="lookup"))
    push(assembler, 2, ToolArgumentsDelta(index=0, call_id="call", fragment="{}"))
    push(assembler, 3, ToolCallComplete(index=0, call_id="call"))
    with pytest.raises(ValidationError, match="TOOL_CALL_FINISH_REASON"):
        push(assembler, 4, MessageComplete(reason=FinishReason.STOP))
