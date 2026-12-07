"""Turn a segment catalog into Routes API jobs and store only real responses."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aggregate import aggregate_rows, rows_to_csv
from google_routes import build_body, error_message, parse_route_payload, post_compute_routes
from planning import (
    COLOMBO,
    UTC,
    day_kind_for_departure,
    departures_for_anchor,
    floor_slot,
    generate_slots,
    next_anchor,
    plan_calls,
    want_intervals,
)


def empty_document(mode: str) -> dict:
    label = (
        "Google's predicted typical traffic"
        if mode == "typical"
        else "Observed Routes API calls"
    )
    return {
        "schemaVersion": 1,
        "provider": "google_routes",
        "mode": mode,
        "label": label,
        "timezone": "Asia/Colombo",
        "routingPreference": "TRAFFIC_AWARE",
        "generatedAt": None,
        "samples": [],
    }


def sample_key(sample: dict, mode: str) -> str:
    if mode == "observed":
        return f"observed|{sample['segmentId']}|{sample['direction']}|{sample['anchorDate']}|{sample['slot']}"
    return f"typical|{sample['segmentId']}|{sample['direction']}|{sample['departureAt']}"


def directed(catalog: dict) -> list[tuple[dict, dict]]:
    rows = []
    for segment in catalog.get("segments", []):
        for direction in segment.get("directions", []):
            rows.append((segment, direction))
    return rows


def slots_for(config: dict) -> list[str]:
    return generate_slots(config["windowStart"], config["windowEnd"], int(config["slotIntervalMinutes"]))


def typical_jobs(catalog: dict, config: dict, now: datetime) -> list[dict]:
    slots = slots_for(config)
    routing = config.get("routingPreference", "TRAFFIC_AWARE")
    jobs = []
    now = now.astimezone(COLOMBO)
    for profile in config["dayProfiles"]:
        anchor = next_anchor(now, profile)
        for slot, departure in departures_for_anchor(anchor, slots):
            if departure <= now + timedelta(minutes=2):
                continue
            kind = day_kind_for_departure(departure)
            iso = departure.isoformat(timespec="seconds")
            for segment, direction in directed(catalog):
                jobs.append(
                    {
                        "mode": "typical",
                        "segment": segment,
                        "direction": direction,
                        "slot": slot,
                        "dayKind": kind,
                        "anchorDate": anchor.isoformat(),
                        "departureAt": iso,
                        "wantIntervals": want_intervals(slot, config),
                        "routingPreference": routing,
                        "key": f"typical|{segment['id']}|{direction['id']}|{iso}",
                    }
                )
    return jobs


def observed_jobs(catalog: dict, config: dict, now: datetime) -> list[dict]:
    slots = slots_for(config)
    found = floor_slot(now, int(config["slotIntervalMinutes"]), slots)
    if found is None:
        return []
    label, slot_dt = found
    anchor = slot_dt.astimezone(COLOMBO)
    # departureTime cannot be in the past for driving. Tag the bin, send a near-future timestamp.
    sent = (now.astimezone(COLOMBO) + timedelta(seconds=10))
    iso = sent.isoformat(timespec="seconds")
    routing = config.get("routingPreference", "TRAFFIC_AWARE")
    jobs = []
    for segment, direction in directed(catalog):
        jobs.append(
            {
                "mode": "observed",
                "segment": segment,
                "direction": direction,
                "slot": label,
                "dayKind": day_kind_for_departure(anchor),
                "anchorDate": anchor_date_iso(slot_dt),
                "departureAt": iso,
                "wantIntervals": want_intervals(label, config),
                "routingPreference": routing,
                "key": f"observed|{segment['id']}|{direction['id']}|{anchor_date_iso(slot_dt)}|{label}",
            }
        )
    return jobs


def anchor_date_iso(slot_dt: datetime) -> str:
    from planning import anchor_date

    return anchor_date(slot_dt).isoformat()


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_json(path: Path, payload: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n")


def billing_month(now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return now.astimezone(UTC).strftime("%Y-%m")


def usage_for(ledger: dict, month: str) -> dict:
    months = ledger.setdefault("months", {})
    bucket = months.setdefault(month, {"pro": 0, "enterprise": 0})
    bucket.setdefault("pro", 0)
    bucket.setdefault("enterprise", 0)
    return bucket


def pending_jobs(jobs: list[dict], samples: list[dict], errors: list[dict], mode: str) -> list[dict]:
    have = {sample_key(sample, mode) for sample in samples}
    failed = {}
    for err in errors:
        if err.get("status") == 400:
            failed[err.get("key")] = failed.get(err.get("key"), 0) + 1
    kept = []
    for job in jobs:
        if job["key"] in have:
            continue
        if failed.get(job["key"], 0) >= 2:
            continue
        kept.append(job)
    return kept


def _sku(want_intervals: bool) -> str:
    return "enterprise" if want_intervals else "pro"


def run_jobs(jobs, api_key, config, ledger, month, fetch, sleep_s, allow_over, on_call):
    """Returns (samples, errors, stop_reason). stop_reason is None when the list is finished."""
    caps = config["caps"]
    usage = usage_for(ledger, month)
    samples = []
    errors = []
    for index, job in enumerate(jobs, start=1):
        want = job["wantIntervals"]
        if want and usage["enterprise"] + 1 > caps["enterpriseMonthly"] and not allow_over:
            if usage["pro"] + 1 <= caps["proMonthly"]:
                want = False
            else:
                return samples, errors, "cap"
        sku = _sku(want)
        cap = caps["enterpriseMonthly"] if sku == "enterprise" else caps["proMonthly"]
        if usage[sku] + 1 > cap and not allow_over:
            return samples, errors, "cap"
        body = build_body(job["direction"], job["departureAt"], want, job["routingPreference"])
        status, payload = _call(fetch, api_key, body, want)
        usage[sku] = usage.get(sku, 0) + 1
        on_call(sku, status)
        if status in (500, 503):
            time.sleep(2)
            status, payload = _call(fetch, api_key, body, want)
            usage[sku] = usage.get(sku, 0) + 1
            on_call(sku, status)
        if status == 429:
            errors.append(_error(job, status, error_message(payload), want))
            return samples, errors, "rate"
        if status in (401, 403):
            errors.append(_error(job, status, error_message(payload), want))
            return samples, errors, "auth"
        parsed = parse_route_payload(payload) if status == 200 else None
        if parsed is None:
            errors.append(_error(job, status, error_message(payload), want))
        else:
            samples.append(_sample(job, parsed, want))
            print(
                f"{index}/{len(jobs)} {job['mode']} {job['dayKind']} {job['slot']} "
                f"{job['segment']['id']} {job['direction']['id']} {sku} "
                f"{parsed['distanceM']}m {parsed['durationS']:.0f}s"
                + (f" static {parsed['staticDurationS']:.0f}s" if parsed["staticDurationS"] else ""),
                flush=True,
            )
        if sleep_s:
            time.sleep(sleep_s)
    return samples, errors, None


def _call(fetch, api_key, body, want):
    try:
        return fetch(api_key, body, want)
    except Exception as exc:  # network failure before an HTTP status
        return 0, {"error": {"message": str(exc)}}


def _error(job, status, message, want) -> dict:
    return {
        "key": job["key"],
        "status": status,
        "message": message,
        "sku": _sku(want),
        "segmentId": job["segment"]["id"],
        "direction": job["direction"]["id"],
        "slot": job["slot"],
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _sample(job, parsed, want) -> dict:
    alignment = job["segment"].get("alignmentMeters") or 0
    detour = bool(alignment and parsed["distanceM"] > alignment * 1.8)
    return {
        "segmentId": job["segment"]["id"],
        "direction": job["direction"]["id"],
        "dayKind": job["dayKind"],
        "slot": job["slot"],
        "anchorDate": job["anchorDate"],
        "departureAt": job["departureAt"],
        "collectedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "distanceM": parsed["distanceM"],
        "durationS": parsed["durationS"],
        "staticDurationS": parsed["staticDurationS"],
        "polyline": parsed.get("polyline"),
        "intervals": parsed["intervals"] if want else [],
        "sku": _sku(want),
        "possibleDetour": detour,
    }


def merge_samples(existing: list[dict], fresh: list[dict], mode: str) -> list[dict]:
    by_key = {sample_key(sample, mode): sample for sample in existing}
    for sample in fresh:
        by_key[sample_key(sample, mode)] = sample
    return list(by_key.values())


def write_outputs(root: Path, mode: str, document: dict, catalog: dict, config: dict):
    data = root / "data"
    document["generatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds") if document["samples"] else document.get("generatedAt")
    write_json(data / f"{mode}.json", document)
    slots = slots_for(config)
    rows = aggregate_rows(document["samples"], catalog, slots, mode)
    (data / f"{mode}.csv").write_text(rows_to_csv(rows))
    publish(root)


def publish(root: Path):
    dest = root / "public" / "data"
    dest.mkdir(parents=True, exist_ok=True)
    for name in (
        "segments.json",
        "collection.json",
        "typical.json",
        "observed.json",
        "typical.csv",
        "observed.csv",
    ):
        src = root / "data" / name
        if src.exists():
            (dest / name).write_text(src.read_text())


def format_dry_run(plan: dict, config: dict, usage: dict, remaining: int, observed_now: int) -> str:
    caps = config["caps"]
    published = config["publishedFreeMonthly"]
    lines = [
        "Colombo traffic sweep — dry run",
        "No API requests were sent.",
        f"Directed segments: {plan['directed']}",
        f"Slots: {plan['slotCount']} ({config['windowStart']}–{config['windowEnd']} Asia/Colombo, every {config['slotIntervalMinutes']} min)",
        f"Day profiles: {', '.join(config['dayProfiles'])}",
        f"Speed-interval slots (Enterprise, TRAFFIC_ON_POLYLINE): {plan['enterpriseSlotCount']}",
        f"Duration-only slots (Pro, TRAFFIC_AWARE): {plan['proSlotCount']}",
        f"Typical profile Enterprise calls: {plan['typicalEnterprise']}",
        f"Typical profile Pro calls: {plan['typicalPro']}",
        f"Typical profile total calls: {plan['typicalTotal']}",
        f"Configured caps: Enterprise {caps['enterpriseMonthly']} / published free {published['enterprise']}; Pro {caps['proMonthly']} / published free {published['pro']}",
        f"Ledger this UTC month: Enterprise {usage.get('enterprise', 0)}, Pro {usage.get('pro', 0)}",
        f"Typical calls still to make: {remaining}",
    ]
    over_typical = plan["typicalEnterprise"] > caps["enterpriseMonthly"] or plan["typicalPro"] > caps["proMonthly"]
    lines.append(
        "Typical sweep exceeds the configured cap. A real run will refuse until collection.json is smaller or you pass --allow-over-cap."
        if over_typical
        else "Typical sweep fits under the configured caps."
    )
    lines.append(
        f"Observed, one slot right now: {observed_now} calls "
        f"(a full slot is Enterprise {plan['observedDayEnterprise']} plus Pro {plan['observedDayPro']} across the day, not per run)."
    )
    lines.append(
        f"Observed, if cron hits every slot for 30 days: Enterprise {plan['observedMonthEnterprise']}, Pro {plan['observedMonthPro']}."
    )
    if (
        plan["observedMonthEnterprise"] > published["enterprise"]
        or plan["observedMonthPro"] > published["pro"]
    ):
        lines.append(
            "A full month of observed collection does not fit the free tier together with the typical sweep. "
            "The cron stores what it can and stops when the ledger reaches the cap. No speeds are filled in for the missed slots."
        )
    else:
        lines.append("A 30-day observed run fits in the published free tier.")
    return "\n".join(lines) + "\n"


def describe_plan(catalog: dict, config: dict) -> dict:
    return plan_calls(len(directed(catalog)), slots_for(config), config)
