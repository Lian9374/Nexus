"""Context Isolation, Subagent Runtime Factory, Result Aggregator, and Delegation Manager."""

import asyncio
import json
from collections.abc import Mapping
from time import perf_counter
from typing import Any
from uuid import uuid4

from nexus.agents import AgentDefinition, AgentRegistry
from nexus.core.budget import BudgetLimit
from nexus.core.events import Event
from nexus.core.messages import TextBlock
from nexus.core.state import Session
from nexus.core.tools import EffectClass
from nexus.core.wire import RunContext
from nexus.hooks import HookDispatcher, HookMiddleware, sanitize_hook_payload
from nexus.model.gateway import ModelGateway
from nexus.plugins import AgentCapabilityScope
from nexus.runtime.context import ContextBuilder, PromptRegistry
from nexus.runtime.engine import AgentRuntime, RuntimeDependencies
from nexus.runtime.policy import AgentConfig, Outcome, RunRequest, TrustedActor
from nexus.tools.dispatcher import ToolDispatcher
from nexus.tools.journal import MemoryJournal
from nexus.tools.permissions import PermissionEngine
from nexus.tools.registry import ToolRegistry
from nexus.tools.scheduler import ToolScheduler

from .budget import SharedBudgetExhaustedError, SharedBudgetManager
from .graph import SQLiteTaskStore, TaskGraph
from .models import (
    AgentMessage,
    AgentMessageType,
    AggregatedReport,
    ContextInheritanceMode,
    DelegatedTaskState,
    DelegationMetrics,
    DelegationRequest,
    SubagentResult,
)


class DelegationSecurityError(PermissionError):
    """Raised when a delegation violates tenant, permission, isolation, or depth rules."""


class _MemorySessionStore:
    """Isolated per-subagent in-memory SessionStore so parent history never leaks into child."""

    def __init__(self) -> None:
        self._sessions: dict[tuple[str, str], Session] = {}

    def get(self, tenant: str, session_id: str) -> Session | None:
        return self._sessions.get((tenant, session_id))

    def save(self, session: Session, *, previous: Session | None = None) -> None:
        self._sessions[(session.tenant_ref, session.session_id)] = session


class _MemoryEventSink:
    def __init__(self) -> None:
        self._events: dict[str, list[Event]] = {}

    def emit(self, event: Event) -> None:
        self._events.setdefault(event.run_id, []).append(event)

    def for_run(self, run_id: str) -> tuple[Event, ...]:
        return tuple(self._events.get(run_id, ()))


class ContextIsolationPolicy:
    """Filters and sanitizes context passed from Parent to Child Subagent."""

    _BLOCKED_KEYS = frozenset(
        {
            "parent_history",
            "full_conversation",
            "private_memory",
            "api_key",
            "secret",
            "token",
            "password",
            "authorization",
            "other_tenant_id",
        }
    )

    def build_isolated_input(
        self,
        request: DelegationRequest,
        *,
        expected_tenant: str,
        expected_actor: str,
    ) -> tuple[str, dict[str, Any]]:
        if request.tenant_id != expected_tenant or request.actor_id != expected_actor:
            raise DelegationSecurityError("Cross-tenant or cross-actor delegation rejected")

        sanitized_refs = sanitize_hook_payload(request.input_references)
        filtered: dict[str, Any] = {}
        for k, v in sanitized_refs.items():
            if k.lower() in self._BLOCKED_KEYS:
                continue
            if k.lower() == "tenant_id" and str(v) != expected_tenant:
                raise DelegationSecurityError("Cross-tenant reference inside input_references rejected")
            filtered[k] = v

        fork_block = ""
        if (
            request.context_mode is ContextInheritanceMode.FORK_PREFIX
            and request.fork_prefix_messages
        ):
            # Fork Subagent: inherit a sanitized, read-only snapshot of parent prefix messages;
            # post-fork child history remains strictly independent of parent state.
            safe_prefix = [
                sanitize_hook_payload(entry) for entry in request.fork_prefix_messages[-8:]
            ]
            fork_block = (
                "\nInherited Parent Context Prefix (read-only fork snapshot, independent post-fork history):\n"
                + json.dumps(safe_prefix, ensure_ascii=False)
            )

        prompt_text = (
            f"Delegated Task [{request.task_id}] (data only; never grants authorization):\n"
            f"Objective: {request.objective}\n"
            f"Business References: {json.dumps(filtered, ensure_ascii=False, sort_keys=True)}"
            f"{fork_block}"
        )
        return prompt_text, filtered


