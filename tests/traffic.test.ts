import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  CSV_HEADER,
  decodePolyline,
  generateSlots,
  intervalShares,
  mapFeatures,
  median,
  metricsFor,
  planCalls,
  ratioClass,
  samplesToCsv,
  speeds,
  type Catalog,
  type CollectionConfig,
  type Sample,
} from "../src/lib/traffic.ts";

const root = new URL("../", import.meta.url);
const POLYLINE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@";

function readJson(name: string) {
  return JSON.parse(readFileSync(new URL(name, root), "utf8"));
}

const config = readJson("data/collection.json") as CollectionConfig;

test("half-hour window runs from 07:00 through 02:00", () => {
  const slots = generateSlots();
  assert.equal(slots.length, 39);
  assert.equal(slots[0], "07:00");
  assert.equal(slots.at(-1), "02:00");
  assert.ok(slots.indexOf("23:30") < slots.indexOf("00:00"));
  assert.equal(slots.includes("02:30"), false);
});

test("speeds come only from distance and the two durations", () => {
  const full = speeds(18770, 2867, 2702);
  assert.equal(full.speed, (18770 / 2867) * 3.6);
  assert.equal(full.freeFlow, (18770 / 2702) * 3.6);
  assert.equal(full.ratio, 2867 / 2702);
  assert.equal(ratioClass(full.ratio, config.ratioBands), "free");
  const partial = speeds(18770, 2867, null);
  assert.equal(partial.freeFlow, null);
  assert.equal(partial.ratio, null);
  assert.equal(ratioClass(partial.ratio, config.ratioBands), "unknown");
});

test("median and missing slots are not filled from neighbors", () => {
  assert.equal(median([1, 2, 3, 4]), 2.5);
  assert.equal(median([1, null, 3]), 2);
  assert.equal(median([null]), null);
  const slots = ["07:00", "07:30", "08:00"];
  const samples: Sample[] = [
    {
      segmentId: "a",
      direction: "ab",
      dayKind: "weekday",
      slot: "07:00",
      anchorDate: "2026-12-08",
      departureAt: "2026-12-08T07:00:00+05:30",
      collectedAt: "2026-12-07T00:00:00Z",
      distanceM: 1000,
      durationS: 100,
      staticDurationS: 80,
    },
  ];
  const series = metricsFor(samples, "a", "ab", "weekday", slots);
  assert.equal(series[0].speed, 36);
  assert.equal(series[1].sampleCount, 0);
  assert.equal(series[1].speed, null);
  assert.equal(series[2].speed, null);
  const weekend = metricsFor(samples, "a", "ab", "saturday", slots);
  assert.equal(weekend[0].sampleCount, 0);
});

test("map colors use returned intervals only", () => {
  const catalog: Catalog = {
    segments: [
      {
        id: "road",
        name: "Road",
        areas: ["Fort"],
        alignment: [
          [6.93, 79.85],
          [6.92, 79.86],
        ],
        directions: [
          { id: "ab", label: "ab", origin: { lat: 6.93, lon: 79.85 }, destination: { lat: 6.92, lon: 79.86 }, via: [] },
          { id: "ba", label: "ba", origin: { lat: 6.92, lon: 79.86 }, destination: { lat: 6.93, lon: 79.85 }, via: [] },
        ],
      },
    ],
  };
  const bare = mapFeatures(catalog, [], "weekday", "08:00", config.ratioBands, "both");
  assert.equal(bare.length, 1);
  assert.equal(bare[0].kind, "alignment");
  assert.equal(bare[0].pieces.length, 0);

  const sample: Sample = {
    segmentId: "road",
    direction: "ab",
    dayKind: "weekday",
    slot: "08:00",
    anchorDate: "2026-12-08",
    departureAt: "2026-12-08T08:00:00+05:30",
    collectedAt: "2026-12-07T00:00:00Z",
    distanceM: 18770,
    durationS: 2867,
    staticDurationS: 2702,
    polyline: POLYLINE,
    intervals: [
      { start: 0, end: 2, speed: "NORMAL" },
      { start: 1, end: 3, speed: "TRAFFIC_JAM" },
    ],
  };
  const colored = mapFeatures(catalog, [sample], "weekday", "08:00", config.ratioBands, "slower");
  assert.equal(colored[0].kind, "intervals");
  assert.deepEqual(colored[0].pieces.map((piece) => piece.speed), ["NORMAL", "TRAFFIC_JAM"]);
  const neighbor = mapFeatures(catalog, [sample], "weekday", "08:30", config.ratioBands, "slower");
  assert.equal(neighbor[0].kind, "alignment");
  const decoded = decodePolyline(POLYLINE);
  assert.equal(decoded.length, 3);
  assert.ok(Math.abs(decoded[0][0] - 38.5) < 0.001);
  const shares = intervalShares(
    [
      [0, 0],
      [0.01, 0],
      [0.02, 0],
      [0.03, 0],
    ],
    [
      { start: 0, end: 2, speed: "NORMAL" },
      { start: 2, end: 4, speed: "TRAFFIC_JAM" },
    ],
  );
  assert.ok(shares);
  assert.ok(Math.abs(shares.NORMAL - 2 / 3) < 1e-6);
  assert.equal(shares.SLOW, 0);
});

