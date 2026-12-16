"""Cumulative token normalization and decimal cost calculation."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from nexus.core.model import Availability, TokenUsage
from nexus.core.wire import JsonValue

from .errors import GatewayError


@dataclass(frozen=True, slots=True)
class Rates:
    version: str
    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write: Decimal
    currency: str = "USD"
    effective_date: date | None = None
    source: str = "configured"

    def __post_init__(self) -> None:
        if self.currency != "USD" or not self.version or not self.source:
            raise ValueError("Pricing requires a versioned USD rate and source")
        if any(
            not rate.is_finite() or rate < 0
            for rate in (
                self.input,
                self.output,
                self.cache_read,
                self.cache_write,
            )
        ):
            raise ValueError("Rates must be finite and nonnegative")


def _count(data: Mapping[str, JsonValue], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise GatewayError("INVALID_PROVIDER_USAGE")
    return value


def usage(
    raw: Mapping[str, JsonValue],
    *,
    anthropic: bool,
    rates: Rates | None,
) -> TokenUsage:
    read: int | None
    if anthropic:
        uncached = _count(raw, "input_tokens")
        read = _count(raw, "cache_read_input_tokens") or 0
        written = _count(raw, "cache_creation_input_tokens") or 0
        output = _count(raw, "output_tokens")
        input_total = None if uncached is None else uncached + read + written
    else:
        input_total = _count(raw, "prompt_tokens")
        output = _count(raw, "completion_tokens")
        detail = raw.get("prompt_tokens_details")
        read = _count(detail, "cached_tokens") if isinstance(detail, dict) else None
        if read is None:
            read = _count(raw, "prompt_cache_hit_tokens")
        written = 0
        uncached = None if input_total is None or read is None else input_total - read
        if input_total is not None and output is not None:
            supplied = _count(raw, "total_tokens")
            if supplied is not None and supplied != input_total + output:
                raise GatewayError("INVALID_PROVIDER_USAGE")
    if uncached is not None and uncached < 0:
        raise GatewayError("INVALID_PROVIDER_USAGE")
    # P1.1 defines KNOWN as all counts known, including the cached subset.
    if input_total is None or output is None or read is None:
        return TokenUsage(input_tokens=input_total, output_tokens=output, cached_input_tokens=read)
    cost = None
    if rates is not None and uncached is not None:
        value = uncached * rates.input + output * rates.output + read * rates.cache_read
        value += written * rates.cache_write
        # USD per million tokens converts directly into integer micro-USD.
        cost = int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return TokenUsage(
        availability=Availability.KNOWN,
        input_tokens=input_total,
        output_tokens=output,
        cached_input_tokens=read,
        total_tokens=input_total + output,
        cost_microusd=cost,
        rate_version=rates.version if rates else None,
    )
