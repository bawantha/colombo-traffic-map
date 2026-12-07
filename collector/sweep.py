#!/usr/bin/env python3
"""Collect Colombo road traffic from the Google Routes API.

Standalone: Python 3.11+ standard library only.

    python3 collector/sweep.py --dry-run
    python3 collector/sweep.py --mode typical
    python3 collector/sweep.py --mode observed
    python3 collector/sweep.py --status

The key is read from GOOGLE_MAPS_API_KEY or from a .env file in the repo root.
It is never written into the data files.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from google_routes import post_compute_routes  # noqa: E402
from planning import UTC  # noqa: E402
from runner import (  # noqa: E402
    billing_month,
    describe_plan,
    empty_document,
    format_dry_run,
    load_json,
    merge_samples,
    observed_jobs,
    pending_jobs,
    publish,
    run_jobs,
    typical_jobs,
    usage_for,
    write_json,
    write_outputs,
)


def load_env(root: Path):
    for name in (".env.local", ".env"):
        path = root / name
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_catalog(root: Path) -> dict:
    path = root / "data" / "segments.json"
    if not path.exists():
        raise SystemExit(f"Missing {path}. Build alignments with: python3 collector/build_segments.py")
    return json.loads(path.read_text())


def load_config(root: Path) -> dict:
    return json.loads((root / "data" / "collection.json").read_text())


def load_ledger(root: Path) -> dict:
    return load_json(root / "data" / "ledger.json", {"months": {}})


def save_ledger(root: Path, ledger: dict):
    write_json(root / "data" / "ledger.json", ledger)


def load_mode(root: Path, mode: str) -> dict:
    path = root / "data" / f"{mode}.json"
    document = load_json(path, empty_document(mode))
    document.setdefault("samples", [])
    document["mode"] = mode
    return document


def load_errors(root: Path, mode: str) -> list:
    payload = load_json(root / "data" / f"{mode}-errors.json", {"errors": []})
    return list(payload.get("errors") or [])


def save_errors(root: Path, mode: str, errors: list):
    write_json(root / "data" / f"{mode}-errors.json", {"errors": errors})


def status_text(root: Path) -> str:
    config = load_config(root)
    catalog = load_catalog(root)
    plan = describe_plan(catalog, config)
    ledger = load_ledger(root)
    usage = usage_for(ledger, billing_month())
    lines = [
        f"Directed segments: {plan['directed']}",
        f"Typical plan: Enterprise {plan['typicalEnterprise']}, Pro {plan['typicalPro']}",
        f"Ledger {billing_month()} UTC: Enterprise {usage['enterprise']}, Pro {usage['pro']}",
    ]
    for mode in ("typical", "observed"):
        document = load_mode(root, mode)
        samples = document["samples"]
        lines.append(f"{mode}: {len(samples)} samples, generatedAt={document.get('generatedAt')}")
        counts: dict[tuple, int] = {}
        for sample in samples:
            key = (sample.get("dayKind"), sample.get("slot"))
            counts[key] = counts.get(key, 0) + 1
        for key in sorted(counts):
            lines.append(f"  {key[0]} {key[1]}: {counts[key]}")
    return "\n".join(lines) + "\n"


def dry_run_text(root: Path, now: datetime) -> str:
    config = load_config(root)
    catalog = load_catalog(root)
    plan = describe_plan(catalog, config)
    usage = usage_for(load_ledger(root), billing_month(now))
    typical = pending_jobs(typical_jobs(catalog, config, now), load_mode(root, "typical")["samples"], load_errors(root, "typical"), "typical")
    observed = pending_jobs(observed_jobs(catalog, config, now), load_mode(root, "observed")["samples"], load_errors(root, "observed"), "observed")
    return format_dry_run(plan, config, usage, len(typical), len(observed))


def execute_mode(root: Path, mode: str, now: datetime, allow_over: bool, fetch) -> int:
    config = load_config(root)
    catalog = load_catalog(root)
    api_key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    document = load_mode(root, mode)
    errors = load_errors(root, mode)
    jobs = typical_jobs(catalog, config, now) if mode == "typical" else observed_jobs(catalog, config, now)
    if mode == "observed" and not jobs:
        print("Outside the collection window (07:00–02:00 Asia/Colombo). No API requests were sent.")
        return 0
    todo = pending_jobs(jobs, document["samples"], errors, mode)
    enterprise_needed = sum(1 for job in todo if job["wantIntervals"])
    pro_needed = len(todo) - enterprise_needed
    usage = usage_for(load_ledger(root), billing_month(now))
    if mode == "typical" and not allow_over:
        if (
            usage.get("enterprise", 0) + enterprise_needed > config["caps"]["enterpriseMonthly"]
            or usage.get("pro", 0) + pro_needed > config["caps"]["proMonthly"]
        ):
            print(dry_run_text(root, now), end="")
            print("Refusing the typical sweep: the calls still to make do not fit under data/collection.json caps. No API requests were sent.")
            return 1
    if not api_key:
        print("GOOGLE_MAPS_API_KEY is not set. No API requests were sent.", file=sys.stderr)
        return 1
    if not todo:
        print(f"Nothing to collect for {mode}. Existing samples were kept.")
        write_outputs(root, mode, document, catalog, config)
        return 0
    ledger = load_ledger(root)
    month = billing_month(now)

    def on_call(sku, status):
        save_ledger(root, ledger)

    fresh, new_errors, stop = run_jobs(
        todo,
        api_key,
        config,
        ledger,
        month,
        fetch,
        float(config.get("requestPauseSeconds") or 0),
        allow_over,
        on_call,
    )
    document["samples"] = merge_samples(document["samples"], fresh, mode)
    errors.extend(new_errors)
    save_ledger(root, ledger)
    save_errors(root, mode, errors)
    write_outputs(root, mode, document, catalog, config)
    print(f"Stored {len(fresh)} new {mode} samples. File: data/{mode}.json")
    if stop == "cap":
        print("Stopped at the monthly cap. Slots that were not requested stay empty.")
        return 0
    if stop == "rate":
        print("Stopped on HTTP 429. Re-run later; finished slots will be skipped.", file=sys.stderr)
        return 2
    if stop == "auth":
        print("Stopped: the API key was rejected. No further requests were sent.", file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None, now: datetime | None = None, fetch=post_compute_routes) -> int:
    parser = argparse.ArgumentParser(description="Collect Google Routes traffic for Colombo roads.")
    parser.add_argument("--mode", choices=("typical", "observed"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--allow-over-cap", action="store_true", help="Permit calls past the free-tier caps in data/collection.json. You will be billed.")
    args = parser.parse_args(argv)
    load_env(ROOT)
    clock = now or datetime.now(UTC)
    if args.status:
        print(status_text(ROOT), end="")
        return 0
    if args.dry_run or not args.mode:
        print(dry_run_text(ROOT, clock), end="")
        if not args.mode:
            if not args.dry_run:
                print("Pass --mode typical or --mode observed to send requests. Nothing was sent.")
            return 0
        return 0
    return execute_mode(ROOT, args.mode, clock, args.allow_over_cap, fetch)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted. Samples stored so far were kept.", file=sys.stderr)
        raise SystemExit(130)
