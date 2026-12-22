"""Explicit provider selection, DeepSeek preset, and opt-in environment/.env compatibility."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from os import environ as process_environment
from pathlib import Path
from typing import Literal

from pydantic import SecretStr

from .errors import GatewayError
from .gateway import Capabilities, ModelGateway, ModelRouter, ProviderRegistry, RetryPolicy, Support
from .protocol import Dialect
from .providers import HTTPProvider, HTTPProviderOptions
from .telemetry import Observer
from .transport import HttpTransport
from .usage import Rates

type ProviderSelection = Literal["anthropic", "chat", "deepseek"]

DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEEPSEEK_DEFAULT_MODEL = "deepseek-chat"
DEEPSEEK_CHAT_RATES = Rates(
    version="deepseek-chat-v3-usd",
    input=Decimal("0.27"),
    output=Decimal("1.10"),
    cache_read=Decimal("0.07"),
    cache_write=Decimal("0.00"),
    source="deepseek-api-standard",
)


@dataclass(frozen=True, slots=True)
class ProviderSettings:
    options: HTTPProviderOptions
    capabilities: Capabilities
    alias: str = "live-model"
    rates: Mapping[str, Rates] | None = None


def parse_dotenv(dotenv_path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from a local .env file without external dependencies."""
    if not dotenv_path.is_file():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in dotenv_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, _, val = line.partition("=")
        k = key.strip()
        v = val.strip()
        if len(v) >= 2 and ((v[0] == v[-1] == '"') or (v[0] == v[-1] == "'")):
            v = v[1:-1]
        if k:
            parsed[k] = v
    return parsed


def resolve_environ(
    environ: Mapping[str, str] | None = None,
    *,
    dotenv_path: Path | None = None,
) -> dict[str, str]:
    """Merge local .env defaults with explicit/process environment variables (env wins if non-empty)."""
    merged: dict[str, str] = {}
    if dotenv_path is not None:
        merged.update(parse_dotenv(dotenv_path))
    source = process_environment if environ is None else environ
    for k, v in source.items():
        if v != "" or k not in merged:
            merged[k] = v
    return merged


def detect_live_selection(environ: Mapping[str, str]) -> ProviderSelection | None:
    """Auto-detect active live LLM provider from environment/.env, returning None when offline."""
    explicit = (environ.get("NEXUS_MODEL_PROVIDER") or "").strip().lower()
    if explicit == "offline":
        return None
    if explicit in {"deepseek", "anthropic", "chat"}:
        if explicit == "deepseek" and (
            environ.get("DEEPSEEK_API_KEY", "").strip()
            or environ.get("NEXUS_MODEL_API_KEY", "").strip()
        ):
            return "deepseek"
        if explicit == "anthropic" and (
            environ.get("ANTHROPIC_API_KEY", "").strip()
            or environ.get("ANTHROPIC_AUTH_TOKEN", "").strip()
            or environ.get("NEXUS_MODEL_API_KEY", "").strip()
        ):
            return "anthropic"
        if explicit == "chat" and (
            environ.get("OPENAI_API_KEY", "").strip()
            or environ.get("NEXUS_MODEL_API_KEY", "").strip()
        ):
            return "chat"
        return None
    if environ.get("DEEPSEEK_API_KEY", "").strip():
        return "deepseek"
    if environ.get("ANTHROPIC_API_KEY", "").strip() or environ.get("ANTHROPIC_AUTH_TOKEN", "").strip():
        return "anthropic"
    if environ.get("OPENAI_API_KEY", "").strip():
        return "chat"
    return None