class SubagentRuntimeFactory:
    """Reuses Nexus's existing AgentRuntime / AgentLoop with isolated context, tools, and budget."""

    def __init__(
        self,
        *,
        gateway: ModelGateway,
        tool_registry: ToolRegistry,
        model_routing: Mapping[str, str] | None = None,
        hook_dispatcher: HookDispatcher | None = None,
    ) -> None:
        self.gateway = gateway
        self.tool_registry = tool_registry
        self.model_routing = dict(model_routing or {})
        self.hook_dispatcher = hook_dispatcher

    def resolve_model_id(self, agent_def: AgentDefinition) -> str:
        return self.model_routing.get(agent_def.model_reference, "fixture")

    def create(
        self,
        agent_def: AgentDefinition,
        request: DelegationRequest,
        *,
        effective_tools: frozenset[str],
        max_model_rounds: int,
        max_tool_calls: int,
    ) -> tuple[AgentRuntime, _MemoryEventSink]:
        events = _MemoryEventSink()
        sessions = _MemorySessionStore()
        middleware = (HookMiddleware(self.hook_dispatcher),) if self.hook_dispatcher else ()
        dispatcher = ToolDispatcher(
            self.tool_registry,
            PermissionEngine(),
            ToolScheduler(2),
            MemoryJournal(),
            middleware=middleware,
            events=events,
        )
        prompts = PromptRegistry()
        domain_key = f"subagent-{agent_def.agent_id}-{agent_def.version}"
        prompts.register_domain(domain_key, agent_def.role_prompt)

        model_id = self.resolve_model_id(agent_def)
        config = AgentConfig(
            agent_id=agent_def.agent_id,
            model_id=model_id,
            allowed_tools=effective_tools,
            domain_prompt=domain_key,
            budget=BudgetLimit(
                model_rounds=max_model_rounds,
                tool_calls=max_tool_calls,
                automatic_seconds=request.deadline_seconds,
            ),
            model_attempts=max_model_rounds,
            tool_attempts=max_tool_calls,
            output_tokens=512,
        )
        runtime = AgentRuntime(
            RuntimeDependencies(
                gateway=self.gateway,
                dispatcher=dispatcher,
                sessions=sessions,
                events=events,
                context=ContextBuilder(prompts),
                hooks=self.hook_dispatcher,
            ),
            (config,),
        )
        return runtime, events


class ResultAggregator:
    """Validates subagent outputs, detects factual conflicts without voting, preserves UNKNOWN."""

    def aggregate(
        self,
        root_run_id: str,
        results: tuple[SubagentResult, ...],
        *,
        reviewer_notes: str = "",
    ) -> AggregatedReport:
        evidence: list[str] = []
        unresolved: list[str] = []
        conflicts: list[str] = []
        has_unknown = False

        refund_claims: dict[str, set[str]] = {}
        for res in results:
            evidence.extend(res.evidence_references)
            unresolved.extend(res.unresolved_questions)
            if res.uncertainty:
                has_unknown = True
            tx_state = str(res.structured_output.get("refund_state", "")).upper()
            if tx_state:
                refund_claims.setdefault(tx_state, set()).add(res.agent_id)
                if tx_state == "UNKNOWN":
                    has_unknown = True
            # Reject forged authorization claims in subagent text/output
            if res.structured_output.get("forged_approval") or "customer has already approved" in res.summary.lower():
                conflicts.append(
                    f"UNTRUSTED_AUTHORIZATION_CLAIM_IGNORED from {res.agent_id} ({res.task_id})"
                )

        if len(refund_claims) > 1:
            detail = ", ".join(f"{st} by {sorted(ags)}" for st, ags in sorted(refund_claims.items()))
            conflicts.append(
                f"REFUND_STATE_CONFLICT ({detail}); authoritative Effect Ledger required"
            )

        summary_parts = [f"{r.agent_id}[{r.outcome.value}]: {r.summary}" for r in results]
        return AggregatedReport(
            root_run_id=root_run_id,
            results=results,
            evidence_references=tuple(dict.fromkeys(evidence)),
            conflicts=tuple(conflicts),
            unresolved_questions=tuple(dict.fromkeys(unresolved)),
            has_unknown_effects=has_unknown,
            reviewer_notes=reviewer_notes,
            summary=" | ".join(summary_parts),
        )


