"""Validated configuration with defaults, environment, then explicit overrides."""

import os
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .core.budget import BudgetLimit
from .core.errors import ErrorCategory, fail
from .core.wire import Identifier, PositiveCount, Seconds


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True, hide_input_in_errors=True)
    environment: Literal["development", "test"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    model_provider: Identifier = "scripted"
    model_id: Identifier = "foundation-fixture"
    model_timeout_seconds: Seconds = 30
    max_output_tokens: PositiveCount = 4096
    runtime_name: Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)] = (
        "foundation"
    )
    budget: BudgetLimit = Field(default_factory=BudgetLimit)


_BUDGET_FIELDS = tuple(name for name in BudgetLimit.model_fields if name != "schema_version")
_FIELDS = tuple(name for name in Settings.model_fields if name != "budget")
_SETTINGS_NUMBERS = {"model_timeout_seconds": float, "max_output_tokens": int}


def load_settings(
    *, environ: Mapping[str, str] | None = None, explicit: Mapping[str, object] | None = None
) -> Settings:
    environment = os.environ if environ is None else environ
    values: dict[str, object] = {}
    supplied = dict(explicit or {})
    budget_overrides = supplied.pop("budget", {})
    if not isinstance(budget_overrides, Mapping):
        raise fail(ErrorCategory.CONFIGURATION, "INVALID_BUDGET_CONFIG")
    budget: dict[str, object] = {}
    try:
        for name in _FIELDS:
            raw = environment.get(f"NEXUS_{name.upper()}")
            if raw is not None and name not in supplied:
                convert = _SETTINGS_NUMBERS.get(name)
                values[name] = raw if convert is None else convert(raw)
        for name in _BUDGET_FIELDS:
            key = f"NEXUS_BUDGET_{name.upper()}"
            if key in environment and name not in budget_overrides:
                budget[name] = (float if name == "automatic_seconds" else int)(environment[key])
        budget.update(budget_overrides)
        values.update(supplied)
        values["budget"] = BudgetLimit.model_validate(budget)
        return Settings.model_validate(values)
    except (ValueError, TypeError):
        raise fail(ErrorCategory.CONFIGURATION, "INVALID_NEXUS_CONFIG") from None
