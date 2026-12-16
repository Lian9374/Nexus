import asyncio

import pytest
from pydantic import ValidationError

from nexus import contracts
from nexus.bootstrap import bootstrap
from nexus.core.errors import NexusError
from nexus.core.messages import FinishReason, Role
from nexus.core.model import Availability, ModelRequest, ModelResponse, TokenUsage, ToolChoice
from nexus.core.tools import (
    CancellationContext,
    EffectCertainty,
    EffectClass,
    ToolCall,
    ToolDefinition,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)


@pytest.fixture
def definition():
    return ToolDefinition(
        name="lookup",
        description="Synthetic read",
        input_schema={"type": "object"},
        tool_version="v1",
        effect=EffectClass.READ_ONLY,
        permission_ref="read",
        timeout_seconds=2,
    )


@pytest.fixture
def call(assistant):
    return assistant("call").tool_calls[0]


def test_TOOL_01_definition_roundtrip(definition):
    assert ToolDefinition.from_json(definition.model_dump_json()) == definition


@pytest.mark.parametrize(
    "changes",
    [
        {"input_schema": {"type": "array"}},
        {"timeout_seconds": 0},
        {"description": " "},
    ],
)
def test_TOOL_02_illegal_definition(definition, changes):
    with pytest.raises(ValidationError):
        definition.evolve(**changes)


def test_TOOL_03_invalid_argument_shape(call):
    for arguments in ([], {"n": float("nan")}, None):
        with pytest.raises(ValidationError):
            call.evolve(arguments=arguments)


def test_TOOL_04_incomplete_call_cannot_dispatch(call):
    partial = call.evolve(complete=False, arguments=None)
    assert ToolCall.from_json(partial.model_dump_json()) == partial
    with pytest.raises(NexusError, match="INCOMPLETE_TOOL_CALL"):
        partial.require_complete()


@pytest.mark.parametrize(
    ("status", "certainty"),
    [
        pytest.param(ToolStatus.SUCCESS, EffectCertainty.NONE, id="TOOL-05"),
        pytest.param(ToolStatus.TIMEOUT, EffectCertainty.UNKNOWN, id="TOOL-06"),
        pytest.param(ToolStatus.UNKNOWN, EffectCertainty.UNKNOWN, id="TOOL-07"),
    ],
)
def test_result_wire_identities(status, certainty):
    result = ToolResult(
        call_id="call",
        execution_id="execution",
        intent_ref="intent",
        run_id="run",
        status=status,
        certainty=certainty,
        duration_seconds=1,
    )
    assert ToolResult.from_json(result.model_dump_json()) == result
    assert len({result.call_id, result.execution_id, result.intent_ref}) == 3
    assert result.settled == (status is ToolStatus.SUCCESS)


@pytest.mark.parametrize(
    ("status", "certainty", "external"),
    [
        (ToolStatus.UNKNOWN, EffectCertainty.NONE, None),
        (ToolStatus.FAILED, EffectCertainty.UNKNOWN, None),
        (ToolStatus.DENIED, EffectCertainty.CONFIRMED, None),
        (ToolStatus.TIMEOUT, EffectCertainty.UNKNOWN, "reference"),
    ],
)
def test_reject_conflicting_result_outcomes(status, certainty, external):
    with pytest.raises(ValidationError):
        ToolResult(
            call_id="call",
            run_id="run",
            execution_id="attempt",
            duration_seconds=0,
            status=status,
            certainty=certainty,
            external_transaction_id=external,
        )


def test_TOOL_08_and_ARCH_04_dispatcher_replaced(context, call):
    class FixtureDispatcher:
        def __init__(self, label):
            self.label = label

        async def dispatch(self, call, context):
            context.validate_call(call)
            return ToolResult(
                call_id=call.call_id,
                execution_id=self.label,
                run_id=context.run.run_id,
                status=ToolStatus.SUCCESS,
                certainty=EffectCertainty.NONE,
                duration_seconds=0,
                content={"actor": context.actor_ref},
            )

    trusted = ToolExecutionContext(
        actor_ref="actor",
        tenant_ref="tenant",
        run=context,
        call_id="call",
        cancellation=CancellationContext(token_ref="token"),
    )
    untrusted = call.evolve(arguments={"actor_ref": "forged", "tenant_ref": "forged"})
    first: contracts.ToolDispatcher = FixtureDispatcher("first")
    second: contracts.ToolDispatcher = FixtureDispatcher("second")
    assert bootstrap(dispatcher=first).dispatcher is first
    result = asyncio.run(second.dispatch(untrusted, trusted))
    assert result.content["actor"] == "actor"
    assert result.execution_id == "second"
    with pytest.raises(NexusError, match="TOOL_CONTEXT_MISMATCH"):
        trusted.validate_call(call.evolve(call_id="unrelated"))
    with pytest.raises(NexusError, match="TOOL_CONTEXT_MISMATCH"):
        trusted.validate_call(call.evolve(intent_ref="untrusted-intent"))


def test_model_request_response(make_message, definition, context):
    request = ModelRequest(
        model_id="fixture",
        messages=(make_message(Role.USER, 0),),
        context=context,
        tools=(definition,),
        tool_choice=ToolChoice.REQUIRED,
        max_output_tokens=10,
        timeout_seconds=1,
        request_id="request",
    )
    assert ModelRequest.from_json(request.model_dump_json()) == request
    with pytest.raises(ValidationError, match="REQUEST_TOOL_CHOICE"):
        request.evolve(tools=())
    with pytest.raises(ValidationError, match="REQUEST_TOOL_CHOICE"):
        request.evolve(tools=(definition, definition))
    with pytest.raises(ValidationError, match="REQUEST_SESSION_MISMATCH"):
        request.evolve(context=context.evolve(session_id="elsewhere"))
    message = make_message(Role.ASSISTANT, 1, reason=FinishReason.STOP)
    response = ModelResponse(
        message=message,
        finish_reason=FinishReason.STOP,
        model_id=request.model_id,
        duration_seconds=1e-3,
    )
    assert ModelResponse.from_json(response.model_dump_json()) == response
    assert response.usage.availability is Availability.UNKNOWN
    with pytest.raises(ValidationError, match="RESPONSE_FINISH_MISMATCH"):
        response.evolve(finish_reason=FinishReason.ERROR)


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"cached_input_tokens": 11}, "INVALID_CACHED_USAGE"),
        ({"total_tokens": 100}, "INVALID_TOTAL_USAGE"),
        ({"output_tokens": None}, "INCOMPLETE_USAGE"),
        ({"availability": Availability.UNKNOWN}, "UNKNOWN_USAGE_TOTAL"),
        ({"cost_microusd": 10}, "MISSING_COST_PROVENANCE"),
    ],
)
def test_invalid_usage(patch, code):
    values = dict(
        availability=Availability.KNOWN,
        input_tokens=10,
        output_tokens=2,
        cached_input_tokens=1,
        total_tokens=12,
    )
    values.update(patch)
    with pytest.raises(ValidationError, match=code):
        TokenUsage(**values)
