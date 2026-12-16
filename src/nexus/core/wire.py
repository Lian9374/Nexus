"""Common wire rules for immutable, versioned models."""

import json
from collections.abc import Mapping
from datetime import UTC
from types import MappingProxyType
from typing import Annotated, Literal, Self, TypeVar, cast

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    ValidationError,
    field_validator,
)
from pydantic import (
    JsonValue as JsonValue,
)

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
Count = Annotated[int, Field(ge=0)]
PositiveCount = Annotated[int, Field(gt=0)]
Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Duration = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Timestamp = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]

T = TypeVar("T", bound="WireModel")


def freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    if isinstance(value, float) and not (-float("inf") < value < float("inf")):
        raise ValueError("JSON numbers must be finite")
    return value


def thaw(value: object) -> JsonValue:
    if isinstance(value, Mapping):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw(item) for item in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError("Unsupported JSON value")


def freeze_object(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # The model field exposes Mapping; the serializer restores standard JSON containers.
    return cast(dict[str, JsonValue], freeze(value))


JsonObject = Annotated[
    dict[str, JsonValue],
    AfterValidator(freeze_object),
    PlainSerializer(thaw, return_type=JsonValue),
]


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Repeated JSON object member")
        result[key] = value
    return result


def parse_json(data: str | bytes) -> JsonValue:
    def reject_constant(value: str) -> None:
        raise ValueError("JSON constants must be finite")

    return cast(
        JsonValue, json.loads(data, object_pairs_hook=_unique_keys, parse_constant=reject_constant)
    )


class DecodeError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class WireModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        validate_default=True,
        revalidate_instances="never",
        hide_input_in_errors=True,
    )

    def evolve(self, **changes: object) -> Self:
        fields = self.model_dump(round_trip=True)
        fields.update(changes)
        return type(self).model_validate(fields)

    @classmethod
    def from_json(cls: type[T], data: str | bytes) -> T:
        try:
            parse_json(data)
            return cls.model_validate_json(data)
        except ValidationError as error:
            unsupported = any(
                item["loc"][-1:] == ("schema_version",)
                for item in error.errors(include_input=False)
            )
            raise DecodeError(
                "UNSUPPORTED_SCHEMA_VERSION" if unsupported else "INVALID_PROTOCOL_DATA"
            ) from None
        except (ValueError, RecursionError):
            raise DecodeError("INVALID_PROTOCOL_DATA") from None


class Versioned(WireModel):
    schema_version: Literal[1] = 1

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("Schema version must be an integer")
        return value


class TraceContext(WireModel):
    trace_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
    span_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]

    def model_post_init(self, context: object) -> None:
        if int(self.trace_id, 16) == 0 or int(self.span_id, 16) == 0:
            raise ValueError("Trace and span IDs cannot be zero")


class RunContext(WireModel):
    session_id: Identifier
    run_id: Identifier
    trace: TraceContext | None = None
