"""Schedule (Cron/Interval/One-time), Event (Outbox/Inbox), and Safe Condition Triggers."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import (
    AutomationDefinition,
    MisfirePolicy,
    TriggerOccurrence,
    TriggerType,
)
from .store import AutomationStore

MAX_EVENT_TRIGGER_DEPTH = 3

_TRUSTED_EVENT_SOURCES = frozenset(
    {"commerce-outbox", "approval-service", "transaction-engine", "warehouse-service"}
)

_FALLBACK_TZ_OFFSETS: dict[str, int] = {
    "UTC": 0,
    "ASIA/SHANGHAI": 8,
    "ASIA/TOKYO": 9,
    "AMERICA/NEW_YORK": -5,
    "EUROPE/LONDON": 0,
}


def resolve_timezone(tz_name: str) -> tzinfo:
    """Resolve IANA timezone with clean offline fallback when tzdata is absent on Windows."""
    name = (tz_name or "UTC").strip()
    if name.upper() == "UTC":
        return UTC
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        offset_hours = _FALLBACK_TZ_OFFSETS.get(name.upper(), 0)
        return timezone(timedelta(hours=offset_hours))


def _match_cron_field(expr: str, value: int) -> bool:
    for part in expr.split(","):
        part = part.strip()
        if part == "*":
            return True
        if part.startswith("*/"):
            step = int(part[2:])
            if step > 0 and value % step == 0:
                return True
        elif "-" in part:
            lo_s, hi_s = part.split("-", 1)
            if int(lo_s) <= value <= int(hi_s):
                return True
        elif part.isdigit() and int(part) == value:
            return True
    return False


def cron_matches(cron_expr: str, dt_local: datetime) -> bool:
    """Evaluate a standard 5-field cron expression (min hour dom month dow)."""
    fields = cron_expr.strip().split()
    if len(fields) != 5:
        raise ValueError(f"Invalid 5-field cron expression: {cron_expr!r}")
    minute, hour, dom, month, dow = fields
    # Python weekday(): Monday=0..Sunday=6 -> Cron: Sunday=0, Monday=1..Saturday=6
    cron_dow = (dt_local.weekday() + 1) % 7
    return (
        _match_cron_field(minute, dt_local.minute)
        and _match_cron_field(hour, dt_local.hour)
        and _match_cron_field(dom, dt_local.day)
        and _match_cron_field(month, dt_local.month)
        and _match_cron_field(dow, cron_dow)
    )


class ScheduleTriggerEvaluator:
    """Evaluates cron, interval, and one-time schedules with misfire & stable slot identity."""

    def evaluate(
        self,
        defn: AutomationDefinition,
        *,
        now_utc: datetime,
        last_checked_utc: datetime | None = None,
        max_catch_up: int = 3,
    ) -> list[TriggerOccurrence]:
        cfg = defn.trigger
        if cfg.trigger_type is not TriggerType.SCHEDULE:
            return []

        tz = resolve_timezone(cfg.timezone)
        now_u = now_utc.astimezone(UTC).replace(second=0, microsecond=0)
        slots: list[datetime] = []

        if cfg.run_at_utc:
            target = datetime.fromisoformat(cfg.run_at_utc).astimezone(UTC)
            if target <= now_utc:
                slots.append(target)
        elif cfg.interval_seconds > 0:
            epoch_slot = int(now_utc.timestamp()) // cfg.interval_seconds * cfg.interval_seconds
            slot_dt = datetime.fromtimestamp(epoch_slot, tz=UTC)
            if last_checked_utc is not None and (now_utc - last_checked_utc).total_seconds() > cfg.interval_seconds * 2:
                # Misfire handling for missed intervals
                if defn.misfire_policy is MisfirePolicy.SKIP:
                    slots.append(slot_dt)
                elif defn.misfire_policy is MisfirePolicy.FIRE_ONCE:
                    slots.append(slot_dt)
                else:
                    # BOUNDED_CATCH_UP
                    cur = slot_dt
                    for _ in range(max_catch_up):
                        if cur <= last_checked_utc:
                            break
                        slots.append(cur)
                        cur -= timedelta(seconds=cfg.interval_seconds)
                    slots.reverse()
            else:
                slots.append(slot_dt)
        elif cfg.cron:
            local_now = now_u.astimezone(tz)
            if cron_matches(cfg.cron, local_now):
                slots.append(now_u)
            elif last_checked_utc is not None and defn.misfire_policy is not MisfirePolicy.SKIP:
                # Scan backwards bounded window (up to 60 minutes) for missed cron slots
                probe = now_u - timedelta(minutes=1)
                found_missed: list[datetime] = []
                steps = 0
                while probe > last_checked_utc and steps < 60:
                    if cron_matches(cfg.cron, probe.astimezone(tz)):
                        found_missed.append(probe)
                    probe -= timedelta(minutes=1)
                    steps += 1
                if found_missed:
                    if defn.misfire_policy is MisfirePolicy.FIRE_ONCE:
                        slots.append(found_missed[0])
                    else:
                        slots.extend(reversed(found_missed[:max_catch_up]))

        occurrences: list[TriggerOccurrence] = []
        for slot in slots:
            slot_iso = slot.astimezone(UTC).isoformat()
            dedupe = f"sched:{defn.automation_id}:{defn.version}:{slot_iso}"
            occurrences.append(
                TriggerOccurrence(
                    occurrence_id="occ-" + uuid4().hex[:12],
                    automation_id=defn.automation_id,
                    automation_version=defn.version,
                    trigger_type=TriggerType.SCHEDULE,
                    trigger_source_id=f"schedule:{cfg.cron or cfg.interval_seconds or cfg.run_at_utc}",
                    scheduled_at=slot_iso,
                    observed_at=now_utc.astimezone(UTC).isoformat(),
                    deduplication_key=dedupe,
                )
            )
        return occurrences


class EventTriggerEvaluator:
    """Evaluates trusted business events with Inbox deduplication & loop depth protection."""

    def __init__(self, store: AutomationStore) -> None:
        self.store = store

    def evaluate(
        self,
        defn: AutomationDefinition,
        *,
        event_id: str,
        event_type: str,
        event_source: str,
        tenant_id: str,
        payload: dict[str, Any],
        correlation_id: str = "",
        causation_id: str = "",
        trigger_depth: int = 0,
    ) -> TriggerOccurrence | None:
        if defn.trigger.trigger_type is not TriggerType.EVENT:
            return None
        if defn.tenant_id != tenant_id or defn.trigger.event_type != event_type:
            return None
        if event_source not in _TRUSTED_EVENT_SOURCES:
            raise PermissionError(f"Untrusted event source rejected: {event_source!r}")
        if trigger_depth >= MAX_EVENT_TRIGGER_DEPTH:
            raise RuntimeError(
                f"Event trigger loop depth exceeded ({trigger_depth} >= {MAX_EVENT_TRIGGER_DEPTH})"
            )

        consumer_id = f"automation:{defn.automation_id}"
        if not self.store.record_inbox_event(consumer_id, event_id):
            return None  # Duplicate delivery safely ignored

        now_iso = datetime.now(UTC).isoformat()
        return TriggerOccurrence(
            occurrence_id="occ-" + uuid4().hex[:12],
            automation_id=defn.automation_id,
            automation_version=defn.version,
            trigger_type=TriggerType.EVENT,
            trigger_source_id=f"{event_source}:{event_id}",
            scheduled_at=now_iso,
            observed_at=now_iso,
            deduplication_key=f"evt:{defn.automation_id}:{event_id}",
            input_reference=dict(payload),
            correlation_id=correlation_id or event_id,
            causation_id=causation_id or event_id,
            trigger_depth=trigger_depth + 1,
        )


type ConditionProvider = Callable[[str, int], dict[str, Any] | None]


class ConditionTriggerEvaluator:
    """Evaluates strictly pre-registered deterministic business conditions with cooldowns."""

    def __init__(self, store: AutomationStore) -> None:
        self.store = store
        self._providers: dict[str, ConditionProvider] = {}

    def register_condition(self, condition_type: str, provider: ConditionProvider) -> None:
        self._providers[condition_type] = provider

    def evaluate(
        self, defn: AutomationDefinition, *, now_utc: datetime
    ) -> TriggerOccurrence | None:
        cfg = defn.trigger
        if cfg.trigger_type is not TriggerType.CONDITION:
            return None
        provider = self._providers.get(cfg.condition_type)
        if provider is None:
            raise ValueError(f"Unregistered condition type rejected: {cfg.condition_type!r}")
        matched = provider(defn.tenant_id, cfg.condition_threshold)
        if not matched:
            return None
        cond_key = f"cond:{defn.automation_id}:{cfg.condition_type}"
        if not self.store.check_and_touch_cooldown(
            cond_key, cooldown_seconds=cfg.cooldown_seconds, now=now_utc
        ):
            return None
        now_iso = now_utc.astimezone(UTC).isoformat()
        return TriggerOccurrence(
            occurrence_id="occ-" + uuid4().hex[:12],
            automation_id=defn.automation_id,
            automation_version=defn.version,
            trigger_type=TriggerType.CONDITION,
            trigger_source_id=cond_key,
            scheduled_at=now_iso,
            observed_at=now_iso,
            deduplication_key=f"{cond_key}:{now_iso}",
            input_reference=matched,
        )
