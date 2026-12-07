/** Pure traffic maths. The page renders only what these functions return from stored samples. */

export type DayKind = "weekday" | "saturday" | "sunday";
export type IntervalSpeed = "NORMAL" | "SLOW" | "TRAFFIC_JAM";
export type RatioClass = "free" | "slow" | "heavy" | "jammed" | "unknown";

export type Interval = { start: number; end: number; speed: IntervalSpeed };

export type Sample = {
  segmentId: string;
  direction: string;
  dayKind: DayKind;
  slot: string;
  anchorDate: string;
  departureAt: string;
  collectedAt: string;
  distanceM: number;
  durationS: number;
  staticDurationS: number | null;
  polyline?: string | null;
  intervals?: Interval[];
  sku?: string;
  possibleDetour?: boolean;
};

export type Direction = {
  id: string;
  label: string;
  origin: { lat: number; lon: number; label?: string };
  destination: { lat: number; lon: number; label?: string };
  via: { lat: number; lon: number }[];
};

export type Segment = {
  id: string;
  name: string;
  refs?: string[];
  areas: string[];
  alignmentMeters?: number;
  alignment: [number, number][];
  directions: Direction[];
};

export type Catalog = { segments: Segment[] };

export type Bands = { slow: number; heavy: number; jammed: number };

export type CollectionConfig = {
  windowStart: string;
  windowEnd: string;
  slotIntervalMinutes: number;
  dayProfiles: DayKind[];
  trafficOnPolyline: "peaks" | "all" | "none";
  peakSlots: string[];
  maxViaPoints: number;
  caps: { proMonthly: number; enterpriseMonthly: number };
  publishedFreeMonthly: { pro: number; enterprise: number; note?: string };
  ratioBands: Bands;
};

export type SlotMetrics = {
  slot: string;
  speed: number | null;
  freeFlow: number | null;
  ratio: number | null;
  duration: number | null;
  staticDuration: number | null;
  distance: number | null;
  normalShare: number | null;
  slowShare: number | null;
  jamShare: number | null;
  sampleCount: number;
  dayCount: number;
  hasIntervals: boolean;
  possibleDetour: boolean;
  draw: Sample | null;
};

export type MapFeature = {
  key: string;
  segmentId: string;
  direction: string;
  name: string;
  label: string;
  areas: string[];
  kind: "intervals" | "ratio" | "alignment";
  positions: [number, number][];
  pieces: { positions: [number, number][]; speed: IntervalSpeed }[];
  ratioClass: RatioClass;
  speedKmh: number | null;
  freeFlowKmh: number | null;
  ratio: number | null;
  possibleDetour: boolean;
  sampleCount: number;
};

export const CSV_HEADER =
  "mode,day_kind,slot,segment_id,segment_name,direction,direction_label,areas,median_speed_kmh,median_free_flow_speed_kmh,median_duration_s,median_static_duration_s,median_congestion_ratio,median_distance_m,normal_share,slow_share,jam_share,sample_count,day_count,speed_intervals,possible_detour";

export const INTERVAL_SPEEDS: IntervalSpeed[] = ["NORMAL", "SLOW", "TRAFFIC_JAM"];

export function generateSlots(start = "07:00", end = "02:00", step = 30): string[] {
  const [sh, sm] = start.split(":").map(Number);
  const [eh, em] = end.split(":").map(Number);
  const startM = sh * 60 + sm;
  let endM = eh * 60 + em;
  if (endM <= startM) endM += 24 * 60;
  const slots: string[] = [];
  for (let cursor = startM; cursor <= endM; cursor += step) {
    const clock = cursor % (24 * 60);
    slots.push(`${String(Math.floor(clock / 60)).padStart(2, "0")}:${String(clock % 60).padStart(2, "0")}`);
  }
  return slots;
}

export function decodePolyline(encoded: string): [number, number][] {
  const points: [number, number][] = [];
  let index = 0;
  let lat = 0;
  let lng = 0;
  while (index < encoded.length) {
    let result = 0;
    let shift = 0;
    let byte = 0;
    do {
      byte = encoded.charCodeAt(index++) - 63;
      result |= (byte & 0x1f) << shift;
      shift += 5;
    } while (byte >= 0x20);
    const dlat = result & 1 ? ~(result >> 1) : result >> 1;
    lat += dlat;
    result = 0;
    shift = 0;
    do {
      byte = encoded.charCodeAt(index++) - 63;
      result |= (byte & 0x1f) << shift;
      shift += 5;
    } while (byte >= 0x20);
    const dlng = result & 1 ? ~(result >> 1) : result >> 1;
    lng += dlng;
    points.push([lat / 1e5, lng / 1e5]);
  }
  return points;
}

