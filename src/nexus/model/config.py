"""Explicit provider selection and opt-in environment compatibility."""

from collections.abc import Mapping
from dataclasses import dataclass
from os import environ as process_environment
from typing import Literal

from pydantic import SecretStr

from .errors import GatewayError
from .gateway import Capabilities, ModelGateway, ModelRouter, ProviderRegistry, RetryPolicy, Support
from .protocol import Dialect
from .providers import HTTPProvider, HTTPProviderOptions
from .telemetry import Observer
from .transport import HttpTransport
from .usage import Rates


@dataclass(frozen=True, slots=True)
class ProviderSettings:
    options: HTTPProviderOptions
    capabilities: Capabilities
    alias: str = "live-model"


def load_provider(
    selection: Dialect,
    *,
    environ: Mapping[str, str] | None = None,
) -> ProviderSettings:
    env = process_environment if environ is None else environ
    alias = "live-model"
    model = env.get("NEXUS_MODEL_NATIVE_ID") or env.get(
        "ANTHROPIC_MODEL" if selection == "anthropic" else "OPENAI_MODEL"
    )
    if selection == "anthropic":
        base = (
            env.get("NEXUS_MODEL_BASE_URL")
            or env.get("ANTHROPIC_BASE_URL")
            or "https://api.anthropic.com"
        )
        key = env.get("NEXUS_MODEL_API_KEY") or env.get("ANTHROPIC_API_KEY")
        bearer = env.get("ANTHROPIC_AUTH_TOKEN") if not key else None
        auth: Literal["bearer", "api_key"] = "bearer" if bearer else "api_key"
        key = key or bearer
        if not base.rstrip("/").endswith("/v1"):
            base = base.rstrip("/") + "/v1"
    else:
        base = (
            env.get("NEXUS_MODEL_BASE_URL")
            or env.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        )
        key = env.get("NEXUS_MODEL_API_KEY") or env.get("OPENAI_API_KEY")
        auth = "bearer"
    if not model or not key:
        raise GatewayError("LIVE_CONFIGURATION_MISSING", stage="configuration")
    max_token_parameter = env.get("NEXUS_CHAT_MAX_TOKEN_FIELD", "max_completion_tokens")
    if max_token_parameter not in {"max_completion_tokens", "max_tokens"}:
        raise GatewayError("INVALID_MAX_TOKEN_FIELD", stage="configuration")
    tool_support = env.get("NEXUS_MODEL_TOOLS", "supported")
    try:
        tool_capability = Support(tool_support)
    except ValueError:
        raise GatewayError("INVALID_TOOL_CAPABILITY", stage="configuration") from None
    return ProviderSettings(
        HTTPProviderOptions(
            selection,
            selection,
            base,
            {alias: model},
            SecretStr(key),
            auth=auth,
            max_token_field="max_tokens"
            if max_token_parameter == "max_tokens"
            else "max_completion_tokens",
            stream_usage=env.get("NEXUS_CHAT_STREAM_USAGE") == "1",
            cache_system=selection == "anthropic"
            and env.get("NEXUS_ANTHROPIC_CACHE_SYSTEM") == "1",
        ),
        Capabilities(
            protocol=selection,
            streaming=Support.SUPPORTED,
            tools=tool_capability,
            prompt_cache=Support.SUPPORTED
            if env.get("NEXUS_ANTHROPIC_CACHE_SYSTEM") == "1" and selection == "anthropic"
            else Support.UNKNOWN,
            max_output_tokens=192,
            evidence="explicit smoke profile; requires live verification",
        ),
        alias=alias,
    )


def compose_gateway(
    settings: ProviderSettings,
    transport: HttpTransport,
    *,
    observer: Observer | None = None,
    retry: RetryPolicy | None = None,
    rates: Mapping[str, Rates] | None = None,
) -> ModelGateway:
    registry = ProviderRegistry()
    registry.register(
        settings.options.provider_id,
        HTTPProvider(settings.options, transport, rates=rates),
        {
            settings.alias: settings.capabilities,
        },
    )
    return ModelGateway(
        ModelRouter(registry),
        limits=transport.limits,
        retries=retry or RetryPolicy(),
        observer=observer,
    )