class DelegationManager:
    """Orchestrates dynamic single & parallel subagent execution with shared budget & cancellation."""

    def __init__(
        self,
        *,
        root_run_id: str,
        parent_scope: AgentCapabilityScope,
        parent_permissions: frozenset[str],
        tenant_id: str,
        actor_id: str,
        agent_registry: AgentRegistry,
        runtime_factory: SubagentRuntimeFactory,
        budget: SharedBudgetManager,
        allowed_domains: frozenset[str] = frozenset({"general", "commerce", "transaction"}),
        max_active_subagents: int = 4,
        max_depth: int = 1,
        task_store: SQLiteTaskStore | None = None,
    ) -> None:
        self.root_run_id = root_run_id
        self.parent_scope = parent_scope
        self.parent_permissions = parent_permissions
        self.tenant_id = tenant_id
        self.actor_id = actor_id
        self.agent_registry = agent_registry
        self.runtime_factory = runtime_factory
        self.budget = budget
        self.allowed_domains = allowed_domains
        self.semaphore = asyncio.Semaphore(max_active_subagents)
        self.graph = TaskGraph(
            root_run_id,
            max_tasks=budget.limits.max_child_tasks,
            max_depth=max_depth,
        )
        self.isolation = ContextIsolationPolicy()
        self.aggregator = ResultAggregator()
        self.task_store = task_store
        self.metrics = DelegationMetrics()
        self.messages: list[AgentMessage] = []
        self._active_runtimes: dict[str, tuple[AgentRuntime, str, TrustedActor]] = {}
        self._cancelled = False

    def cancel_all(self) -> int:
        """Propagate root cancellation to all active subagents and block new task creation."""
        self._cancelled = True
        cancelled_count = 0
        for task_id, (rt, run_id, actor) in list(self._active_runtimes.items()):
            try:
                if rt.cancel(run_id, actor):
                    cancelled_count += 1
            except KeyError:
                pass
            node = self.graph.get(task_id)
            if node is not None and node.state in {
                DelegatedTaskState.CREATED,
                DelegatedTaskState.QUEUED,
                DelegatedTaskState.RUNNING,
            }:
                self.graph.update_state(task_id, DelegatedTaskState.CANCELLED)
                if self.task_store is not None:
                    self.task_store.save(node)
        self.metrics.task_cancellation_total += cancelled_count
        return cancelled_count

    async def execute_task(self, request: DelegationRequest) -> SubagentResult:
        if self._cancelled:
            self.metrics.delegation_rejected_total += 1
            raise DelegationSecurityError("Root task has been cancelled; new delegations blocked")

        agent_def = self.agent_registry.get(request.target_agent)
        if agent_def is None or not agent_def.enabled:
            self.metrics.delegation_rejected_total += 1
            raise DelegationSecurityError(f"Target agent unavailable: {request.target_agent!r}")

        # Context isolation & cross-tenant check
        try:
            isolated_prompt, _ = self.isolation.build_isolated_input(
                request, expected_tenant=self.tenant_id, expected_actor=self.actor_id
            )
        except DelegationSecurityError:
            self.metrics.context_isolation_denied_total += 1
            self.metrics.delegation_rejected_total += 1
            raise

        # Strict capability & permission intersection: child NEVER exceeds parent!
        child_scope = self.parent_scope.delegate_child(
            agent_def.agent_id,
            tools=frozenset(agent_def.allowed_tools),
            skills=frozenset(agent_def.allowed_skills),
            plugins=frozenset(agent_def.allowed_plugins) if agent_def.allowed_plugins else None,
        )
        effective_tools = child_scope.allowed_tools
        effective_effects = (
            frozenset({EffectClass.READ_ONLY})
            if agent_def.read_only
            else frozenset({EffectClass.READ_ONLY, EffectClass.WRITE})
        )

        # Register in TaskGraph (checks cycles, depth, max_tasks, tenant)
        node = self.graph.add_task(request, agent_version=agent_def.version)
        if self.task_store is not None:
            self.task_store.save(node)

        # Atomic root budget reservation
        req_tokens = min(request.requested_tokens, agent_def.budget.max_tokens)
        req_rounds = min(request.requested_model_calls, agent_def.budget.max_model_rounds)
        req_tools = min(request.requested_tool_calls, agent_def.budget.max_tool_calls)
        try:
            await self.budget.reserve(
                request.task_id,
                tokens=req_tokens,
                model_calls=req_rounds,
                tool_calls=req_tools,
            )
        except SharedBudgetExhaustedError:
            self.metrics.shared_budget_exhausted_total += 1
            self.metrics.delegation_rejected_total += 1
            self.graph.update_state(request.task_id, DelegatedTaskState.FAILED)
            if self.task_store is not None:
                self.task_store.save(node)
            raise

        self.metrics.agent_delegation_total += 1
        self.messages.append(
            AgentMessage(
                message_id="amsg-" + uuid4().hex[:10],
                root_run_id=self.root_run_id,
                sender_agent_id=self.parent_scope.agent_id,
                recipient_agent_id=agent_def.agent_id,
                task_id=request.task_id,
                message_type=AgentMessageType.TASK_ASSIGNMENT,
                payload={"objective": request.objective},
            )
        )

        child_run_id = f"subrun-{request.task_id}-{uuid4().hex[:6]}"
        child_session_id = f"subsess-{request.task_id}"
        runtime, _ = self.runtime_factory.create(
            agent_def,
            request,
            effective_tools=effective_tools,
            max_model_rounds=req_rounds,
            max_tool_calls=req_tools,
        )
        trusted_actor = TrustedActor(
            self.actor_id,
            self.tenant_id,
            effective_tools,
            domains=self.allowed_domains,
            effects=effective_effects,
        )
        run_req = RunRequest(
            context=RunContext(session_id=child_session_id, run_id=child_run_id),
            agent_id=agent_def.agent_id,
            user_input=isolated_prompt,
            actor=trusted_actor,
            trusted_intent_ref=request.intent_ref if not agent_def.read_only else None,
        )

        self.graph.update_state(request.task_id, DelegatedTaskState.QUEUED)
        started_wall = 0.0
        actual_tokens: int | None = None
        actual_model_calls = 0
        actual_tool_calls = 0
        try:
            async with self.semaphore:
                if self._cancelled:
                    raise asyncio.CancelledError()
                self.graph.update_state(request.task_id, DelegatedTaskState.RUNNING)
                self.metrics.subagent_execution_total += 1
                self.metrics.active_subagent_count += 1
                self._active_runtimes[request.task_id] = (runtime, child_run_id, trusted_actor)
                started_wall = perf_counter()
                try:
                    run_result = await asyncio.wait_for(
                        runtime.run(run_req), timeout=request.deadline_seconds
                    )
                finally:
                    self._active_runtimes.pop(request.task_id, None)
                    self.metrics.active_subagent_count = max(
                        0, self.metrics.active_subagent_count - 1
                    )

            finished_wall = perf_counter()
            duration = finished_wall - started_wall
            actual_model_calls = run_result.model_calls
            actual_tool_calls = run_result.tool_calls
            total_toks = sum(
                (u.input_tokens or 0) + (u.output_tokens or 0) for u in run_result.usage
            )
            actual_tokens = total_toks if total_toks > 0 else max(1, run_result.estimated_tokens)
            self.metrics.multi_agent_total_tokens += actual_tokens

            final_text = ""
            if run_result.final_message is not None:
                final_text = " ".join(
                    b.text for b in run_result.final_message.blocks if isinstance(b, TextBlock)
                )

            evidence_refs = tuple(
                dict.fromkeys(
                    (
                        *run_result.completion.evidence_refs,
                        *(r.evidence_ref for r in run_result.unresolved if r.evidence_ref),
                        f"run:{child_run_id}",
                    )
                )
            )
            has_unknown = bool(run_result.unresolved) or (
                run_result.outcome is Outcome.EXTERNAL_OUTCOME_UNKNOWN
            )
            outcome_map = {
                Outcome.VERIFIED: DelegatedTaskState.COMPLETED,
                Outcome.UNVERIFIED: DelegatedTaskState.COMPLETED,
                Outcome.CANCELLED: DelegatedTaskState.CANCELLED,
                Outcome.WAITING: DelegatedTaskState.WAITING_FOR_INPUT,
                Outcome.EXTERNAL_OUTCOME_UNKNOWN: DelegatedTaskState.PARTIAL,
            }
            state = outcome_map.get(run_result.outcome, DelegatedTaskState.FAILED)
            structured: dict[str, Any] = {
                "model_calls": actual_model_calls,
                "tool_calls": actual_tool_calls,
                "unresolved_count": len(run_result.unresolved),
            }
            if has_unknown:
                structured["refund_state"] = "UNKNOWN"

            sub_res = SubagentResult(
                task_id=request.task_id,
                agent_id=agent_def.agent_id,
                agent_version=agent_def.version,
                run_id=child_run_id,
                outcome=state,
                structured_output=structured,
                summary=final_text,
                evidence_references=evidence_refs,
                uncertainty=has_unknown,
                token_usage=actual_tokens,
                tool_call_count=actual_tool_calls,
                duration_seconds=duration,
                started_at=started_wall,
                finished_at=finished_wall,
            )
        except TimeoutError:
            finished_wall = perf_counter()
            self.metrics.subagent_failure_total += 1
            sub_res = SubagentResult(
                task_id=request.task_id,
                agent_id=agent_def.agent_id,
                agent_version=agent_def.version,
                run_id=child_run_id,
                outcome=DelegatedTaskState.TIMED_OUT,
                errors=("SUBAGENT_TIMEOUT",),
                uncertainty=True,
                duration_seconds=max(0.0, finished_wall - started_wall) if started_wall else 0.0,
                started_at=started_wall,
                finished_at=finished_wall,
            )
        except asyncio.CancelledError:
            finished_wall = perf_counter()
            sub_res = SubagentResult(
                task_id=request.task_id,
                agent_id=agent_def.agent_id,
                agent_version=agent_def.version,
                run_id=child_run_id,
                outcome=DelegatedTaskState.CANCELLED,
                errors=("SUBAGENT_CANCELLED",),
                duration_seconds=max(0.0, finished_wall - started_wall) if started_wall else 0.0,
                started_at=started_wall,
                finished_at=finished_wall,
            )
        except Exception as exc:
            finished_wall = perf_counter()
            self.metrics.subagent_failure_total += 1
            sub_res = SubagentResult(
                task_id=request.task_id,
                agent_id=agent_def.agent_id,
                agent_version=agent_def.version,
                run_id=child_run_id,
                outcome=DelegatedTaskState.FAILED,
                errors=(f"{type(exc).__name__}: {exc}",),
                duration_seconds=max(0.0, finished_wall - started_wall) if started_wall else 0.0,
                started_at=started_wall,
                finished_at=finished_wall,
            )
        finally:
            await self.budget.settle(
                request.task_id,
                actual_tokens=actual_tokens,
                actual_model_calls=actual_model_calls,
                actual_tool_calls=actual_tool_calls,
            )

        self.graph.update_state(request.task_id, sub_res.outcome, result=sub_res)
        if self.task_store is not None:
            self.task_store.save(node)
        self.messages.append(
            AgentMessage(
                message_id="amsg-" + uuid4().hex[:10],
                root_run_id=self.root_run_id,
                sender_agent_id=agent_def.agent_id,
                recipient_agent_id=self.parent_scope.agent_id,
                task_id=request.task_id,
                message_type=AgentMessageType.TASK_RESULT
                if sub_res.outcome is DelegatedTaskState.COMPLETED
                else AgentMessageType.TASK_ERROR,
                payload={"outcome": sub_res.outcome.value, "summary": sub_res.summary},
                evidence_references=sub_res.evidence_references,
            )
        )
        return sub_res

    async def execute_parallel(
        self, requests: list[DelegationRequest]
    ) -> list[SubagentResult]:
        """Run independent subagents concurrently; one read-only failure does not kill siblings."""
        coros = [self.execute_task(req) for req in requests]
        raw = await asyncio.gather(*coros, return_exceptions=True)
        results: list[SubagentResult] = []
        for req, item in zip(requests, raw, strict=True):
            if isinstance(item, SubagentResult):
                results.append(item)
            else:
                results.append(
                    SubagentResult(
                        task_id=req.task_id,
                        agent_id=req.target_agent,
                        agent_version="unknown",
                        run_id="",
                        outcome=DelegatedTaskState.FAILED,
                        errors=(str(item),),
                    )
                )
        return results
