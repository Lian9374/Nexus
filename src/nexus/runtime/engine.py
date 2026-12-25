"""One owner drives each run through model, dispatch, verification, and finalization."""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from nexus.contracts import EventSink, SessionStore
from nexus.core.errors import NexusError
from nexus.core.events import Event, EventType
from nexus.core.messages import (
    FinishReason,
    Message,
    Role,
    TextBlock,
    ToolResultBlock,
    validate_transcript,
)
from nexus.core.model import ModelRequest, ModelResponse, ToolChoice
from nexus.core.state import Run, RunState, Session
from nexus.core.stream import StreamEvent, TextDelta
from nexus.core.tools import (
    CancellationContext,
    EffectClass,
    ToolCall,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from nexus.core.wire import JsonObject, TraceContext
from nexus.hooks import HookDispatcher, HookEventType
from nexus.model.errors import GatewayError
from nexus.model.gateway import ModelGateway, Support, collect_stream
from nexus.model.usage import Rates
from nexus.tools.batch import dispatch_batch
from nexus.tools.dispatcher import RunBinding, RunWriteFence, ToolBudget, ToolDispatcher

from .budget import RuntimeBudget, effective_limits
from .context import ContextBuilder, RuntimeStop
from .policy import (
    AgentConfig,
    Completion,
    Decision,
    GeneralVerifier,
    Outcome,
    Reason,
    RunRequest,
    RunResult,
    TrustedActor,
    Verifier,
    unresolved,
)
from .progress import Progress, ProgressDetector


@dataclass(frozen=True, slots=True)
class RuntimeDependencies:
    gateway: ModelGateway
    dispatcher: ToolDispatcher
    sessions: SessionStore
    events: EventSink
    context: ContextBuilder
    verifier: Verifier = field(default_factory=GeneralVerifier)
    progress_factory: Callable[[int, int], ProgressDetector] = Progress
    rates: Mapping[str, Rates] = field(default_factory=dict)
    after_tools: Callable[[tuple[ToolResult, ...]], Completion | None] | None = None
    hooks: HookDispatcher | None = None


@dataclass
class _Active:
    request: RunRequest
    run: Run
    config: AgentConfig
    budget: RuntimeBudget
    progress: ProgressDetector
    binding: RunBinding
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[RunResult] | None = None
    session: Session | None = None
    results: list[ToolResult] = field(default_factory=list)
    final: Message | None = None
    stream_subscribers: int = 0
    deltas: dict[int, str] = field(default_factory=dict)
    delta_chars: int = 0


class AgentRuntime:
    def __init__(self, dependencies: RuntimeDependencies, configs: tuple[AgentConfig, ...]) -> None:
        self.deps = dependencies
        self._configs = {config.agent_id: config for config in configs}
        if len(self._configs) != len(configs):
            raise ValueError("Duplicated agent ID")
        if dependencies.dispatcher.events is not dependencies.events:
            raise ValueError("Runtime and Dispatcher must share one EventSink")
        self._runs: dict[str, _Active] = {}
        self._sessions: set[tuple[str, str]] = set()
        self.observer_failures = 0

    def _owned(self, run_id: str, actor: TrustedActor) -> _Active:
        active = self._runs.get(run_id)
        if active is None or (active.request.actor.actor, active.request.actor.tenant) != (
            actor.actor,
            actor.tenant,
        ):
            raise KeyError("Run unavailable")
        return active

    def get_status(self, run_id: str, actor: TrustedActor) -> Run:
        return self._owned(run_id, actor).run

    def cancel(self, run_id: str, actor: TrustedActor) -> bool:
        active = self._owned(run_id, actor)
        assert active.task is not None
        if active.task.done() or active.binding.cancellation.is_set():
            return False
        active.binding.cancellation.set()
        return True

    async def run(self, request: RunRequest) -> RunResult:
        active = self._start(request)
        assert active.task is not None
        try:
            return await asyncio.shield(active.task)
        except asyncio.CancelledError:
            active.binding.cancellation.set()
            raise

    async def stream(self, request: RunRequest) -> AsyncIterator[Event | RunResult]:
        active = self._start(request)
        assert active.task is not None
        cursor = 0
        active.stream_subscribers += 1
        try:
            while True:
                active.changed.clear()
                events = self.deps.events.for_run(active.run.context.run_id)
                for event in events[cursor:]:
                    text = active.deltas.get(event.sequence)
                    yield (
                        event
                        if text is None
                        else event.evolve(payload={**event.payload, "text": text})
                    )
                cursor = len(events)
                if active.task.done():
                    # An event may have landed while the consumer was yielding earlier events.
                    if cursor == len(self.deps.events.for_run(active.run.context.run_id)):
                        yield active.task.result()
                        return
                    continue
                with suppress(TimeoutError):
                    await asyncio.wait_for(active.changed.wait(), timeout=0.05)
        finally:
            active.stream_subscribers -= 1
            if active.stream_subscribers == 0:
                active.deltas.clear()

    def _start(self, request: RunRequest) -> _Active:
        ctx = request.context
        if ctx.run_id in self._runs:
            active = self._owned(ctx.run_id, request.actor)
            if active.request != request:
                raise ValueError("Run request does not match its existing owner")
            return active
        if len(self._runs) >= self.deps.dispatcher.capacity:
            raise ValueError("Runtime run capacity reached")
        if not request.actor.actor or not request.actor.tenant or not request.user_input.strip():
            raise ValueError("A trusted actor, tenant and user input are required")
        config = self._configs[request.agent_id]
        key = (request.actor.tenant, ctx.session_id)
        if key in self._sessions:
            raise ValueError("Session already has an active run")
        existing = self.deps.sessions.get(*key)
        if existing is not None and existing.actor_ref != request.actor.actor:
            raise KeyError("Session unavailable")
        if ctx.trace is None:
            ctx = ctx.evolve(trace=TraceContext(trace_id=uuid4().hex, span_id=uuid4().hex[:16]))
        now = datetime.now(UTC)
        run = Run(context=ctx, created_at=now, updated_at=now)
        limits = effective_limits(config, request.budget_override)
        budget = RuntimeBudget(limits, config, self.deps.rates.get(config.model_id))
        dispatcher = self.deps.dispatcher
        grant = request.actor.grant(ctx, config)
        snapshot = dispatcher.permissions.discover(dispatcher.registry, grant)
        binding = RunBinding(
            grant,
            snapshot,
            ToolBudget(limits, attempt_limit=config.tool_attempts),
            "cancel-" + uuid4().hex,
            write_fence=RunWriteFence(),
            intent_ref=request.trusted_intent_ref,
        )
        progress = self.deps.progress_factory(limits.no_progress_rounds, config.repeated_calls)
        active = _Active(request, run, config, budget, progress, binding, session=existing)
        self._runs[ctx.run_id] = active
        self._sessions.add(key)
        active.task = asyncio.create_task(self._drive(active, key))
        active.task.add_done_callback(lambda _: active.changed.set())
        return active

    def _emit(self, active: _Active, kind: EventType, payload: JsonObject) -> int | None:
        ctx = active.run.context
        sink = self.deps.events
        try:
            rows = sink.for_run(ctx.run_id)
            now = datetime.now(UTC)
            if rows:
                now = max(now, rows[-1].timestamp)
            sink.emit(
                Event(
                    event_id="evt-" + uuid4().hex,
                    type=kind,
                    timestamp=now,
                    source="runtime",
                    session_id=ctx.session_id,
                    run_id=ctx.run_id,
                    correlation_id=ctx.run_id,
                    trace=ctx.trace,
                    sequence=len(rows),
                    payload=payload,
                )
            )
        except Exception:
            self.observer_failures += 1
            return None
        active.changed.set()
        return len(rows)

    def _transition(self, active: _Active, state: RunState, reason: str) -> None:
        now = max(datetime.now(UTC), active.run.updated_at)
        active.run = active.run.transition(state, reason=reason, at=now)
        self._emit(active, EventType.RUN_STATE_CHANGED, {"state": state.value, "reason": reason})

    def _message(
        self, active: _Active, role: Role, blocks: tuple[TextBlock | ToolResultBlock, ...]
    ) -> Message:
        session = active.session
        assert session is not None
        return Message(
            role=role,
            blocks=blocks,
            source="runtime",
            message_id="message-" + uuid4().hex,
            sequence=session.messages[-1].sequence + 1 if session.messages else 1,
            session_id=session.session_id,
            run_id=active.run.context.run_id,
            created_at=max(datetime.now(UTC), session.updated_at),
        )

    def _append(self, active: _Active, message: Message) -> None:
        assert active.session is not None
        previous = active.session
        updated = previous.append(message)
        self.deps.sessions.save(updated, previous=previous)
        active.session = updated
        self._emit(
            active,
            EventType.MESSAGE_APPENDED,
            {"role": message.role.value, "message_id": message.message_id},
        )

    async def _drive(self, active: _Active, key: tuple[str, str]) -> RunResult:
        error = None
        try:
            self._emit(active, EventType.RUN_CREATED, {"agent": active.config.agent_id})
            self._transition(active, RunState.RUNNING, "runtime_started")
            actor = active.request.actor
            previous = active.session
            created = active.run.created_at
            session = previous or Session(
                session_id=key[1],
                tenant_ref=key[0],
                actor_ref=actor.actor,
                created_at=created,
                updated_at=created,
            )
            active.session = session.add_run(active.run)
            self.deps.sessions.save(active.session, previous=previous)
            self._append(
                active,
                self._message(active, Role.USER, (TextBlock(text=active.request.user_input),)),
            )
            self.deps.dispatcher.bind(active.binding)
            if self.deps.hooks is not None:
                await self.deps.hooks.dispatch(
                    HookEventType.RUN_STARTED,
                    session_id=active.run.context.session_id,
                    run_id=active.run.context.run_id,
                    tenant_id=actor.tenant,
                    actor_id=actor.actor,
                    payload={"agent_id": active.config.agent_id},
                )
            completion = await self._loop(active)
        except RuntimeStop as exc:
            error = exc.code
            completion = _stop(exc.reason)
        except NexusError as exc:
            error = exc.info.code
            deadline = (
                isinstance(exc, GatewayError)
                and exc.stage == "deadline"
                and (
                    active.config.request_timeout is None
                    or active.config.request_timeout >= active.budget.limit.automatic_seconds
                )
            )
            reason = (
                Reason.TIME_BUDGET_EXCEEDED
                if active.budget.remaining <= 0 or deadline
                else (
                    Reason.MODEL_FAILURE
                    if active.run.state is RunState.WAITING_FOR_MODEL
                    else Reason.INTERNAL_ERROR
                )
            )
            completion = _stop(reason)
        except asyncio.CancelledError:
            active.binding.cancellation.set()
            completion = _stop(Reason.USER_CANCELLED)
        except Exception:
            error = "RUNTIME_UNEXPECTED_ERROR"
            completion = _stop(Reason.INTERNAL_ERROR)
        try:
            result = self._finalize(active, completion, error)
            if self.deps.hooks is not None:
                event_map = {
                    Outcome.VERIFIED: HookEventType.RUN_COMPLETED,
                    Outcome.UNVERIFIED: HookEventType.RUN_COMPLETED,
                    Outcome.WAITING: HookEventType.RUN_PAUSED,
                    Outcome.CANCELLED: HookEventType.RUN_CANCELLED,
                }
                ev_type = event_map.get(result.outcome, HookEventType.RUN_FAILED)
                with suppress(Exception):
                    await self.deps.hooks.dispatch(
                        ev_type,
                        session_id=active.run.context.session_id,
                        run_id=active.run.context.run_id,
                        tenant_id=active.request.actor.tenant,
                        actor_id=active.request.actor.actor,
                        payload={
                            "outcome": result.outcome.value,
                            "reason": result.reason.value,
                        },
                    )
            return result
        finally:
            self._sessions.discard(key)

    async def _loop(self, active: _Active) -> Completion:
        budget = active.budget
        gateway = self.deps.gateway
        config = active.config
        caps = gateway.capabilities(config.model_id)
        while True:
            self._check_cancel(active)
            budget.check_time()
            if budget.turns >= budget.limit.model_rounds:
                raise RuntimeStop(Reason.MAX_MODEL_TURNS)
            session = active.session
            assert session is not None
            binding = self.deps.dispatcher.current_binding(active.binding)
            visible = self.deps.dispatcher.permissions.discover(
                self.deps.dispatcher.registry, binding.grant
            )
            available = visible.pins
            pinned = binding.snapshot.pins
            tools = tuple(
                tool
                for tool in binding.snapshot.tools
                if available.get(tool.name) == pinned[tool.name]
                and (
                    not binding.write_fence
                    or not binding.write_fence.blocked
                    or tool.effect is EffectClass.READ_ONLY
                )
                and caps.tools is not Support.UNSUPPORTED
            )
            data = self.deps.context.build(session, active.run, config, caps, tools)
            budget.estimated_input = data.estimated_input
            req = ModelRequest(
                model_id=config.model_id,
                messages=data.messages,
                tools=tools,
                tool_choice=ToolChoice.AUTO if tools else ToolChoice.NONE,
                max_output_tokens=data.output_tokens,
                timeout_seconds=min(budget.remaining, config.request_timeout or budget.remaining),
                context=active.run.context,
                request_id="request-" + uuid4().hex,
            )
            self._transition(active, RunState.WAITING_FOR_MODEL, "model_requested")
            self._emit(
                active,
                EventType.RUNTIME_CONTEXT_BUILT,
                {
                    "request_id": req.request_id,
                    "model_ref": config.model_id,
                    "context_version": "1",
                    "prompt": config.prompt_version,
                    "domain_prompt": config.domain_prompt,
                    "prompt_fingerprint": data.prompt_fingerprint,
                    "messages": len(data.messages),
                    "tools": len(tools),
                    "input_estimate": data.estimated_input,
                    "omitted_messages": data.omitted_messages,
                    "evidence_count": len(data.evidence_refs),
                    "snapshot_ref": binding.snapshot.reference,
                    "tool_versions": {t.name: t.tool_version for t in tools},
                },
            )
            earlier_attempts = budget.attempts
            reactive_attempts = 0
            max_reactive = self.deps.context.budget.config.max_reactive_attempts
            fallback_queue = list(config.fallback_models)
            active_model_id = config.model_id
            output_escalations = 0
            output_continuations = 0
            accumulated_text: list[str] = []
            try:
                while True:
                    try:
                        reply = await self._request_model(active, req)
                    except GatewayError as gw_exc:
                        # Layer 4: Reactive Compact on context overflow
                        if (
                            gw_exc.info.code in {"CONTEXT_LENGTH_EXCEEDED", "REQUEST_BODY_LIMIT"}
                            and reactive_attempts < max_reactive
                        ):
                            reactive_attempts += 1
                            re_res = self.deps.context.compactor.reactive_compact(
                                session.session_id,
                                req.messages,
                                tools,
                                active_run_id=active.run.context.run_id,
                                attempt=reactive_attempts,
                                tenant=session.tenant_ref,
                                actor=session.actor_ref,
                                facts=self.deps.context.facts,
                            )
                            if (
                                not re_res.compacted
                                or re_res.estimated_after >= re_res.estimated_before
                            ):
                                raise RuntimeStop(
                                    Reason.CONTEXT_LIMIT_EXCEEDED,
                                    "REACTIVE_COMPACTION_EXHAUSTED",
                                ) from None
                            budget.estimated_input = re_res.estimated_after
                            req = req.evolve(
                                messages=re_res.messages,
                                request_id="request-" + uuid4().hex,
                            )
                            continue

                        # Layer 6: Model Fallback on capacity/availability failure (scrub provider metadata)
                        if (
                            gw_exc.info.code
                            in {
                                "RATE_LIMITED",
                                "OVERLOADED",
                                "PROVIDER_SERVER_ERROR",
                                "CONNECTION_ERROR",
                                "CONNECTION_TIMEOUT",
                                "MODEL_UNAVAILABLE",
                            }
                            and fallback_queue
                        ):
                            active_model_id = fallback_queue.pop(0)
                            fb_caps = gateway.capabilities(active_model_id)
                            scrubbed_msgs = tuple(
                                m.evolve(
                                    metadata={
                                        k: v
                                        for k, v in m.metadata.items()
                                        if k not in {"model_ref", "provider_stop_reason"}
                                    }
                                )
                                for m in req.messages
                            )
                            fb_out = min(
                                req.max_output_tokens,
                                fb_caps.max_output_tokens or req.max_output_tokens,
                            )
                            req = req.evolve(
                                model_id=active_model_id,
                                messages=scrubbed_msgs,
                                max_output_tokens=fb_out,
                                request_id="request-" + uuid4().hex,
                            )
                            continue
                        raise

                    # Layer 3: Output Token Recovery (separate escalation & continuation counters)
                    if reply.finish_reason is FinishReason.OUTPUT_LIMIT:
                        # Never execute partial/incomplete tool calls on output truncation
                        has_tool_blocks = bool(reply.message.tool_calls)
                        active_caps = gateway.capabilities(active_model_id)
                        cap_ceiling = min(
                            config.max_escalated_output_tokens,
                            active_caps.max_output_tokens or config.max_escalated_output_tokens,
                        )
                        if (
                            output_escalations < config.max_output_escalations
                            and req.max_output_tokens < cap_ceiling
                        ):
                            output_escalations += 1
                            next_limit = min(cap_ceiling, req.max_output_tokens * 2)
                            req = req.evolve(
                                max_output_tokens=next_limit,
                                request_id="request-" + uuid4().hex,
                            )
                            continue
                        if (
                            not has_tool_blocks
                            and output_continuations < config.max_output_continuations
                        ):
                            chunk_text = "".join(
                                b.text for b in reply.message.blocks if isinstance(b, TextBlock)
                            )
                            if chunk_text:
                                output_continuations += 1
                                accumulated_text.append(chunk_text)
                                cont_user = self._message(
                                    active,
                                    Role.USER,
                                    (TextBlock(text="Continue directly from where you stopped."),),
                                )
                                next_seq = req.messages[-1].sequence + 1 if req.messages else 1
                                partial_asst = reply.message.evolve(
                                    sequence=next_seq,
                                    finish_reason=FinishReason.STOP,
                                )
                                req = req.evolve(
                                    messages=(
                                        *req.messages,
                                        partial_asst,
                                        cont_user.evolve(sequence=next_seq + 1),
                                    ),
                                    request_id="request-" + uuid4().hex,
                                )
                                continue
                    if accumulated_text and reply.finish_reason is FinishReason.STOP:
                        tail = "".join(
                            b.text for b in reply.message.blocks if isinstance(b, TextBlock)
                        )
                        merged = "".join((*accumulated_text, tail))
                        reply = reply.evolve(
                            message=reply.message.evolve(blocks=(TextBlock(text=merged),))
                        )
                    break
            finally:
                if budget.attempts > earlier_attempts:
                    budget.turns += 1
            budget.check_settlement()
            self._transition(active, RunState.RUNNING, "model_returned")
            self._emit(
                active,
                EventType.RUNTIME_MODEL_COMPLETED,
                {
                    "request_id": req.request_id,
                    "finish": reply.finish_reason.value,
                    "tokens": budget.charged_tokens,
                    "token_warning": budget.charged_tokens >= budget.limit.token_warning,
                    "cost_microusd": budget.cost if budget.cost_available else None,
                    "elapsed_seconds": reply.duration_seconds,
                },
            )
            if reply.finish_reason not in {FinishReason.STOP, FinishReason.TOOL_CALLS}:
                raise RuntimeStop(Reason.MODEL_FAILURE, reply.finish_reason.value)
            message = reply.message.evolve(
                metadata={
                    **reply.message.metadata,
                    "model_ref": config.model_id,
                    "model_request_id": req.request_id,
                }
            )
            # Validate against full durable history, including calls outside the selected context.
            validate_transcript((*session.messages, message))
            if message.tool_calls:
                completion = await self._tools(active, message, req.request_id)
                if completion is not None:
                    return completion
                continue
            self._append(active, message)
            active.final = message
            assert active.session is not None
            decision = self.deps.verifier.evaluate(
                active.session, active.run, message, tuple(active.results)
            )
            self._emit(
                active,
                EventType.RUNTIME_COMPLETION_EVALUATED,
                {
                    "decision": decision.decision.value,
                    "reason": decision.reason.value,
                    "evidence_count": len(decision.evidence_refs),
                    "can_continue": decision.can_continue,
                },
            )
            if not decision.can_continue:
                return decision
            progress = active.progress.observe((), ())
            if progress is not None:
                raise RuntimeStop(progress)

    async def _request_model(self, active: _Active, request: ModelRequest) -> ModelResponse:
        def observe(event: StreamEvent) -> None:
            if not isinstance(event.payload, TextDelta) or active.binding.cancellation.is_set():
                return
            text = event.payload.text
            index = self._emit(
                active,
                EventType.RUNTIME_MODEL_DELTA,
                {
                    "request_id": request.request_id,
                    "chars": len(text),
                    "stream_sequence": event.sequence,
                },
            )
            if (
                index is not None
                and active.stream_subscribers
                and active.delta_chars + len(text) <= 262144
            ):
                active.deltas[index] = text
                active.delta_chars += len(text)

        pending = asyncio.create_task(
            collect_stream(self.deps.gateway, request, budget=active.budget, on_event=observe)
        )
        cancel = asyncio.create_task(active.binding.cancellation.wait())
        try:
            await asyncio.wait((pending, cancel), return_when=asyncio.FIRST_COMPLETED)
            self._check_cancel(active)
            return pending.result()
        finally:
            for task in (pending, cancel):
                if not task.done():
                    task.cancel()
                with suppress(asyncio.CancelledError):
                    await asyncio.gather(task, return_exceptions=True)

    async def _tools(self, active: _Active, message: Message, request_id: str) -> Completion | None:
        budget = active.budget
        binding = active.binding
        calls = message.tool_calls
        self._check_cancel(active)
        if len(calls) > 256:
            raise RuntimeStop(Reason.MAX_TOOL_CALLS, "TOOL_BATCH_LIMIT")
        budget.reserve_tools(len(calls))
        self._append(active, message)
        self._transition(active, RunState.WAITING_FOR_TOOL, "tools_requested")
        dispatcher = self.deps.dispatcher
        dispatcher.bind(replace(dispatcher.current_binding(binding), model_request_id=request_id))
        batch = await dispatch_batch(
            dispatcher,
            tuple((call, self._tool_context(binding, call)) for call in calls),
            width=min(active.config.parallel_tools, 64),
        )
        active.results.extend(batch.results)
        self._append(
            active,
            self._message(
                active, Role.TOOL, tuple(ToolResultBlock(result=result) for result in batch.results)
            ),
        )
        self._emit(
            active,
            EventType.BUDGET_UPDATED,
            {
                "model_turns": budget.turns,
                "model_attempts": budget.attempts,
                "tools": budget.tool_calls,
                "tool_attempts": binding.budget.attempts,
                "tokens": budget.charged_tokens,
                "token_warning": budget.charged_tokens >= budget.limit.token_warning,
                "batch": batch.status,
            },
        )
        self._check_cancel(active)
        if unknown := unresolved(batch.results):
            self._emit(
                active,
                EventType.RUNTIME_RELIABILITY_BLOCKED,
                {
                    "executions": [item.execution_id for item in unknown],
                    "calls": [item.call_id for item in unknown],
                },
            )
            return Completion(
                Decision.HANDOFF,
                Reason.EXTERNAL_OUTCOME_UNKNOWN,
                tuple(item.execution_id for item in unknown),
                human_action="reconcile_external_effect",
            )
        self._transition(active, RunState.RUNNING, "tools_returned")
        if any(
            result.error and result.error.code == "TOOL_APPROVAL_REQUIRED"
            for result in batch.results
        ):
            return Completion(
                Decision.PAUSE, Reason.APPROVAL_REQUIRED, human_action="review_tool_approval"
            )
        if any(
            result.error and result.error.code == "TOOL_ATTEMPT_BUDGET_EXHAUSTED"
            for result in batch.results
        ):
            raise RuntimeStop(Reason.MAX_TOOL_ATTEMPTS)
        if self.deps.after_tools and (decision := self.deps.after_tools(tuple(active.results))):
            self._emit(
                active,
                EventType.RUNTIME_COMPLETION_EVALUATED,
                {
                    "decision": decision.decision.value,
                    "reason": decision.reason.value,
                    "evidence_count": len(decision.evidence_refs),
                    "can_continue": False,
                },
            )
            return decision
        budget.check_time()
        reason = active.progress.observe(calls, batch.results)
        self._emit(
            active,
            EventType.RUNTIME_PROGRESS,
            {
                "batch_results": len(batch.results),
                "continue": reason is None,
                "replanning": reason is None and batch.status != ToolStatus.SUCCESS.value,
                "reason": reason.value if reason else None,
            },
        )
        if reason is not None:
            if all(r.status is ToolStatus.DENIED for r in batch.results):
                reason = Reason.POLICY_DENIED
            raise RuntimeStop(reason)
        return None

    @staticmethod
    def _tool_context(binding: RunBinding, call: ToolCall) -> ToolExecutionContext:
        grant = binding.grant
        return ToolExecutionContext(
            actor_ref=grant.actor,
            tenant_ref=grant.tenant,
            run=grant.context,
            call_id=call.call_id,
            intent_ref=binding.intent_ref,
            cancellation=CancellationContext(token_ref=binding.cancellation_ref),
        )

    @staticmethod
    def _check_cancel(active: _Active) -> None:
        if active.binding.cancellation.is_set():
            raise RuntimeStop(Reason.USER_CANCELLED)

    def _finalize(self, active: _Active, completion: Completion, error: str | None) -> RunResult:
        reason = completion.reason
        unknown = unresolved(tuple(active.results))
        state, outcome = _terminal_status(completion)
        if unknown:
            outcome = Outcome.EXTERNAL_OUTCOME_UNKNOWN
            if (
                reason is not Reason.USER_CANCELLED
                and reason is not Reason.EXTERNAL_OUTCOME_UNKNOWN
            ):
                completion = Completion(
                    Decision.HANDOFF,
                    Reason.EXTERNAL_OUTCOME_UNKNOWN,
                    tuple(item.execution_id for item in unknown),
                    human_action="reconcile_external_effect",
                )
                state, reason = RunState.PAUSED, completion.reason
        if active.run.state is RunState.WAITING_FOR_TOOL and state is RunState.WAITING_FOR_APPROVAL:
            self._transition(active, RunState.RUNNING, "tools_returned")
        self._transition(active, state, reason.value)
        kind = {
            RunState.COMPLETED: EventType.RUN_COMPLETED,
            RunState.FAILED: EventType.RUN_FAILED,
            RunState.CANCELLED: EventType.RUN_CANCELLED,
        }.get(state, EventType.RUNTIME_PAUSED)
        budget = active.budget
        elapsed = perf_counter() - budget.started
        self._emit(
            active,
            kind,
            {
                "outcome": outcome.value,
                "reason": reason.value,
                "model_calls": budget.turns,
                "model_attempts": budget.attempts,
                "tool_calls": budget.tool_calls,
                "execution_attempts": active.binding.budget.attempts,
                "elapsed_seconds": elapsed,
                "unresolved": len(unknown),
                "tokens": budget.charged_tokens,
                "unknown_usage_attempts": sum(u.total_tokens is None for u in budget.usages),
                "error_code": error,
            },
        )
        return RunResult(
            run=active.run,
            outcome=outcome,
            reason=reason,
            final_message=active.final,
            model_calls=budget.turns,
            model_attempts=budget.attempts,
            tool_calls=budget.tool_calls,
            execution_attempts=active.binding.budget.attempts,
            usage=tuple(budget.usages),
            estimated_tokens=budget.charged_tokens,
            estimated_cost_microusd=budget.cost
            if budget.cost_available and budget.usages
            else None,
            duration_seconds=elapsed,
            unresolved=unknown,
            completion=completion,
            error_code=error,
        )


def _stop(reason: Reason) -> Completion:
    return Completion(Decision.FAIL, reason)


def _terminal_status(completion: Completion) -> tuple[RunState, Outcome]:
    if completion.reason is Reason.USER_CANCELLED:
        return RunState.CANCELLED, Outcome.CANCELLED
    if completion.reason is Reason.APPROVAL_REQUIRED:
        return RunState.WAITING_FOR_APPROVAL, Outcome.WAITING
    if completion.reason is Reason.USER_INPUT_REQUIRED and completion.decision is Decision.PAUSE:
        return RunState.WAITING_FOR_USER, Outcome.WAITING
    return {
        Decision.COMPLETE: (RunState.COMPLETED, Outcome.VERIFIED),
        Decision.UNVERIFIED: (RunState.COMPLETED, Outcome.UNVERIFIED),
        Decision.PAUSE: (RunState.PAUSED, Outcome.WAITING),
        Decision.HANDOFF: (RunState.PAUSED, Outcome.WAITING),
        Decision.FAIL: (RunState.FAILED, Outcome.FAILED),
        Decision.CONTINUE: (RunState.FAILED, Outcome.FAILED),
    }[completion.decision]