def load_provider(
    selection: ProviderSelection,
    *,
    environ: Mapping[str, str] | None = None,
    dotenv_path: Path | None = None,
) -> ProviderSettings:
    env = resolve_environ(environ, dotenv_path=dotenv_path)
    alias = "live-model"

    if selection == "deepseek":
        dialect: Dialect = "chat"
        model = (
            env.get("DEEPSEEK_MODEL", "").strip()
            or env.get("NEXUS_MODEL_NATIVE_ID", "").strip()
            or DEEPSEEK_DEFAULT_MODEL
        )
        base = (
            env.get("DEEPSEEK_BASE_URL", "").strip()
            or env.get("NEXUS_MODEL_BASE_URL", "").strip()
            or DEEPSEEK_DEFAULT_BASE_URL
        )
        if base.rstrip("/") == "https://api.deepseek.com":
            base = DEEPSEEK_DEFAULT_BASE_URL
        key = env.get("DEEPSEEK_API_KEY", "").strip() or env.get("NEXUS_MODEL_API_KEY", "").strip()
        if not key:
            raise GatewayError("LIVE_CONFIGURATION_MISSING", stage="configuration")
        max_out = int(env.get("DEEPSEEK_MAX_OUTPUT_TOKENS", "1024") or "1024")
        return ProviderSettings(
            HTTPProviderOptions(
                "deepseek",
                dialect,
                base,
                {alias: model},
                SecretStr(key),
                auth="bearer",
                max_token_field="max_tokens",
                stream_usage=env.get("NEXUS_CHAT_STREAM_USAGE", "1") != "0",
                cache_system=False,
            ),
            Capabilities(
                protocol=dialect,
                streaming=Support.SUPPORTED,
                tools=Support.SUPPORTED,
                prompt_cache=Support.SUPPORTED,
                max_output_tokens=max_out,
                evidence="DeepSeek OpenAI-compatible Chat Completions endpoint",
            ),
            alias=alias,
            rates={alias: DEEPSEEK_CHAT_RATES},
        )

    dialect = selection
    opt_model = env.get("NEXUS_MODEL_NATIVE_ID") or env.get(
        "ANTHROPIC_MODEL" if dialect == "anthropic" else "OPENAI_MODEL"
    )
    if dialect == "anthropic":
        opt_base = (
            env.get("NEXUS_MODEL_BASE_URL")
            or env.get("ANTHROPIC_BASE_URL")
            or "https://api.anthropic.com"
        )
        opt_key = env.get("NEXUS_MODEL_API_KEY") or env.get("ANTHROPIC_API_KEY")
        bearer = env.get("ANTHROPIC_AUTH_TOKEN") if not opt_key else None
        auth: Literal["bearer", "api_key"] = "bearer" if bearer else "api_key"
        opt_key = opt_key or bearer
        if not opt_base.rstrip("/").endswith("/v1"):
            opt_base = opt_base.rstrip("/") + "/v1"
    else:
        opt_base = (
            env.get("NEXUS_MODEL_BASE_URL")
            or env.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        )
        opt_key = env.get("NEXUS_MODEL_API_KEY") or env.get("OPENAI_API_KEY")
        auth = "bearer"
    if not opt_model or not opt_key:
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
            dialect,
            dialect,
            opt_base,
            {alias: opt_model},
            SecretStr(opt_key),
            auth=auth,
            max_token_field="max_tokens"
            if max_token_parameter == "max_tokens"
            else "max_completion_tokens",
            stream_usage=env.get("NEXUS_CHAT_STREAM_USAGE") == "1",
            cache_system=dialect == "anthropic"
            and env.get("NEXUS_ANTHROPIC_CACHE_SYSTEM") == "1",
        ),
        Capabilities(
            protocol=dialect,
            streaming=Support.SUPPORTED,
            tools=tool_capability,
            prompt_cache=Support.SUPPORTED
            if env.get("NEXUS_ANTHROPIC_CACHE_SYSTEM") == "1" and dialect == "anthropic"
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
    effective_rates = rates if rates is not None else settings.rates
    registry = ProviderRegistry()
    registry.register(
        settings.options.provider_id,
        HTTPProvider(settings.options, transport, rates=effective_rates),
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
