"""Unified dispatch. Effects, cancellation, and local deduplication stay explicit."""

import asyncio
import hashlib
import hmac
import json
import secrets
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from nexus.contracts import EventSink, PermissionDecision
from nexus.core.budget import BudgetLimit, BudgetUsage, assess_budget
from nexus.core.errors import ErrorCategory, RetryHint
from nexus.core.events import Event, EventType
from nexus.core.tools import (
    EffectCertainty,
    EffectClass,
    ToolCall,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from nexus.core.wire import JsonValue

from .journal import ExecutionRecord, Journal, timestamp
from .middleware import ExecutionFrame, Middleware, call_chain
from .permissions import PermissionEngine, RunGrant
from .registry import RegisteredTool, ToolRegistry, ToolSnapshot
from .results import Normalized, ResultNormalizer
from .scheduler import ToolScheduler
from .schema import encode
from .types import SyncTool, ToolFault, ToolOutcome


@dataclass
class ToolBudget:
    limit: BudgetLimit
    prior: BudgetUsage = field(default_factory=BudgetUsage)
    calls: int = 0
    attempts: int = 0
    started: float = field(default_factory=perf_counter)
    attempt_limit: int | None = None

    @property
    def remaining(self) -> float:
        return max(
            0.0,
            self.limit.automatic_seconds
            - self.prior.automatic_seconds
            - (perf_counter() - self.started),
        )

    def reserve(self) -> None:
        status = assess_budget(
            self.limit, self.prior.evolve(tool_calls=self.prior.tool_calls + self.calls)
        )
        if status.exhausted or self.remaining <= 0:
            raise ToolFault(
                "TOOL_BUDGET_EXHAUSTED", ToolStatus.DENIED, category=ErrorCategory.BUDGET
            )
        self.calls += 1

    def start_attempt(self) -> None:
        limit = self.attempt_limit if self.attempt_limit is not None else self.limit.tool_calls
        if self.attempts >= limit - self.prior.tool_calls or self.remaining <= 0:
            raise ToolFault(
                "TOOL_ATTEMPT_BUDGET_EXHAUSTED", ToolStatus.DENIED, category=ErrorCategory.BUDGET
            )
        self.attempts += 1


@dataclass
class RunWriteFence:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    blocked: bool = False
    unresolved_effects: set[str] = field(default_factory=set)

    def latch(self, effect_ref: str | None = None) -> None:
        self.blocked = True
        if effect_ref:
            self.unresolved_effects.add(effect_ref)

    def resolve(self, effect_ref: str) -> bool:
        if effect_ref not in self.unresolved_effects:
            return False
        self.unresolved_effects.discard(effect_ref)
        if not self.unresolved_effects:
            self.blocked = False
        return True


@dataclass
class RunBinding:
    grant: RunGrant
    snapshot: ToolSnapshot
    budget: ToolBudget
    cancellation_ref: str
    cancellation: asyncio.Event = field(default_factory=asyncio.Event)
    model_request_id: str | None = None
    write_fence: RunWriteFence | None = None
    intent_ref: str | None = None


@dataclass
class _Attempt:
    id: str
    number: int = 1
    started: float = field(default_factory=perf_counter)
    queue_seconds: float = 0
    invoked: bool = False
    stop: bool = False
    inline: Normalized | None = None
    frame: ExecutionFrame | None = None
    admitted: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class _Submission:
    signature: str
    result: ToolResult | None = None


class ToolDispatcher:
    def __init__(
        self,
        registry: ToolRegistry,
        permissions: PermissionEngine,
        scheduler: ToolScheduler,
        journal: Journal,
        *,
        middleware: tuple[Middleware, ...] = (),
        events: EventSink | None = None,
        normalizer: ResultNormalizer | None = None,
        capacity: int = 10_000,
    ) -> None:
        if capacity < 1:
            raise ValueError("Dedupe capacity must be positive")
        self.registry = registry
        self.permissions = permissions
        self.scheduler = scheduler
        self.journal = journal
        self.middleware = middleware
        self.events = events
        self.normalizer = normalizer or ResultNormalizer()
        self.capacity = capacity
        self._runs: dict[tuple[str, str, str], RunBinding] = {}
        self._submissions: dict[tuple[str, str, str, str], _Submission] = {}
        self._key = secrets.token_bytes(32)
        self.observer_failures = 0

    def bind(self, binding: RunBinding) -> None:
        ctx = binding.grant.context
        key = (binding.grant.tenant, ctx.session_id, ctx.run_id)
        old = self._runs.get(key)
        if old and (
            old.grant.actor != binding.grant.actor
            or old.cancellation is not binding.cancellation
            or old.cancellation_ref != binding.cancellation_ref
            or old.budget is not binding.budget
            or old.snapshot.reference != binding.snapshot.reference
            or old.write_fence is not binding.write_fence
            or old.intent_ref != binding.intent_ref
        ):
            raise ToolFault("TOOL_RUN_BINDING_CONFLICT", ToolStatus.DENIED)
        if old is None and len(self._runs) >= self.capacity:
            raise ToolFault("TOOL_RUN_CAPACITY", ToolStatus.DENIED)
        self._runs[key] = binding

    def current_binding(self, origin: RunBinding) -> RunBinding:
        """Return the current trusted grant without replacing a revocation."""
        grant = origin.grant
        context = grant.context
        current = self._runs.get((grant.tenant, context.session_id, context.run_id))
        if current is None or current.cancellation is not origin.cancellation:
            raise ToolFault("TOOL_RUN_BINDING_CONFLICT", ToolStatus.DENIED)
        return current

    @staticmethod
    def _key_for(context: ToolExecutionContext) -> tuple[str, str, str]:
        return context.tenant_ref, context.run.session_id, context.run.run_id

    def _binding(self, context: ToolExecutionContext) -> RunBinding:
        binding = self._runs.get(self._key_for(context))
        if (
            binding is None
            or binding.grant.actor != context.actor_ref
            or binding.grant.context != context.run
            or binding.cancellation_ref != context.cancellation.token_ref
        ):
            raise ToolFault(
                "TOOL_CONTEXT_UNTRUSTED", ToolStatus.DENIED, category=ErrorCategory.PERMISSION
            )
        return binding

    def _authorized(self, call: ToolCall, binding: RunBinding) -> RegisteredTool:
        entry = self.registry.get(call.name)
        decision = self.permissions.decide(entry, binding.grant)
        if decision is not PermissionDecision.ALLOW:
            raise ToolFault(
                "TOOL_APPROVAL_REQUIRED"
                if decision is PermissionDecision.REQUIRE_APPROVAL
                else "TOOL_PERMISSION_DENIED",
                ToolStatus.DENIED,
                category=ErrorCategory.PERMISSION,
            )
        return self.registry.resolve(call.name, binding.snapshot)

    def _fingerprint(self, value: JsonValue) -> str:
        return hmac.new(self._key, encode(value), hashlib.sha256).hexdigest()

    async def dispatch(self, call: ToolCall, context: ToolExecutionContext) -> ToolResult:
        attempt = _Attempt("exec-" + uuid4().hex)
        binding: RunBinding | None = None
        entry: RegisteredTool | None = None
        submission: _Submission | None = None
        digest = ""
        result: ToolResult | None = None
        try:
            binding = self._binding(context)
            try:
                context.validate_call(call)
            except ValueError:
                raise ToolFault(
                    "TOOL_INVALID_CALL_PROTOCOL", ToolStatus.INVALID_ARGUMENTS
                ) from None
            value = call.model_dump(mode="json")
            args = value["arguments"]
            if not isinstance(args, dict):
                raise ToolFault("TOOL_INPUT_OBJECT_REQUIRED", ToolStatus.INVALID_ARGUMENTS)
            self.registry.limits.inspect(args)
            digest = self._fingerprint(value)
            entry = self._authorized(call, binding)
            if entry.policy.trusted_intent_required and (
                binding.intent_ref is None or binding.intent_ref != context.intent_ref
            ):
                raise ToolFault("TRUSTED_INTENT_REQUIRED", ToolStatus.DENIED)
            self._ensure_active(binding, context)
            key = (*self._key_for(context), call.call_id)
            prior = self._submissions.get(key)
            if prior:
                if prior.signature != digest:
                    raise ToolFault("TOOL_CALL_ID_CONFLICT", ToolStatus.DENIED)
                if prior.result is None:
                    raise ToolFault("TOOL_CALL_IN_PROGRESS", ToolStatus.DENIED)
                return prior.result
            if len(self._submissions) >= self.capacity:
                raise ToolFault("TOOL_DEDUPE_CAPACITY", ToolStatus.DENIED)
            submission = _Submission(digest)
            self._submissions[key] = submission
            self._record(call, context, binding, entry, attempt, digest, "received")
            self._event(call, context, binding, attempt, EventType.TOOL_RECEIVED)
            entry.inputs.validate(args)
            self._event(call, context, binding, attempt, EventType.TOOL_VALIDATED)
            binding.budget.reserve()
            self._event(call, context, binding, attempt, EventType.TOOL_AUTHORIZED)
            while True:
                fence = binding.write_fence
                if fence is None or entry.definition.effect is EffectClass.READ_ONLY:
                    result = await self._execute(
                        call, context, binding, entry, args, attempt, digest
                    )
                else:
                    async with fence.lock:
                        if fence.blocked:
                            raise ToolFault("TOOL_UNRESOLVED_WRITE", ToolStatus.DENIED)
                        result = await self._execute(
                            call, context, binding, entry, args, attempt, digest
                        )
                        if result.certainty is EffectCertainty.UNKNOWN:
                            fence.latch(result.evidence_ref)
                if (
                    entry.definition.effect is not EffectClass.READ_ONLY
                    or result.retry is not RetryHint.POSSIBLE
                    or attempt.number >= entry.policy.attempts
                    or result.status not in {ToolStatus.FAILED, ToolStatus.TIMEOUT}
                    or self._remaining(binding, context) <= entry.policy.retry_delay
                    or not await self._wait_retry(binding, entry.policy.retry_delay)
                ):
                    break
                attempt = _Attempt("exec-" + uuid4().hex, number=attempt.number + 1)
        except ToolFault as fault:
            result = self._failure(call, context, entry, attempt, fault)
            result = self._finish(call, context, binding, entry, attempt, digest, result)
        except asyncio.CancelledError:
            result = self._finish(
                call,
                context,
                binding,
                entry,
                attempt,
                digest,
                self._failure(call, context, entry, attempt, self._cancel()),
            )
        except Exception:
            result = self._finish(
                call,
                context,
                binding,
                entry,
                attempt,
                digest,
                self._failure(call, context, entry, attempt, ToolFault("TOOL_PIPELINE_FAILED")),
            )
        finally:
            if submission is not None:
                # A terminal record, including an unknown effect, prevents replay.
                submission.result = result or self._failure(
                    call, context, entry, attempt, ToolFault("TOOL_TERMINAL_RECORD_MISSING")
                )
        assert result is not None
        return result

    @staticmethod
    def _remaining(binding: RunBinding, context: ToolExecutionContext) -> float:
        remaining = binding.budget.remaining
        if context.cancellation.deadline is not None:
            remaining = min(
                remaining, (context.cancellation.deadline - datetime.now(UTC)).total_seconds()
            )
        return remaining

    async def _wait_retry(self, binding: RunBinding, delay: float) -> bool:
        if binding.cancellation.is_set():
            return False
        try:
            async with asyncio.timeout(delay):
                await binding.cancellation.wait()
        except TimeoutError:
            return True
        return False

    @staticmethod
    def _cancel() -> ToolFault:
        return ToolFault(
            "TOOL_CANCELLED", ToolStatus.CANCELLED, category=ErrorCategory.CANCELLATION
        )

    def _ensure_active(self, binding: RunBinding, context: ToolExecutionContext) -> None:
        if binding.cancellation.is_set():
            raise self._cancel()
        if self._remaining(binding, context) <= 0:
            raise ToolFault(
                "TOOL_OVERALL_TIMEOUT", ToolStatus.TIMEOUT, category=ErrorCategory.TIMEOUT
            )

    async def _execute(
        self,
        call: ToolCall,
        context: ToolExecutionContext,
        binding: RunBinding,
        entry: RegisteredTool,
        args: dict[str, JsonValue],
        attempt: _Attempt,
        digest: str,
    ) -> ToolResult:
        try:
            self._ensure_active(binding, context)
            self._record(call, context, binding, entry, attempt, digest, "queued")
        except ToolFault as preparation_error:
            return self._finish(
                call,
                context,
                binding,
                entry,
                attempt,
                digest,
                self._failure(call, context, entry, attempt, preparation_error),
            )
        self._event(call, context, binding, attempt, EventType.TOOL_QUEUED)
        task = asyncio.create_task(
            self._scheduled(call, context, binding, entry, args, attempt, digest)
        )
        watcher = asyncio.create_task(binding.cancellation.wait())
        admitted = asyncio.create_task(attempt.admitted.wait())
        try:
            done, _ = await asyncio.wait(
                (task, watcher, admitted),
                timeout=self._remaining(binding, context),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if admitted in done and task not in done and watcher not in done:
                done, _ = await asyncio.wait(
                    (task, watcher),
                    timeout=min(
                        entry.definition.timeout_seconds, self._remaining(binding, context)
                    ),
                    return_when=asyncio.FIRST_COMPLETED,
                )
            if watcher in done or binding.cancellation.is_set():
                raise self._cancel()
            if task not in done:
                raise ToolFault(
                    "TOOL_EXECUTION_TIMEOUT"
                    if attempt.admitted.is_set()
                    else "TOOL_OVERALL_TIMEOUT",
                    ToolStatus.TIMEOUT,
                    category=ErrorCategory.TIMEOUT,
                    retry=attempt.invoked,
                )
            outcome = task.result()
            result = self._success(call, context, entry, attempt, outcome)
        except (ToolFault, asyncio.CancelledError) as error:
            fault = error if isinstance(error, ToolFault) else self._cancel()
            attempt.stop = True
            if not task.done():
                if not (attempt.invoked and isinstance(entry.implementation, SyncTool)):
                    task.cancel()
                self.scheduler.detach(task)
                # Yield once so cooperative async tools and queue waiters can release promptly.
                await asyncio.sleep(0)
            elif not task.cancelled():
                task.exception()
            result = self._failure(call, context, entry, attempt, fault)
            await self._notify(attempt, fault)
        except Exception:
            fault = ToolFault("TOOL_EXECUTION_ERROR")
            result = self._failure(call, context, entry, attempt, fault)
            await self._notify(attempt, fault)
        finally:
            watcher.cancel()
            admitted.cancel()
            for waiter in (watcher, admitted):
                with suppress(asyncio.CancelledError):
                    await waiter
        return self._finish(call, context, binding, entry, attempt, digest, result)

    async def _scheduled(
        self,
        call: ToolCall,
        context: ToolExecutionContext,
        binding: RunBinding,
        entry: RegisteredTool,
        args: dict[str, JsonValue],
        attempt: _Attempt,
        digest: str,
    ) -> ToolOutcome:
        serial = entry.definition.effect is not EffectClass.READ_ONLY or entry.policy.serial_read
        async with self.scheduler.slot(
            serial=serial, wait=min(entry.policy.queue_timeout, self._remaining(binding, context))
        ) as waited:
            attempt.queue_seconds = waited
            attempt.admitted.set()
            frame = ExecutionFrame(
                entry.definition.name,
                entry.definition.tool_version,
                attempt.id,
                dict(args),
                context,
            )
            attempt.frame = frame
            for hook in self.middleware:
                changed = await hook.before(frame)
                if changed is not None:
                    frame = ExecutionFrame(
                        frame.tool, frame.version, frame.execution_id, changed, context
                    )
                    attempt.frame = frame

            async def invoke() -> ToolOutcome:
                self._ensure_active(binding, context)
                if attempt.stop:
                    raise self._cancel()
                current = self._binding(context)
                if self._authorized(call, current) is not entry:
                    raise ToolFault("TOOL_SNAPSHOT_STALE", ToolStatus.DENIED)
                self.registry.limits.inspect(frame.arguments)
                entry.inputs.validate(frame.arguments)
                # Isolate execution arguments from any later middleware mutation.
                arguments = json.loads(encode(frame.arguments))
                binding.budget.start_attempt()
                self._record(
                    call, context, current, entry, attempt, self._fingerprint(arguments), "starting"
                )
                attempt.invoked = True
                self._event(call, context, current, attempt, EventType.TOOL_STARTED)
                return await entry.implementation.execute(
                    arguments, context.evolve(execution_ref=attempt.id)
                )

            outcome = await call_chain(self.middleware, frame, invoke)
            if attempt.stop or binding.cancellation.is_set():
                raise self._cancel()
            for hook in reversed(self.middleware):
                try:
                    await hook.after(frame, outcome)
                except Exception:
                    raise ToolFault("TOOL_POST_EXECUTION_HOOK_FAILED") from None
            return outcome

    def _success(
        self,
        call: ToolCall,
        context: ToolExecutionContext,
        entry: RegisteredTool,
        attempt: _Attempt,
        outcome: ToolOutcome,
    ) -> ToolResult:
        # Inspect size/depth before output schema evaluation.
        try:
            self.normalizer.limits.inspect(outcome.content)
        except ToolFault:
            raise ToolFault("TOOL_RESULT_LIMIT") from None
        if entry.outputs is not None:
            entry.outputs.validate(outcome.content, output=True)
        attempt.inline = self.normalizer.normalize(
            outcome.content,
            tenant=context.tenant_ref,
            session=context.run.session_id,
            actor=context.actor_ref,
        )
        certainty = outcome.certainty
        if entry.definition.effect is not EffectClass.READ_ONLY and not outcome.evidence_ref:
            certainty = EffectCertainty.UNKNOWN
        if certainty is EffectCertainty.UNKNOWN:
            failed = self._failure(
                call,
                context,
                entry,
                attempt,
                ToolFault("TOOL_EFFECT_UNVERIFIED", ToolStatus.UNKNOWN),
            )
            if outcome.evidence_ref is not None and failed.certainty is EffectCertainty.UNKNOWN:
                return failed.evolve(
                    evidence_ref=outcome.evidence_ref, content=attempt.inline.content
                )
            return failed
        return ToolResult(
            call_id=call.call_id,
            run_id=context.run.run_id,
            execution_id=attempt.id,
            tool_name=call.name,
            tool_version=entry.definition.tool_version,
            status=ToolStatus.SUCCESS,
            content=attempt.inline.content,
            certainty=certainty,
            duration_seconds=perf_counter() - attempt.started,
            evidence_ref=outcome.evidence_ref,
            external_transaction_id=outcome.external_transaction_id,
            intent_ref=context.intent_ref,
            retry=RetryHint.NEVER,
        )

    @staticmethod
    def _failure(
        call: ToolCall,
        context: ToolExecutionContext,
        entry: RegisteredTool | None,
        attempt: _Attempt,
        fault: ToolFault,
    ) -> ToolResult:
        unknown = bool(
            attempt.invoked and entry and entry.definition.effect is not EffectClass.READ_ONLY
        )
        status = fault.status
        if unknown and status not in {ToolStatus.TIMEOUT, ToolStatus.CANCELLED}:
            status = ToolStatus.UNKNOWN
        if not unknown and status is ToolStatus.UNKNOWN:
            status = ToolStatus.FAILED
        return ToolResult(
            call_id=call.call_id,
            run_id=context.run.run_id,
            execution_id=attempt.id,
            tool_name=call.name,
            tool_version=entry.definition.tool_version if entry else None,
            status=status,
            certainty=EffectCertainty.UNKNOWN if unknown else EffectCertainty.NONE,
            retry=fault.info.retry if not unknown else RetryHint.NEVER,
            error=fault.info.evolve(context=context.run),
            duration_seconds=perf_counter() - attempt.started,
            intent_ref=context.intent_ref,
        )

    async def _notify(self, attempt: _Attempt, fault: ToolFault) -> None:
        if attempt.frame is None:
            return
        for hook in reversed(self.middleware):
            try:
                async with asyncio.timeout(0.05):
                    if fault.status is ToolStatus.CANCELLED:
                        await hook.cancelled(attempt.frame)
                    else:
                        await hook.error(attempt.frame, fault.info.code)
            except Exception:
                self.observer_failures += 1

    def _finish(
        self,
        call: ToolCall,
        context: ToolExecutionContext,
        binding: RunBinding | None,
        entry: RegisteredTool | None,
        attempt: _Attempt,
        digest: str,
        result: ToolResult,
    ) -> ToolResult:
        try:
            self._record(
                call, context, binding, entry, attempt, digest, result.status.value, result
            )
        except ToolFault:
            if attempt.invoked:
                result = self._failure(
                    call, context, entry, attempt, ToolFault("TOOL_JOURNAL_FINALIZE_FAILED")
                )
        event = {
            ToolStatus.SUCCESS: EventType.TOOL_COMPLETED,
            ToolStatus.CANCELLED: EventType.TOOL_CANCELLED,
            ToolStatus.TIMEOUT: EventType.TOOL_TIMED_OUT,
            ToolStatus.DENIED: EventType.TOOL_DENIED,
        }.get(result.status, EventType.TOOL_FAILED)
        if result.status is ToolStatus.INVALID_ARGUMENTS:
            event = EventType.TOOL_VALIDATION_FAILED
        elif result.error and result.error.code == "TOOL_APPROVAL_REQUIRED":
            event = EventType.TOOL_APPROVAL_REQUIRED
        self._event(call, context, binding, attempt, event, result)
        if result.certainty is EffectCertainty.UNKNOWN:
            self._event(call, context, binding, attempt, EventType.TOOL_OUTCOME_UNKNOWN, result)
        return result

    def _record(
        self,
        call: ToolCall,
        context: ToolExecutionContext,
        binding: RunBinding | None,
        entry: RegisteredTool | None,
        attempt: _Attempt,
        digest: str,
        state: str,
        result: ToolResult | None = None,
    ) -> None:
        trace = context.run.trace
        trusted = binding is not None
        try:
            self.journal.append(
                ExecutionRecord(
                    execution_id=attempt.id,
                    call_id=call.call_id,
                    run_id=context.run.run_id,
                    session_id=context.run.session_id,
                    tool=call.name,
                    version=entry.definition.tool_version if entry else None,
                    actor=context.actor_ref if trusted else "unverified",
                    tenant=context.tenant_ref if trusted else "unverified",
                    argument_fingerprint=digest,
                    effect=entry.definition.effect.value if entry else None,
                    state=state,
                    certainty=result.certainty if result else EffectCertainty.NONE,
                    attempted=attempt.invoked,
                    attempt=attempt.number,
                    timestamp=timestamp(),
                    code=result.error.code if result and result.error else None,
                    trace_id=trace.trace_id if trace else None,
                    span_id=trace.span_id if trace else None,
                    intent_ref=context.intent_ref if trusted else None,
                    model_request_id=binding.model_request_id if binding else None,
                    snapshot_ref=binding.snapshot.reference if binding else None,
                    queue_seconds=attempt.queue_seconds,
                    elapsed_seconds=perf_counter() - attempt.started,
                    result_bytes=attempt.inline.size if attempt.inline else 0,
                    truncated=attempt.inline.truncated if attempt.inline else False,
                    result_ref=attempt.inline.artifact_ref if attempt.inline else None,
                    retry_hint=result.retry.value if result else None,
                )
            )
        except Exception:
            self.observer_failures += 1
            raise ToolFault("TOOL_JOURNAL_UNAVAILABLE", ToolStatus.DENIED) from None

    def _event(
        self,
        call: ToolCall,
        context: ToolExecutionContext,
        binding: RunBinding | None,
        attempt: _Attempt,
        kind: EventType,
        result: ToolResult | None = None,
    ) -> None:
        if self.events is None or binding is None:
            return
        try:
            self.events.emit(
                Event(
                    event_id="evt-" + uuid4().hex,
                    type=kind,
                    timestamp=datetime.now(UTC),
                    source="tool-dispatcher",
                    session_id=context.run.session_id,
                    run_id=context.run.run_id,
                    correlation_id=binding.model_request_id or call.call_id,
                    trace=context.run.trace,
                    sequence=len(self.events.for_run(context.run.run_id)),
                    message_id=call.message_id,
                    tool_call_id=call.call_id,
                    execution_id=attempt.id,
                    intent_id=context.intent_ref,
                    payload={
                        "tool": call.name,
                        "attempt": attempt.number,
                        "certainty": result.certainty.value if result else None,
                        "code": result.error.code if result and result.error else None,
                    },
                )
            )
        except Exception:
            self.observer_failures += 1
