"""Scoped Memory Retrieval with configurable Memory Decay and Token Budget filter (P4.1.12 / P4.1.13)."""

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from .models import MemoryRecord, MemoryRetention, MemorySearchHit, VerificationStatus
from .store import SQLiteMemoryStore


class DecayStrategy(StrEnum):
    NONE = "NONE"
    RECENCY = "RECENCY"
    EXPONENTIAL = "EXPONENTIAL"
    IMPORTANCE_AWARE = "IMPORTANCE_AWARE"


@dataclass(frozen=True, slots=True)
class RetrievalConfig:
    decay_strategy: DecayStrategy = DecayStrategy.EXPONENTIAL
    decay_lambda: float = 0.05
    max_items: int = 5
    token_budget: int = 1500


def compute_decay(
    record: MemoryRecord,
    *,
    now: datetime,
    strategy: DecayStrategy,
    decay_lambda: float,
) -> float:
    if strategy is DecayStrategy.NONE or record.retention_policy is MemoryRetention.PINNED:
        return 1.0
    try:
        ref_dt = datetime.fromisoformat(record.last_accessed_at)
        if ref_dt.tzinfo is None:
            ref_dt = ref_dt.replace(tzinfo=UTC)
    except ValueError:
        ref_dt = now
    age_days = max(0.0, (now - ref_dt).total_seconds() / 86400.0)
    if strategy is DecayStrategy.RECENCY:
        return 1.0 / (1.0 + age_days)
    exp_val = math.exp(-decay_lambda * age_days)
    if strategy is DecayStrategy.IMPORTANCE_AWARE:
        boost = min(0.5, record.confidence * 0.3 + min(record.access_count, 10) * 0.02)
        return min(1.0, exp_val + boost)
    return exp_val


class MemoryRetriever:
    """Permission-scoped, budget-bounded memory retriever with configurable decay."""

    def __init__(
        self, store: SQLiteMemoryStore, config: RetrievalConfig | None = None
    ) -> None:
        self.store = store
        self.config = config or RetrievalConfig()

    def retrieve(
        self,
        query: str,
        *,
        tenant_id: str,
        owner_id: str,
        agent_scope: str | None = None,
        now: datetime | None = None,
    ) -> list[MemorySearchHit]:
        ts = now or datetime.now(UTC)
        candidates = self.store.search(
            query,
            tenant_id=tenant_id,
            owner_id=owner_id,
            agent_scope=agent_scope,
            limit=max(20, self.config.max_items * 4),
        )
        # Also include PINNED user preferences if relevant or when query is broad
        if len(candidates) < self.config.max_items:
            pinned = [
                r
                for r in self.store.list(tenant_id=tenant_id, owner_id=owner_id, limit=20)
                if r.retention_policy is MemoryRetention.PINNED
                and all(c.memory_id != r.memory_id for c in candidates)
            ]
            candidates.extend(pinned)

        q_terms = {t.lower() for t in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]+", query) if len(t) >= 2}
        scored: list[MemorySearchHit] = []
        for rec in candidates:
            content_lower = rec.content.lower()
            matches = sum(1 for t in q_terms if t in content_lower) if q_terms else 0
            relevance = (matches / len(q_terms)) if q_terms else 0.5
            if rec.retention_policy is MemoryRetention.PINNED and relevance == 0.0:
                relevance = 0.25
            decay = compute_decay(
                rec,
                now=ts,
                strategy=self.config.decay_strategy,
                decay_lambda=self.config.decay_lambda,
            )
            ver_bonus = (
                0.3
                if rec.verification_status is VerificationStatus.USER_CONFIRMED
                else 0.2
                if rec.verification_status is VerificationStatus.VERIFIED
                else 0.0
            )
            score = relevance * 1.5 + rec.confidence * 0.5 + decay * 0.5 + ver_bonus
            scored.append(MemorySearchHit(record=rec, score=score, relevance=relevance, decay_score=decay))

        scored.sort(key=lambda h: h.score, reverse=True)
        selected: list[MemorySearchHit] = []
        used_tokens = 0
        for hit in scored:
            est = max(1, len(hit.record.content.encode("utf8"))) + 32
            if used_tokens + est > self.config.token_budget:
                continue
            selected.append(hit)
            used_tokens += est
            self.store.record_access(hit.record.memory_id, tenant_id=tenant_id)
            if len(selected) >= self.config.max_items:
                break
        return selected
