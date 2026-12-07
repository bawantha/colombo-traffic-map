"""Slot clock, day profiles, and request budget for Asia/Colombo.

No traffic values live here. This only decides when a real API call is allowed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

COLOMBO = ZoneInfo("Asia/Colombo")
UTC = ZoneInfo("UTC")


def generate_slots(start: str = "07:00", end: str = "02:00", step: int = 30) -> list[str]:
    if step <= 0 or step > 12 * 60:
        raise ValueError("slot interval must be a positive number of minutes")
    sh, sm = (int(p) for p in start.split(":"))
    eh, em = (int(p) for p in end.split(":"))
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    if end_m <= start_m:
        end_m += 24 * 60
    slots: list[str] = []
    cursor = start_m
    while cursor <= end_m:
        clock = cursor % (24 * 60)
        slots.append(f"{clock // 60:02d}:{clock % 60:02d}")
        cursor += step
    return slots


def anchor_date(local_dt: datetime):
    """Date the operating window started. 00:00–02:00 belongs to the previous evening."""
    local_dt = local_dt.astimezone(COLOMBO)
    if local_dt.hour * 60 + local_dt.minute < 7 * 60:
        return (local_dt.date() - timedelta(days=1))
    return local_dt.date()


def day_kind_for_date(day) -> str:
    dow = day.weekday()
    if dow <= 4:
        return "weekday"
    if dow == 5:
        return "saturday"
    return "sunday"


def day_kind_for_departure(local_dt: datetime) -> str:
    return day_kind_for_date(anchor_date(local_dt))


def next_anchor(now: datetime, kind: str):
    """Next date of this profile whose 07:00 is still in the future, so every slot can be requested."""
    now = now.astimezone(COLOMBO)
    for offset in range(0, 14):
        cand = now.date() + timedelta(days=offset)
        if day_kind_for_date(cand) != kind:
            continue
        opening = datetime(cand.year, cand.month, cand.day, 7, 0, tzinfo=COLOMBO)
        if opening > now:
            return cand
    raise RuntimeError(f"no future {kind} profile within two weeks of {now.isoformat()}")


def departures_for_anchor(anchor, slots: list[str]) -> list[tuple[str, datetime]]:
    rows = []
    for slot in slots:
        hour, minute = (int(p) for p in slot.split(":"))
        day = anchor + timedelta(days=1) if hour < 7 else anchor
        rows.append((slot, datetime(day.year, day.month, day.day, hour, minute, tzinfo=COLOMBO)))
    return rows


def floor_slot(now: datetime, step: int, slots: list[str]):
    """Current 30-minute bin, or None when that bin is not an operating slot.

    02:10 belongs to the 02:00 bin. 02:40 floors to 02:30, which is outside
    the 07:00–02:00 window, so it returns None.
    """
    now = now.astimezone(COLOMBO)
    minutes = now.hour * 60 + now.minute
    floored = minutes - (minutes % step)
    label = f"{floored // 60:02d}:{floored % 60:02d}"
    if label not in slots:
        return None
    slot_dt = now.replace(hour=floored // 60, minute=floored % 60, second=0, microsecond=0)
    return label, slot_dt


def want_intervals(slot: str, config: dict) -> bool:
    mode = config.get("trafficOnPolyline", "peaks")
    if mode == "all":
        return True
    if mode == "none":
        return False
    return slot in set(config.get("peakSlots") or [])


def plan_calls(directed: int, slots: list[str], config: dict) -> dict:
    profiles = list(config["dayProfiles"])
    enterprise_slots = [slot for slot in slots if want_intervals(slot, config)]
    pro_slots = [slot for slot in slots if slot not in set(enterprise_slots)]
    n = len(profiles)
    typical_enterprise = directed * len(enterprise_slots) * n
    typical_pro = directed * len(pro_slots) * n
    return {
        "directed": directed,
        "slotCount": len(slots),
        "enterpriseSlotCount": len(enterprise_slots),
        "proSlotCount": len(pro_slots),
        "profiles": n,
        "typicalEnterprise": typical_enterprise,
        "typicalPro": typical_pro,
        "typicalTotal": typical_enterprise + typical_pro,
        "observedDayEnterprise": directed * len(enterprise_slots),
        "observedDayPro": directed * len(pro_slots),
        "observedMonthEnterprise": directed * len(enterprise_slots) * 30,
        "observedMonthPro": directed * len(pro_slots) * 30,
    }


def fits(plan: dict, caps: dict, usage: dict | None = None) -> bool:
    usage = usage or {"pro": 0, "enterprise": 0}
    return (
        usage.get("enterprise", 0) + plan["typicalEnterprise"] <= caps["enterpriseMonthly"]
        and usage.get("pro", 0) + plan["typicalPro"] <= caps["proMonthly"]
    )
