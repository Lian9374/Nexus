"""Nexus Hook Engine: lifecycle events, registry, dispatcher, built-ins, and tool middleware."""

from .builtins import DANGEROUS_TOOL_NAMES, BuiltinHookStore, install_builtin_hooks
from .engine import MAX_HOOK_RECURSION_DEPTH, HookDispatcher, HookRegistry, HookSecurityError
from .middleware import HookMiddleware
from .models import (
    HookContext,
    HookDecision,
    HookDefinition,
    HookDispatchSummary,
    HookEventType,
    HookFailurePolicy,
    HookHandler,
    HookMetrics,
    HookResult,
    HookTrustTier,
    sanitize_hook_payload,
)

__all__ = [
    "DANGEROUS_TOOL_NAMES",
    "MAX_HOOK_RECURSION_DEPTH",
    "BuiltinHookStore",
    "HookContext",
    "HookDecision",
    "HookDefinition",
    "HookDispatchSummary",
    "HookDispatcher",
    "HookEventType",
    "HookFailurePolicy",
    "HookHandler",
    "HookMetrics",
    "HookMiddleware",
    "HookRegistry",
    "HookResult",
    "HookSecurityError",
    "HookTrustTier",
    "install_builtin_hooks",
    "sanitize_hook_payload",
]
