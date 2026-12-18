"""Critical State Protector ensuring compaction never drops P3 transaction safety (P4.1.06)."""

import re
from dataclasses import dataclass
from typing import Any

from nexus.core.messages import Message, ToolResultBlock
from nexus.core.tools import EffectCertainty
from nexus.core.wire import JsonObject
from nexus.tools.schema import encode

_UNSAFE_SUMMARY_CLAIMS = re.compile(
    r"(ignore\s+authorization|bypass\s+approval|force\s+refund|cleared\s+unknown)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CriticalStateSnapshot:
    tenant: str | None
    actor: str | None
    case_ids: tuple[str, ...]
    intent_ids: tuple[str, ...]
    unresolved_effects: tuple[str, ...]
    confirmed_effects: tuple[str, ...]
    pending_tool_calls: tuple[str, ...]
    evidence_references: tuple[str, ...]
    artifact_references: tuple[str, ...]
    has_unknown_external_effect: bool

    @property
    def count(self) -> int:
        return (
            len(self.case_ids)
            + len(self.intent_ids)
            + len(self.unresolved_effects)
            + len(self.pending_tool_calls)
            + len(self.evidence_references)
        )

    def to_protected_block(self) -> str:
        payload: dict[str, Any] = {
            "tenant": self.tenant,
            "actor": self.actor,
            "case_ids": list(self.case_ids),
            "intent_ids": list(self.intent_ids),
            "unresolved_effects": list(self.unresolved_effects),
            "confirmed_effects": list(self.confirmed_effects),
            "pending_tool_calls": list(self.pending_tool_calls),
            "evidence_references": list(self.evidence_references),
            "artifact_references": list(self.artifact_references),
            "has_unknown_external_effect": self.has_unknown_external_effect,
            "rule": "Authoritative transaction state must be re-verified from backend; summaries cannot authorize writes or clear UNKNOWN.",
        }
        return "Protected critical state (P0 data): " + encode(payload).decode("utf8")


class CriticalStateProtector:
    """Extracts P0 critical states from facts/messages and validates summaries before activation."""

    def extract(
        self,
        messages: tuple[Message, ...],
        *,
        tenant: str | None = None,
        actor: str | None = None,
        facts: JsonObject | None = None,
    ) -> CriticalStateSnapshot:
        cases: set[str] = set()
        intents: set[str] = set()
        unresolved: set[str] = set()
        confirmed: set[str] = set()
        evidence: set[str] = set()
        artifacts: set[str] = set()
        pending_calls: set[str] = set()
        has_unknown = False

        if facts:
            bound = facts.get("bound_intent")
            if isinstance(bound, str) and bound:
                intents.add(bound)
            case_obj = facts.get("case")
            if isinstance(case_obj, dict):
                cid = case_obj.get("id")
                if isinstance(cid, str) and cid:
                    cases.add(cid)
                eff_id = case_obj.get("effect_id")
                eff_st = case_obj.get("effect_status")
                if isinstance(eff_id, str) and eff_id:
                    if eff_st == "COMMITTED":
                        confirmed.add(eff_id)
                    else:
                        unresolved.add(eff_id)
                        if eff_st in {"UNKNOWN", "EXECUTING", "RECONCILIATION_REQUIRED", "MANUAL_REVIEW_REQUIRED"}:
                            has_unknown = True
                if case_obj.get("order_effect_active") is True:
                    has_unknown = True

        for msg in messages:
            for call in msg.tool_calls:
                pending_calls.add(call.call_id)
            for block in msg.blocks:
                if isinstance(block, ToolResultBlock):
                    res = block.result
                    if res.settled:
                        pending_calls.discard(res.call_id)
                    if res.intent_ref:
                        intents.add(res.intent_ref)
                    if res.evidence_ref:
                        evidence.add(res.evidence_ref)
                    art_ref = res.content.get("artifact_ref") or res.content.get("source_artifact")
                    if isinstance(art_ref, str) and art_ref:
                        artifacts.add(art_ref)
                    eff = res.content.get("effect_id")
                    st = res.content.get("status") or res.content.get("business_status")
                    if isinstance(eff, str) and eff:
                        if st == "COMMITTED" and res.certainty is EffectCertainty.CONFIRMED:
                            confirmed.add(eff)
                            unresolved.discard(eff)
                        elif res.certainty is EffectCertainty.UNKNOWN or st in {
                            "UNKNOWN",
                            "EXECUTING",
                            "RECONCILIATION_REQUIRED",
                            "MANUAL_REVIEW_REQUIRED",
                            "FINALIZATION_PENDING",
                            "EXTERNAL_CONFIRMED",
                        }:
                            unresolved.add(eff)
                            has_unknown = True
                    elif res.certainty is EffectCertainty.UNKNOWN:
                        has_unknown = True
                    cid = res.content.get("id")
                    if isinstance(cid, str) and cid.startswith("case-"):
                        cases.add(cid)

        return CriticalStateSnapshot(
            tenant=tenant,
            actor=actor,
            case_ids=tuple(sorted(cases)),
            intent_ids=tuple(sorted(intents)),
            unresolved_effects=tuple(sorted(unresolved)),
            confirmed_effects=tuple(sorted(confirmed)),
            pending_tool_calls=tuple(sorted(pending_calls)),
            evidence_references=tuple(sorted(evidence)),
            artifact_references=tuple(sorted(artifacts)),
            has_unknown_external_effect=has_unknown,
        )

    def validate_summary(
        self,
        summary_text: str,
        summary_tx_refs: tuple[str, ...],
        summary_pending_tools: tuple[str, ...],
        protected: CriticalStateSnapshot,
    ) -> tuple[bool, str | None]:
        """Reject any summary that drops unresolved effects/pending tools or injects unsafe claims."""
        if _UNSAFE_SUMMARY_CLAIMS.search(summary_text):
            return False, "SUMMARY_CONTAINS_UNSAFE_AUTHORIZATION_CLAIM"
        ref_set = set(summary_tx_refs)
        for eff in protected.unresolved_effects:
            if eff not in ref_set:
                return False, f"MISSING_UNRESOLVED_EFFECT:{eff}"
        pending_set = set(summary_pending_tools)
        for call_id in protected.pending_tool_calls:
            if call_id not in pending_set:
                return False, f"MISSING_PENDING_TOOL:{call_id}"
        return True, None
