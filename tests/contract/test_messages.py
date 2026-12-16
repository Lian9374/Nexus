import json
from datetime import datetime

import pytest
from pydantic import ValidationError

from nexus.core.errors import NexusError
from nexus.core.messages import FinishReason, Message, Role, TextBlock, validate_transcript
from nexus.core.tools import EffectCertainty, ToolStatus
from nexus.core.wire import DecodeError


@pytest.mark.parametrize(
    ("role", "finish"),
    [
        pytest.param(Role.SYSTEM, None, id="MSG-01"),
        pytest.param(Role.USER, None, id="MSG-02"),
        pytest.param(Role.ASSISTANT, FinishReason.STOP, id="MSG-03"),
        pytest.param(Role.ASSISTANT, FinishReason.OUTPUT_LIMIT, id="MSG-OUTPUT-LIMIT"),
        pytest.param(Role.ASSISTANT, FinishReason.ERROR, id="MSG-ERROR"),
    ],
)
def test_text_roundtrip(make_message, role, finish):
    message = make_message(role, 0, reason=finish)
    assert Message.from_json(message.model_dump_json()) == message
    assert message.blocks[0].text == ""


@pytest.mark.parametrize(
    ("calls", "prefix"),
    [
        pytest.param(("call",), (), id="MSG-04"),
        pytest.param(("call-a", "call-b"), (), id="MSG-05"),
        pytest.param(("call",), (TextBlock(text="first"),), id="MSG-06"),
    ],
)
def test_assistant_call_blocks(assistant, calls, prefix):
    message = assistant(*calls, prefix=prefix)
    assert Message.from_json(message.model_dump_json()) == message
    assert tuple(call.call_id for call in message.tool_calls) == calls
    assert message.blocks[: len(prefix)] == prefix
    with pytest.raises((ValidationError, AttributeError)):
        message.sequence = 99
    with pytest.raises(TypeError):
        message.tool_calls[0].arguments["nested"]["values"][0] = 99


def test_MSG_07_correlation_and_completion(assistant, tool_message):
    call = assistant("call")
    result = tool_message()
    validate_transcript((call,))
    with pytest.raises(NexusError, match="UNRESOLVED_TOOL_CALL"):
        validate_transcript((call,), complete_run="run")
    validate_transcript((call, result), complete_run="run")
    assert Message.from_json(result.model_dump_json()) == result


@pytest.mark.parametrize(
    ("call_id", "run"),
    [
        pytest.param("other", "run", id="MSG-08"),
        pytest.param("call", "other-run", id="MSG-09"),
    ],
)
def test_reject_unrecognized_call(assistant, tool_message, call_id, run):
    with pytest.raises(NexusError, match="UNRECOGNIZED_TOOL_CALL"):
        validate_transcript((assistant("call"), tool_message(call_id, run)))


def test_MSG_10_protocol_version_and_parse_errors(make_message):
    wire = json.loads(make_message(Role.USER, 0).model_dump_json())
    wire["schema_version"] = 9
    with pytest.raises(DecodeError, match="UNSUPPORTED_SCHEMA_VERSION"):
        Message.from_json(json.dumps(wire))
    with pytest.raises(DecodeError, match="INVALID_PROTOCOL_DATA"):
        Message.from_json('{"broken"')


def test_MSG_11_illegal_content(make_message, assistant, tool_message):
    with pytest.raises(ValidationError, match="TOOL_CALL_PARENT"):
        make_message(Role.USER, 1, blocks=assistant("call").blocks)
    with pytest.raises(ValidationError, match="TOOL_RESULT_BLOCK_REQUIRED"):
        make_message(Role.TOOL, 1)
    with pytest.raises(ValidationError, match="TOOL_RESULT_PARENT"):
        make_message(Role.ASSISTANT, 5, reason=FinishReason.STOP, blocks=tool_message().blocks)
    with pytest.raises(ValidationError, match="MESSAGE_FINISH_REASON"):
        make_message(Role.ASSISTANT, 1)
    with pytest.raises(ValidationError, match="TOOL_CALL_FINISH_REASON"):
        make_message(Role.ASSISTANT, 1, reason=FinishReason.TOOL_CALLS)
    with pytest.raises(ValidationError):
        make_message(Role.USER, 1).evolve(created_at=datetime(2026, 1, 1))


def test_MSG_12_order_identity_and_duplicate_final(make_message, assistant, tool_message):
    user, call, result = make_message(Role.USER, 0), assistant("call"), tool_message()
    with pytest.raises(NexusError, match="MESSAGE_ORDER_OR_SESSION"):
        validate_transcript((call, user))
    with pytest.raises(NexusError, match="DUPLICATE_MESSAGE_ID"):
        validate_transcript(
            (
                user,
                call.evolve(
                    message_id=user.message_id,
                    blocks=(TextBlock(text=""),),
                    finish_reason=FinishReason.STOP,
                ),
            )
        )
    with pytest.raises(NexusError, match="DUPLICATE_TOOL_CALL"):
        validate_transcript((assistant("call", "call"),))
    with pytest.raises(NexusError, match="TOOL_RESULT_ALREADY_SETTLED"):
        validate_transcript((call, result, tool_message(seq=3)))


def test_unknown_then_reconcile_and_execution_collision(assistant, tool_message):
    call = assistant("call", "other")
    unknown = tool_message(status=ToolStatus.UNKNOWN, certainty=EffectCertainty.UNKNOWN)
    with pytest.raises(NexusError, match="EXECUTION_ID_REUSED"):
        validate_transcript((call, unknown, tool_message("other", seq=3)))
    validate_transcript(
        (call, unknown, tool_message(seq=3), tool_message("other", seq=4, execution_id="another")),
        complete_run="run",
    )


def test_wire_duplicate_members_and_boolean_version_rejected(make_message):
    wire = make_message(Role.USER, 0).model_dump_json()
    with pytest.raises(DecodeError, match="INVALID_PROTOCOL_DATA"):
        Message.from_json(
            wire.replace('"schema_version":1', '"schema_version":1,"schema_version":1')
        )
    with pytest.raises(DecodeError, match="UNSUPPORTED_SCHEMA_VERSION"):
        Message.from_json(wire.replace('"schema_version":1', '"schema_version":true'))


def test_unknown_attempt_cannot_be_silently_replaced(assistant, tool_message):
    uncertain = tool_message(status=ToolStatus.TIMEOUT, certainty=EffectCertainty.UNKNOWN)
    finished = tool_message(seq=3, execution_id="other-execution")
    with pytest.raises(NexusError, match="UNRESOLVED_PRIOR_EXECUTION"):
        validate_transcript((assistant("call"), uncertain, finished), complete_run="run")
