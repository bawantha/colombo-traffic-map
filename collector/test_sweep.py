#!/usr/bin/env python3
"""Unit tests. Mocked Routes responses stay in this file and in temp directories."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from aggregate import median, rows_to_csv, speeds  # noqa: E402
from google_routes import build_body, parse_duration, parse_route_payload  # noqa: E402
from planning import (  # noqa: E402
    COLOMBO,
    anchor_date,
    day_kind_for_departure,
    floor_slot,
    generate_slots,
    next_anchor,
    plan_calls,
)
from polyline import decode_polyline, interval_shares  # noqa: E402
from runner import observed_jobs, pending_jobs, run_jobs, typical_jobs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
POLYLINE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


def mini_config():
    return {
        "timezone": "Asia/Colombo",
        "windowStart": "07:00",
        "windowEnd": "02:00",
        "slotIntervalMinutes": 30,
        "dayProfiles": ["weekday", "saturday", "sunday"],
        "routingPreference": "TRAFFIC_AWARE",
        "trafficOnPolyline": "peaks",
        "peakSlots": ["08:00"],
        "requestPauseSeconds": 0,
        "caps": {"proMonthly": 500, "enterpriseMonthly": 50},
        "publishedFreeMonthly": {"pro": 5000, "enterprise": 1000},
        "ratioBands": {"slow": 1.15, "heavy": 1.4, "jammed": 1.8},
    }


def mini_catalog():
    return {
        "segments": [
            {
                "id": "test-road",
                "name": "Test Road",
                "areas": ["Fort"],
                "alignmentMeters": 1200,
                "alignment": [[6.93, 79.85], [6.92, 79.86]],
                "directions": [
                    {
                        "id": "ab",
                        "label": "Fort → south",
                        "origin": {"lat": 6.93, "lon": 79.85, "label": "Fort"},
                        "destination": {"lat": 6.92, "lon": 79.86, "label": "South"},
                        "via": [{"lat": 6.925, "lon": 79.855}],
                    }
                ],
            }
        ]
    }


def route_payload(with_static=True, with_intervals=True):
    route = {
        "distanceMeters": 18770,
        "duration": "2867s",
        "polyline": {"encodedPolyline": POLYLINE},
    }
    if with_static:
        route["staticDuration"] = "2702s"
    if with_intervals:
        route["travelAdvisory"] = {
            "speedReadingIntervals": [
                {"startPolylinePointIndex": 0, "endPolylinePointIndex": 2, "speed": "NORMAL"},
                {"startPolylinePointIndex": 2, "endPolylinePointIndex": 3, "speed": "SLOW"},
                {"startPolylinePointIndex": 0, "endPolylinePointIndex": 1, "speed": "CRAWLING"},
            ]
        }
    return {"routes": [route]}


class ClockTests(unittest.TestCase):
    def test_window_has_39_half_hour_slots_ending_at_0200(self):
        slots = generate_slots()
        self.assertEqual(len(slots), 39)
        self.assertEqual(slots[0], "07:00")
        self.assertEqual(slots[-1], "02:00")
        self.assertLess(slots.index("23:30"), slots.index("00:00"))
        self.assertNotIn("02:30", slots)
        self.assertNotIn("06:30", slots)

    def test_overnight_belongs_to_the_previous_operating_day(self):
        saturday_0200 = datetime(2026, 12, 12, 2, 0, tzinfo=COLOMBO)
        self.assertEqual(anchor_date(saturday_0200).isoformat(), "2026-12-11")
        self.assertEqual(day_kind_for_departure(saturday_0200), "weekday")
        sunday_0130 = datetime(2026, 12, 13, 1, 30, tzinfo=COLOMBO)
        self.assertEqual(day_kind_for_departure(sunday_0130), "saturday")
        monday_0100 = datetime(2026, 12, 14, 1, 0, tzinfo=COLOMBO)
        self.assertEqual(day_kind_for_departure(monday_0100), "sunday")
        wednesday_0800 = datetime(2026, 12, 9, 8, 0, tzinfo=COLOMBO)
        self.assertEqual(day_kind_for_departure(wednesday_0800), "weekday")

    def test_next_profiles_are_entirely_in_the_future(self):
        now = datetime(2026, 12, 7, 19, 22, tzinfo=COLOMBO)
        self.assertEqual(next_anchor(now, "weekday").isoformat(), "2026-12-08")
        self.assertEqual(next_anchor(now, "saturday").isoformat(), "2026-12-12")
        self.assertEqual(next_anchor(now, "sunday").isoformat(), "2026-12-13")
        early = datetime(2026, 12, 8, 6, 0, tzinfo=COLOMBO)
        self.assertEqual(next_anchor(early, "weekday").isoformat(), "2026-12-08")

    def test_floor_slot_respects_the_window(self):
        slots = generate_slots()
        self.assertIsNone(floor_slot(datetime(2026, 12, 8, 3, 0, tzinfo=COLOMBO), 30, slots))
        self.assertIsNone(floor_slot(datetime(2026, 12, 8, 6, 59, tzinfo=COLOMBO), 30, slots))
        self.assertEqual(floor_slot(datetime(2026, 12, 8, 7, 10, tzinfo=COLOMBO), 30, slots)[0], "07:00")
        self.assertEqual(floor_slot(datetime(2026, 12, 8, 2, 10, tzinfo=COLOMBO), 30, slots)[0], "02:00")
        self.assertIsNone(floor_slot(datetime(2026, 12, 8, 2, 40, tzinfo=COLOMBO), 30, slots))


class ParseTests(unittest.TestCase):
    def test_duration_and_confirmed_colombo_ratio(self):
        self.assertEqual(parse_duration("2867s"), 2867)
        self.assertEqual(parse_duration("3.5s"), 3.5)
        self.assertIsNone(parse_duration(None))
        speed, free, ratio = speeds(18770, 2867, 2702)
        self.assertAlmostEqual(speed, 18770 / 2867 * 3.6)
        self.assertAlmostEqual(free, 18770 / 2702 * 3.6)
        self.assertAlmostEqual(ratio, 2867 / 2702)
        speed, free, ratio = speeds(18770, 2867, None)
        self.assertIsNotNone(speed)
        self.assertIsNone(free)
        self.assertIsNone(ratio)

    def test_parser_drops_unknown_speed_categories_and_empty_routes(self):
        parsed = parse_route_payload(route_payload())
        self.assertEqual(parsed["distanceM"], 18770)
        self.assertEqual([item["speed"] for item in parsed["intervals"]], ["NORMAL", "SLOW"])
        self.assertIsNone(parse_route_payload({"routes": []}))
        self.assertIsNone(parse_route_payload({"routes": [{"distanceMeters": 10}]}))

    def test_polyline_and_interval_shares(self):
        points = decode_polyline(POLYLINE)
        self.assertEqual(len(points), 3)
        self.assertAlmostEqual(points[0][0], 38.5, places=3)
        self.assertAlmostEqual(points[0][1], -120.2, places=3)
        line = [(0.0, 0.0), (0.01, 0.0), (0.02, 0.0), (0.03, 0.0)]
        shares = interval_shares(
            line,
            [
                {"start": 0, "end": 2, "speed": "NORMAL"},
                {"start": 2, "end": 4, "speed": "TRAFFIC_JAM"},
            ],
        )
        self.assertAlmostEqual(shares["NORMAL"], 2 / 3, places=5)
        self.assertAlmostEqual(shares["TRAFFIC_JAM"], 1 / 3, places=5)
        self.assertEqual(shares["SLOW"], 0)
        self.assertIsNone(interval_shares(line, [{"start": 0, "end": 2, "speed": "CRAWLING"}]))

    def test_median_and_csv_do_not_invent_missing_values(self):
        self.assertEqual(median([1, 2, 3, 4]), 2.5)
        self.assertEqual(median([1, None, 3]), 2)
        self.assertIsNone(median([None]))
        text = rows_to_csv([])
        self.assertTrue(text.startswith("mode,day_kind,slot,"))
        self.assertEqual(text.count("\n"), 1)


class BudgetTests(unittest.TestCase):
    def test_formula(self):
        slots = generate_slots()
        config = json.loads((ROOT / "data" / "collection.json").read_text())
        plan = plan_calls(30, slots, config)
        self.assertEqual(plan["enterpriseSlotCount"], 9)
        self.assertEqual(plan["proSlotCount"], 30)
        self.assertEqual(plan["typicalEnterprise"], 30 * 9 * 3)
        self.assertEqual(plan["typicalPro"], 30 * 30 * 3)
        self.assertLessEqual(plan["typicalEnterprise"], config["caps"]["enterpriseMonthly"])
        self.assertLessEqual(plan["typicalPro"], config["caps"]["proMonthly"])

    def test_shipped_catalog_fits_and_samples_have_valid_shape(self):
        segments_path = ROOT / "data" / "segments.json"
        if not segments_path.exists():
            self.skipTest("segments not built yet")
        catalog = json.loads(segments_path.read_text())
        config = json.loads((ROOT / "data" / "collection.json").read_text())
        typical = json.loads((ROOT / "data" / "typical.json").read_text())
        observed = json.loads((ROOT / "data" / "observed.json").read_text())
        self.assertEqual(config["timezone"], "Asia/Colombo")
        self.assertEqual(typical["timezone"], "Asia/Colombo")
        slots = generate_slots(config["windowStart"], config["windowEnd"], config["slotIntervalMinutes"])
        self.assertEqual(len(slots), 39)
        self.assertEqual(slots[0], "07:00")
        self.assertEqual(slots[-1], "02:00")
        slot_set = set(slots)
        profiles = set(config["dayProfiles"])
        self.assertEqual(profiles, {"weekday", "saturday", "sunday"})
        known = {seg["id"]: {direction["id"] for direction in seg["directions"]} for seg in catalog["segments"]}

        def check(label, samples):
            self.assertIsInstance(samples, list)
            for index, sample in enumerate(samples):
                segment_id = sample.get("segmentId")
                self.assertIn(segment_id, known, f"{label} sample {index} segmentId {segment_id}")
                direction = sample.get("direction")
                self.assertIn(direction, known[segment_id], f"{label} sample {index} direction {direction}")
                slot = sample.get("slot")
                self.assertIn(slot, slot_set, f"{label} sample {index} slot {slot}")
                day_kind = sample.get("dayKind")
                self.assertIn(day_kind, profiles, f"{label} sample {index} dayKind {day_kind}")
                _, _, ratio = speeds(sample.get("distanceM"), sample.get("durationS"), sample.get("staticDurationS"))
                self.assertIsNotNone(ratio, f"{label} sample {index} ratio missing")
                self.assertTrue(math.isfinite(ratio), f"{label} sample {index} ratio {ratio}")
                self.assertGreater(ratio, 0, f"{label} sample {index} ratio {ratio}")

        self.assertGreater(len(typical["samples"]), 0)
        check("typical", typical["samples"])
        check("observed", observed["samples"])

        directed = sum(len(seg["directions"]) for seg in catalog["segments"])
        self.assertGreater(directed, 0)
        plan = plan_calls(directed, slots, config)
        self.assertLessEqual(plan["typicalEnterprise"], config["caps"]["enterpriseMonthly"])
        self.assertLessEqual(plan["typicalPro"], config["caps"]["proMonthly"])
        for seg in catalog["segments"]:
            lats = [point[0] for point in seg["alignment"]]
            lons = [point[1] for point in seg["alignment"]]
            self.assertGreaterEqual(min(lats), 6.78)
            self.assertLessEqual(max(lats), 7.05)
            self.assertGreaterEqual(min(lons), 79.80)
            self.assertLessEqual(max(lons), 80.02)
            for direction in seg["directions"]:
                self.assertLessEqual(len(direction["via"]), config["maxViaPoints"])
                self.assertGreaterEqual(direction["origin"]["lat"], 6.78)
                self.assertLessEqual(direction["origin"]["lat"], 7.05)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "data").mkdir()
        (self.tmp / "data" / "collection.json").write_text(json.dumps(mini_config()))
        (self.tmp / "data" / "segments.json").write_text(json.dumps(mini_catalog()))
        (self.tmp / "data" / "typical.json").write_text(json.dumps({"schemaVersion": 1, "mode": "typical", "samples": [], "generatedAt": None}))
        (self.tmp / "data" / "observed.json").write_text(json.dumps({"schemaVersion": 1, "mode": "observed", "samples": [], "generatedAt": None}))
        self.old = sweep.ROOT
        sweep.ROOT = self.tmp
        self.calls = []

    def tearDown(self):
        sweep.ROOT = self.old

    def fetch(self, api_key, body, want):
        self.calls.append({"want": want, "departure": body["departureTime"], "vias": len(body["intermediates"])})
        return 200, route_payload(with_intervals=want)

    def test_dry_run_prints_counts_and_sends_nothing(self):
        before = (self.tmp / "data" / "typical.json").read_text()
        code = sweep.main(["--dry-run"], now=datetime(2026, 12, 7, 19, 22, tzinfo=COLOMBO), fetch=self.fetch)
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [])
        text = sweep.dry_run_text(self.tmp, datetime(2026, 12, 7, 19, 22, tzinfo=COLOMBO))
        self.assertIn("No API requests were sent.", text)
        self.assertIn("Directed segments: 1", text)
        self.assertEqual((self.tmp / "data" / "typical.json").read_text(), before)

    def test_typical_run_stores_only_parsed_routes_and_skips_on_second_pass(self):
        os.environ["GOOGLE_MAPS_API_KEY"] = "test-key-not-real"
        now = datetime(2026, 12, 7, 19, 22, tzinfo=COLOMBO)
        code = sweep.main(["--mode", "typical"], now=now, fetch=self.fetch)
        self.assertEqual(code, 0)
        self.assertGreater(len(self.calls), 0)
        # One via point was sent, and peak slots asked for intervals.
        self.assertTrue(any(call["want"] for call in self.calls))
        self.assertTrue(all(call["vias"] == 1 for call in self.calls))
        document = json.loads((self.tmp / "data" / "typical.json").read_text())
        self.assertEqual(len(document["samples"]), len(self.calls))
        self.assertTrue(all(sample["durationS"] == 2867 for sample in document["samples"]))
        self.assertNotIn("test-key-not-real", json.dumps(document))
        peak = [sample for sample in document["samples"] if sample["slot"] == "08:00"]
        self.assertTrue(peak and peak[0]["intervals"])
        off = [sample for sample in document["samples"] if sample["slot"] == "10:00"]
        self.assertTrue(off and off[0]["intervals"] == [])
        sent = len(self.calls)
        code = sweep.main(["--mode", "typical"], now=now, fetch=self.fetch)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.calls), sent)

    def test_missing_duration_is_not_stored(self):
        def fetch(api_key, body, want):
            self.calls.append(1)
            return 200, {"routes": [{"distanceMeters": 100}]}

        config = mini_config()
        catalog = mini_catalog()
        jobs = typical_jobs(catalog, config, datetime(2026, 12, 7, 19, 22, tzinfo=COLOMBO))[:1]
        ledger = {"months": {}}
        samples, errors, stop = run_jobs(jobs, "k", config, ledger, "2026-12", fetch, 0, False, lambda *args: None)
        self.assertEqual(samples, [])
        self.assertEqual(len(errors), 1)
        self.assertIsNone(stop)

    def test_cap_blocks_the_call(self):
        def fetch(api_key, body, want):
            raise AssertionError("should not call")

        config = mini_config()
        config["caps"] = {"proMonthly": 0, "enterpriseMonthly": 0}
        jobs = observed_jobs(mini_catalog(), config, datetime(2026, 12, 8, 8, 5, tzinfo=COLOMBO))
        self.assertEqual(len(jobs), 1)
        samples, errors, stop = run_jobs(jobs, "k", config, {"months": {}}, "2026-12", fetch, 0, False, lambda *args: None)
        self.assertEqual(samples, [])
        self.assertEqual(stop, "cap")

    def test_observed_outside_window_makes_no_jobs(self):
        jobs = observed_jobs(mini_catalog(), mini_config(), datetime(2026, 12, 8, 4, 0, tzinfo=COLOMBO))
        self.assertEqual(jobs, [])

    def test_body_uses_traffic_aware_and_optional_intervals(self):
        direction = mini_catalog()["segments"][0]["directions"][0]
        plain = build_body(direction, "2026-12-08T08:00:00+05:30", False, "TRAFFIC_AWARE")
        rich = build_body(direction, "2026-12-08T08:00:00+05:30", True, "TRAFFIC_AWARE")
        self.assertEqual(plain["routingPreference"], "TRAFFIC_AWARE")
        self.assertNotIn("extraComputations", plain)
        self.assertEqual(rich["extraComputations"], ["TRAFFIC_ON_POLYLINE"])
        self.assertTrue(plain["intermediates"][0]["via"])

    def test_pending_skips_existing_keys(self):
        now = datetime(2026, 12, 7, 19, 22, tzinfo=COLOMBO)
        jobs = typical_jobs(mini_catalog(), mini_config(), now)
        sample = {
            "segmentId": jobs[0]["segment"]["id"],
            "direction": jobs[0]["direction"]["id"],
            "departureAt": jobs[0]["departureAt"],
        }
        kept = pending_jobs(jobs, [sample], [], "typical")
        self.assertEqual(len(kept), len(jobs) - 1)


if __name__ == "__main__":
    unittest.main()