test("shipped typical samples match the catalogue and the plan fits the free tier", () => {
  const catalog = readJson("data/segments.json") as Catalog;
  const collection = readJson("data/collection.json") as CollectionConfig & { timezone: string };
  const typical = readJson("data/typical.json") as { timezone: string; samples: Sample[] };
  const observed = readJson("data/observed.json") as { samples: Sample[] };
  assert.equal(collection.timezone, "Asia/Colombo");
  assert.equal(typical.timezone, "Asia/Colombo");
  assert.ok(Array.isArray(typical.samples));
  assert.ok(typical.samples.length > 0);
  assert.ok(Array.isArray(observed.samples));

  const slots = generateSlots(collection.windowStart, collection.windowEnd, collection.slotIntervalMinutes);
  assert.equal(slots.length, 39);
  assert.equal(slots[0], "07:00");
  assert.equal(slots.at(-1), "02:00");
  const slotSet = new Set(slots);
  const profiles = new Set(collection.dayProfiles);
  assert.equal(profiles.size, 3);
  assert.ok(profiles.has("weekday") && profiles.has("saturday") && profiles.has("sunday"));
  const directionsBySegment = new Map(
    catalog.segments.map((segment) => [segment.id, new Set(segment.directions.map((direction) => direction.id))]),
  );

  function assertSampleShape(label: string, sample: Sample, index: number) {
    const directions = directionsBySegment.get(sample.segmentId);
    assert.ok(directions, `${label} sample ${index} segmentId ${sample.segmentId}`);
    assert.ok(directions.has(sample.direction), `${label} sample ${index} direction ${sample.direction}`);
    assert.ok(slotSet.has(sample.slot), `${label} sample ${index} slot ${sample.slot}`);
    assert.ok(profiles.has(sample.dayKind), `${label} sample ${index} dayKind ${sample.dayKind}`);
    const { ratio } = speeds(sample.distanceM, sample.durationS, sample.staticDurationS);
    assert.ok(ratio != null && Number.isFinite(ratio) && ratio > 0, `${label} sample ${index} ratio ${String(ratio)}`);
  }

  typical.samples.forEach((sample, index) => assertSampleShape("typical", sample, index));
  observed.samples.forEach((sample, index) => assertSampleShape("observed", sample, index));

  assert.equal(samplesToCsv([], { segments: [] }, generateSlots(), "typical").startsWith(CSV_HEADER), true);
  assert.equal(samplesToCsv([], { segments: [] }, generateSlots(), "typical").trim().split("\n").length, 1);
  const directed = catalog.segments.reduce((sum, segment) => sum + segment.directions.length, 0);
  assert.ok(directed > 0);
  const plan = planCalls(directed, slots, collection);
  assert.ok(plan.typicalEnterprise <= collection.caps.enterpriseMonthly);
  assert.ok(plan.typicalPro <= collection.caps.proMonthly);
  assert.deepEqual(
    collection.peakSlots.filter((slot) => !slots.includes(slot)),
    [],
  );
  for (const segment of catalog.segments) {
    for (const point of segment.alignment) {
      assert.ok(point[0] >= 6.78 && point[0] <= 7.05);
      assert.ok(point[1] >= 79.8 && point[1] <= 80.02);
    }
    for (const direction of segment.directions) {
      assert.ok(direction.via.length <= collection.maxViaPoints);
    }
  }
});
