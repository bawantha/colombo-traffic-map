"""Median aggregation and CSV rows. Null stays null — missing slots are not filled."""

from __future__ import annotations

import math

from polyline import decode_polyline, interval_shares

CSV_HEADER = (
    "mode,day_kind,slot,segment_id,segment_name,direction,direction_label,areas,"
    "median_speed_kmh,median_free_flow_speed_kmh,median_duration_s,median_static_duration_s,"
    "median_congestion_ratio,median_distance_m,normal_share,slow_share,jam_share,"
    "sample_count,day_count,speed_intervals,possible_detour"
)


def median(values) -> float | None:
    xs = sorted(v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v))
    if not xs:
        return None
    mid = len(xs) // 2
    if len(xs) % 2:
        return float(xs[mid])
    return (float(xs[mid - 1]) + float(xs[mid])) / 2


def speeds(distance_m, duration_s, static_s):
    speed = None
    free = None
    ratio = None
    if isinstance(distance_m, (int, float)) and isinstance(duration_s, (int, float)) and duration_s > 0 and distance_m > 0:
        speed = distance_m / duration_s * 3.6
    if isinstance(distance_m, (int, float)) and isinstance(static_s, (int, float)) and static_s > 0 and distance_m > 0:
        free = distance_m / static_s * 3.6
    if isinstance(duration_s, (int, float)) and isinstance(static_s, (int, float)) and duration_s > 0 and static_s > 0:
        ratio = duration_s / static_s
    return speed, free, ratio


def ratio_class(ratio, bands: dict) -> str:
    if ratio is None or not math.isfinite(ratio):
        return "unknown"
    if ratio < bands["slow"]:
        return "free"
    if ratio < bands["heavy"]:
        return "slow"
    if ratio < bands["jammed"]:
        return "heavy"
    return "jammed"


def _fmt(value, digits):
    if value is None:
        return ""
    return f"{value:.{digits}f}"


def _csv_cell(value) -> str:
    text = "" if value is None else str(value)
    if any(ch in text for ch in ",\"\n"):
        return '"' + text.replace('"', '""') + '"'
    return text


def aggregate_rows(samples: list[dict], catalog: dict, slots: list[str], mode: str) -> list[dict]:
    segments = {seg["id"]: seg for seg in catalog.get("segments", [])}
    slot_index = {slot: i for i, slot in enumerate(slots)}
    groups: dict[tuple, list] = {}
    for sample in samples:
        key = (sample["segmentId"], sample["direction"], sample["dayKind"], sample["slot"])
        groups.setdefault(key, []).append(sample)
    rows = []
    for key, group in groups.items():
        segment_id, direction, day_kind, slot = key
        seg = segments.get(segment_id, {})
        meta = next((item for item in seg.get("directions", []) if item["id"] == direction), {})
        derived = [speeds(s.get("distanceM"), s.get("durationS"), s.get("staticDurationS")) for s in group]
        share_rows = []
        for sample in group:
            if not sample.get("intervals") or not sample.get("polyline"):
                continue
            try:
                points = decode_polyline(sample["polyline"])
            except Exception:
                continue
            shares = interval_shares(points, sample["intervals"])
            if shares:
                share_rows.append(shares)
        days = sorted({s.get("anchorDate") for s in group if s.get("anchorDate")})
        rows.append(
            {
                "mode": mode,
                "dayKind": day_kind,
                "slot": slot,
                "segmentId": segment_id,
                "segmentName": seg.get("name", segment_id),
                "direction": direction,
                "directionLabel": meta.get("label", direction),
                "areas": "|".join(seg.get("areas") or []),
                "medianSpeedKmh": median([item[0] for item in derived]),
                "medianFreeFlowKmh": median([item[1] for item in derived]),
                "medianDurationS": median([s.get("durationS") for s in group]),
                "medianStaticDurationS": median([s.get("staticDurationS") for s in group]),
                "medianRatio": median([item[2] for item in derived]),
                "medianDistanceM": median([s.get("distanceM") for s in group]),
                "normalShare": median([s["NORMAL"] for s in share_rows]),
                "slowShare": median([s["SLOW"] for s in share_rows]),
                "jamShare": median([s["TRAFFIC_JAM"] for s in share_rows]),
                "sampleCount": len(group),
                "dayCount": len(days),
                "speedIntervals": bool(share_rows),
                "possibleDetour": any(bool(s.get("possibleDetour")) for s in group),
                "_slotIndex": slot_index.get(slot, 999),
            }
        )
    rows.sort(key=lambda row: (row["dayKind"], row["_slotIndex"], row["segmentName"], row["direction"]))
    return rows


def rows_to_csv(rows: list[dict]) -> str:
    lines = [CSV_HEADER]
    for row in rows:
        cells = [
            row["mode"],
            row["dayKind"],
            row["slot"],
            row["segmentId"],
            row["segmentName"],
            row["direction"],
            row["directionLabel"],
            row["areas"],
            _fmt(row["medianSpeedKmh"], 2),
            _fmt(row["medianFreeFlowKmh"], 2),
            _fmt(row["medianDurationS"], 1),
            _fmt(row["medianStaticDurationS"], 1),
            _fmt(row["medianRatio"], 3),
            _fmt(row["medianDistanceM"], 1),
            _fmt(row["normalShare"], 3),
            _fmt(row["slowShare"], 3),
            _fmt(row["jamShare"], 3),
            row["sampleCount"],
            row["dayCount"],
            "yes" if row["speedIntervals"] else "no",
            "yes" if row["possibleDetour"] else "no",
        ]
        lines.append(",".join(_csv_cell(cell) for cell in cells))
    return "\n".join(lines) + "\n"