export function intervalPoints(points: [number, number][], start: number | null, end: number | null): [number, number][] {
  if (start == null || end == null || points.length === 0) return [];
  const s = Math.max(0, start);
  const e = end;
  if (s >= points.length || e <= s) return [];
  const stop = e < points.length ? e + 1 : Math.min(points.length, e);
  return points.slice(s, Math.max(s, Math.min(points.length, stop)));
}

function haversine(a: [number, number], b: [number, number]): number {
  const r = 6371000;
  const p1 = (a[0] * Math.PI) / 180;
  const p2 = (b[0] * Math.PI) / 180;
  const dphi = ((b[0] - a[0]) * Math.PI) / 180;
  const dl = ((b[1] - a[1]) * Math.PI) / 180;
  const x = Math.sin(dphi / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * r * Math.atan2(Math.sqrt(x), Math.sqrt(1 - x));
}

function pathLength(points: [number, number][]): number {
  let total = 0;
  for (let i = 0; i < points.length - 1; i += 1) total += haversine(points[i], points[i + 1]);
  return total;
}

export function intervalShares(points: [number, number][], intervals: Interval[] | undefined): Record<IntervalSpeed, number> | null {
  const totals: Record<IntervalSpeed, number> = { NORMAL: 0, SLOW: 0, TRAFFIC_JAM: 0 };
  let covered = 0;
  for (const interval of intervals ?? []) {
    if (!INTERVAL_SPEEDS.includes(interval.speed)) continue;
    const length = pathLength(intervalPoints(points, interval.start, interval.end));
    totals[interval.speed] += length;
    covered += length;
  }
  if (covered <= 0) return null;
  return {
    NORMAL: totals.NORMAL / covered,
    SLOW: totals.SLOW / covered,
    TRAFFIC_JAM: totals.TRAFFIC_JAM / covered,
  };
}

export function median(values: Array<number | null | undefined>): number | null {
  const xs = values.filter((value): value is number => typeof value === "number" && Number.isFinite(value)).sort((a, b) => a - b);
  if (xs.length === 0) return null;
  const mid = Math.floor(xs.length / 2);
  if (xs.length % 2) return xs[mid];
  return (xs[mid - 1] + xs[mid]) / 2;
}

export function speeds(distanceM: number | null | undefined, durationS: number | null | undefined, staticS: number | null | undefined) {
  const speed = distanceM && durationS && distanceM > 0 && durationS > 0 ? (distanceM / durationS) * 3.6 : null;
  const freeFlow = distanceM && staticS && distanceM > 0 && staticS > 0 ? (distanceM / staticS) * 3.6 : null;
  const ratio = durationS && staticS && durationS > 0 && staticS > 0 ? durationS / staticS : null;
  return { speed, freeFlow, ratio };
}

export function ratioClass(ratio: number | null, bands: Bands): RatioClass {
  if (ratio == null || !Number.isFinite(ratio)) return "unknown";
  if (ratio < bands.slow) return "free";
  if (ratio < bands.heavy) return "slow";
  if (ratio < bands.jammed) return "heavy";
  return "jammed";
}

export function planCalls(directed: number, slots: string[], config: CollectionConfig) {
  const enterpriseSlots = slots.filter((slot) => {
    if (config.trafficOnPolyline === "all") return true;
    if (config.trafficOnPolyline === "none") return false;
    return config.peakSlots.includes(slot);
  });
  const proSlots = slots.filter((slot) => !enterpriseSlots.includes(slot));
  const profiles = config.dayProfiles.length;
  const typicalEnterprise = directed * enterpriseSlots.length * profiles;
  const typicalPro = directed * proSlots.length * profiles;
  return {
    directed,
    slotCount: slots.length,
    enterpriseSlotCount: enterpriseSlots.length,
    proSlotCount: proSlots.length,
    profiles,
    typicalEnterprise,
    typicalPro,
    typicalTotal: typicalEnterprise + typicalPro,
    observedMonthEnterprise: directed * enterpriseSlots.length * 30,
    observedMonthPro: directed * proSlots.length * 30,
  };
}

function sharesFor(sample: Sample): Record<IntervalSpeed, number> | null {
  if (!sample.polyline || !sample.intervals?.length) return null;
  try {
    return intervalShares(decodePolyline(sample.polyline), sample.intervals);
  } catch {
    return null;
  }
}

function pickDraw(group: Sample[]): Sample | null {
  if (group.length === 0) return null;
  const withIntervals = group.filter((sample) => sample.polyline && sample.intervals && sample.intervals.length > 0);
  const pool = withIntervals.length ? withIntervals : group;
  return pool.slice().sort((a, b) => (a.collectedAt < b.collectedAt ? 1 : -1))[0];
}

export function metricsFor(samples: Sample[], segmentId: string, direction: string, dayKind: DayKind, slots: string[]): SlotMetrics[] {
  return slots.map((slot) => {
    const group = samples.filter(
      (sample) => sample.segmentId === segmentId && sample.direction === direction && sample.dayKind === dayKind && sample.slot === slot,
    );
    const derived = group.map((sample) => speeds(sample.distanceM, sample.durationS, sample.staticDurationS));
    const shareRows = group.map(sharesFor).filter((row): row is Record<IntervalSpeed, number> => row != null);
    const days = new Set(group.map((sample) => sample.anchorDate).filter(Boolean));
    return {
      slot,
      speed: median(derived.map((item) => item.speed)),
      freeFlow: median(derived.map((item) => item.freeFlow)),
      ratio: median(derived.map((item) => item.ratio)),
      duration: median(group.map((sample) => sample.durationS)),
      staticDuration: median(group.map((sample) => sample.staticDurationS)),
      distance: median(group.map((sample) => sample.distanceM)),
      normalShare: median(shareRows.map((row) => row.NORMAL)),
      slowShare: median(shareRows.map((row) => row.SLOW)),
      jamShare: median(shareRows.map((row) => row.TRAFFIC_JAM)),
      sampleCount: group.length,
      dayCount: days.size,
      hasIntervals: shareRows.length > 0,
      possibleDetour: group.some((sample) => sample.possibleDetour),
      draw: pickDraw(group),
    };
  });
}

export type RankRow = {
  segmentId: string;
  direction: string;
  name: string;
  label: string;
  areas: string[];
  metrics: SlotMetrics;
};

export function rankSlot(samples: Sample[], catalog: Catalog, dayKind: DayKind, slot: string): RankRow[] {
  const rows: RankRow[] = [];
  for (const segment of catalog.segments) {
    for (const direction of segment.directions) {
      const metrics = metricsFor(samples, segment.id, direction.id, dayKind, [slot])[0];
      if (metrics.ratio == null) continue;
      rows.push({
        segmentId: segment.id,
        direction: direction.id,
        name: segment.name,
        label: direction.label,
        areas: segment.areas,
        metrics,
      });
    }
  }
  return rows.sort((a, b) => (b.metrics.ratio ?? 0) - (a.metrics.ratio ?? 0) || a.name.localeCompare(b.name));
}

export function coverage(samples: Sample[], dayKind: DayKind, slots: string[], directed: number) {
  return slots.map((slot) => {
    const group = samples.filter((sample) => sample.dayKind === dayKind && sample.slot === slot);
    const keys = new Set(group.map((sample) => `${sample.segmentId}|${sample.direction}`));
    const days = new Set(group.map((sample) => sample.anchorDate));
    return { slot, samples: group.length, segments: keys.size, days: days.size, expected: directed };
  });
}

function featureFromSample(segment: Segment, direction: Direction, metrics: SlotMetrics, bands: Bands): MapFeature {
  const base = {
    key: `${segment.id}|${direction.id}`,
    segmentId: segment.id,
    direction: direction.id,
    name: segment.name,
    label: direction.label,
    areas: segment.areas,
    ratioClass: ratioClass(metrics.ratio, bands),
    speedKmh: metrics.speed,
    freeFlowKmh: metrics.freeFlow,
    ratio: metrics.ratio,
    possibleDetour: metrics.possibleDetour,
    sampleCount: metrics.sampleCount,
  };
  const draw = metrics.draw;
  if (draw?.polyline && draw.intervals && draw.intervals.length) {
    try {
      const decoded = decodePolyline(draw.polyline);
      const pieces = draw.intervals
        .filter((interval) => INTERVAL_SPEEDS.includes(interval.speed))
        .map((interval) => ({
          speed: interval.speed,
          positions: intervalPoints(decoded, interval.start, interval.end),
        }))
        .filter((piece) => piece.positions.length >= 2);
      if (pieces.length) {
        return { ...base, kind: "intervals", positions: decoded, pieces };
      }
    } catch {
      /* fall through to the ratio line */
    }
  }
  if (metrics.ratio != null) {
    const positions = draw?.polyline ? safeDecode(draw.polyline) ?? segment.alignment : segment.alignment;
    return { ...base, kind: "ratio", positions, pieces: [] };
  }
  return { ...base, kind: "alignment", positions: segment.alignment, pieces: [], ratioClass: "unknown" };
}

function safeDecode(encoded: string): [number, number][] | null {
  try {
    const points = decodePolyline(encoded);
    return points.length >= 2 ? points : null;
  } catch {
    return null;
  }
}

export function mapFeatures(
  catalog: Catalog,
  samples: Sample[],
  dayKind: DayKind,
  slot: string,
  bands: Bands,
  directionMode: "slower" | "both",
): MapFeature[] {
  const features: MapFeature[] = [];
  for (const segment of catalog.segments) {
    const built = segment.directions.map((direction) => {
      const metrics = metricsFor(samples, segment.id, direction.id, dayKind, [slot])[0];
      return featureFromSample(segment, direction, metrics, bands);
    });
    const measured = built.filter((feature) => feature.kind !== "alignment");
    if (directionMode === "both") {
      if (measured.length === 0) features.push(built[0]);
      else features.push(...measured);
      continue;
    }
    const ranked = measured.slice().sort((a, b) => (b.ratio ?? -1) - (a.ratio ?? -1));
    features.push(ranked[0] ?? built[0]);
  }
  return features.sort((a, b) => (a.ratio ?? -1) - (b.ratio ?? -1));
}

function fmt(value: number | null, digits: number): string {
  if (value == null || !Number.isFinite(value)) return "";
  return value.toFixed(digits);
}

function cell(value: string | number): string {
  const text = String(value);
  if (/[",\n]/.test(text)) return `"${text.replaceAll('"', '""')}"`;
  return text;
}

export function samplesToCsv(samples: Sample[], catalog: Catalog, slots: string[], mode: string): string {
  const lines = [CSV_HEADER];
  const slotIndex = new Map(slots.map((slot, index) => [slot, index]));
  const rows: string[][] = [];
  for (const segment of catalog.segments) {
    for (const direction of segment.directions) {
      for (const dayKind of ["weekday", "saturday", "sunday"] as DayKind[]) {
        for (const metrics of metricsFor(samples, segment.id, direction.id, dayKind, slots)) {
          if (metrics.sampleCount === 0) continue;
          rows.push([
            mode,
            dayKind,
            metrics.slot,
            segment.id,
            segment.name,
            direction.id,
            direction.label,
            segment.areas.join("|"),
            fmt(metrics.speed, 2),
            fmt(metrics.freeFlow, 2),
            fmt(metrics.duration, 1),
            fmt(metrics.staticDuration, 1),
            fmt(metrics.ratio, 3),
            fmt(metrics.distance, 1),
            fmt(metrics.normalShare, 3),
            fmt(metrics.slowShare, 3),
            fmt(metrics.jamShare, 3),
            String(metrics.sampleCount),
            String(metrics.dayCount),
            metrics.hasIntervals ? "yes" : "no",
            metrics.possibleDetour ? "yes" : "no",
            String(slotIndex.get(metrics.slot) ?? 0),
          ]);
        }
      }
    }
  }
  rows.sort((a, b) => a[1].localeCompare(b[1]) || Number(a[21]) - Number(b[21]) || a[4].localeCompare(b[4]) || a[5].localeCompare(b[5]));
  for (const row of rows) lines.push(row.slice(0, 21).map(cell).join(","));
  return lines.join("\n") + "\n";
}
