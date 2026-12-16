"""Bounded Draft 2020-12 validation at a trusted registration boundary."""

import json
from dataclasses import dataclass
from hashlib import sha256

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from nexus.core.errors import ErrorCategory
from nexus.core.tools import ToolStatus
from nexus.core.wire import JsonValue

from .types import ToolFault


def encode(value: JsonValue) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


@dataclass(frozen=True, slots=True)
class ShapeLimits:
    max_bytes: int = 16_384
    max_depth: int = 12
    max_nodes: int = 2048
    max_items: int = 256
    max_string: int = 10_000

    def inspect(self, value: JsonValue, *, schema: bool = False) -> bytes:
        pending: list[tuple[JsonValue, int, bool]] = [(value, 0, schema)]
        seen = 0
        char_count = 0
        while pending:
            item, depth, schema_position = pending.pop()
            seen += 1
            if depth > self.max_depth or seen > self.max_nodes:
                raise ToolFault("TOOL_JSON_COMPLEXITY", ToolStatus.INVALID_ARGUMENTS)
            if isinstance(item, dict):
                if len(item) > self.max_items:
                    raise ToolFault("TOOL_JSON_ITEMS", ToolStatus.INVALID_ARGUMENTS)
                for key, child in item.items():
                    char_count += len(key)
                    if schema_position and key in {
                        "$ref",
                        "$dynamicRef",
                        "$recursiveRef",
                        "pattern",
                        "patternProperties",
                        "format",
                        "contentSchema",
                        "contentEncoding",
                        "$vocabulary",
                    }:
                        raise ToolFault("TOOL_SCHEMA_KEYWORD", ToolStatus.INVALID_ARGUMENTS)
                    if (
                        schema_position
                        and key == "$schema"
                        and child != "https://json-schema.org/draft/2020-12/schema"
                    ):
                        raise ToolFault("TOOL_SCHEMA_DRAFT", ToolStatus.INVALID_ARGUMENTS)
                    if (
                        schema_position
                        and key in {"properties", "dependentSchemas", "$defs"}
                        and isinstance(child, dict)
                    ):
                        pending.extend((entry, depth + 2, True) for entry in child.values())
                    else:
                        pending.append(
                            (
                                child,
                                depth + 1,
                                schema_position
                                and key
                                not in {
                                    "const",
                                    "enum",
                                    "default",
                                    "examples",
                                    "dependentRequired",
                                },
                            )
                        )
            elif isinstance(item, list):
                if len(item) > self.max_items:
                    raise ToolFault("TOOL_JSON_ITEMS", ToolStatus.INVALID_ARGUMENTS)
                pending.extend((entry, depth + 1, schema_position) for entry in item)
            elif isinstance(item, str):
                char_count += len(item)
                if len(item) > self.max_string:
                    raise ToolFault("TOOL_JSON_STRING_LIMIT", ToolStatus.INVALID_ARGUMENTS)
            if char_count > self.max_bytes:
                raise ToolFault("TOOL_JSON_SIZE_LIMIT", ToolStatus.INVALID_ARGUMENTS)
        try:
            wire = encode(value)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            raise ToolFault("TOOL_JSON_INVALID", ToolStatus.INVALID_ARGUMENTS) from None
        if len(wire) > self.max_bytes:
            raise ToolFault("TOOL_JSON_SIZE_LIMIT", ToolStatus.INVALID_ARGUMENTS)
        return wire


class Schema:
    def __init__(self, definition: dict[str, JsonValue], limits: ShapeLimits) -> None:
        limits.inspect(definition, schema=True)
        try:
            Draft202012Validator.check_schema(definition)
        except SchemaError:
            raise ToolFault("TOOL_SCHEMA_INVALID", ToolStatus.INVALID_ARGUMENTS) from None
        self.validator = Draft202012Validator(definition)

    def validate(self, value: JsonValue, *, output: bool = False) -> None:
        try:
            self.validator.validate(value)
        except ValidationError:
            raise ToolFault(
                "TOOL_OUTPUT_SCHEMA" if output else "TOOL_INPUT_SCHEMA",
                ToolStatus.FAILED if output else ToolStatus.INVALID_ARGUMENTS,
                category=ErrorCategory.VALIDATION,
            ) from None


def fingerprint(value: JsonValue) -> str:
    return sha256(encode(value)).hexdigest()
