"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import { SidePanel } from "@/components/SidePanel";
import { TimeControl } from "@/components/TimeControl";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  coverage,
  generateSlots,
  mapFeatures,
  metricsFor,
  planCalls,
  rankSlot,
  samplesToCsv,
  type Catalog,
  type CollectionConfig,
  type DayKind,
  type Sample,
} from "@/lib/traffic";

const TrafficMap = dynamic(() => import("@/components/TrafficMap"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading the Colombo map…</div>,
});

type Store = {
  schemaVersion: number;
  mode: "typical" | "observed";
  label: string;
  generatedAt: string | null;
  samples: Sample[];
};

const DAY_LABEL: Record<DayKind, string> = {
  weekday: "Weekday",
  saturday: "Saturday",
  sunday: "Sunday",
};

export function TrafficDesk() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [config, setConfig] = useState<CollectionConfig | null>(null);
  const [typical, setTypical] = useState<Store | null>(null);
  const [observed, setObserved] = useState<Store | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"typical" | "observed">("typical");
  const [dayKind, setDayKind] = useState<DayKind>("weekday");
  const [index, setIndex] = useState(2);
  const [playing, setPlaying] = useState(false);
  const [area, setArea] = useState("all");
  const [directionMode, setDirectionMode] = useState<"slower" | "both">("slower");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      fetch("/data/segments.json").then((res) => res.json()),
      fetch("/data/collection.json").then((res) => res.json()),
      fetch("/data/typical.json").then((res) => res.json()),
      fetch("/data/observed.json").then((res) => res.json()),
    ])
      .then(([segments, collection, typicalFile, observedFile]) => {
        if (cancelled) return;
        setCatalog(segments);
        setConfig(collection);
        setTypical(typicalFile);
        setObserved(observedFile);
      })
      .catch(() => {
        if (!cancelled) setError("The data files could not be loaded. Run npm run dev or npm run build so data/ is copied into the site.");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const slots = useMemo(
    () => (config ? generateSlots(config.windowStart, config.windowEnd, config.slotIntervalMinutes) : generateSlots()),
    [config],
  );
  const slot = slots[index] ?? slots[0] ?? "07:00";
  const store = mode === "typical" ? typical : observed;
  const samples = useMemo(() => store?.samples ?? [], [store]);
  const empty = samples.length === 0;

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      setIndex((current) => (current + 1) % slots.length);
    }, 900);
    return () => window.clearInterval(timer);
  }, [playing, slots.length]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "SELECT" || target.tagName === "TEXTAREA")) return;
      if (event.key === "ArrowRight") setIndex((current) => Math.min(slots.length - 1, current + 1));
      if (event.key === "ArrowLeft") setIndex((current) => Math.max(0, current - 1));
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [slots.length]);

  const areas = useMemo(() => {
    const names = new Set<string>();
    catalog?.segments.forEach((segment) => segment.areas.forEach((areaName) => names.add(areaName)));
    return Array.from(names).sort();
  }, [catalog]);

  const features = useMemo(() => {
    if (!catalog || !config) return [];
    const all = mapFeatures(catalog, samples, dayKind, slot, config.ratioBands, directionMode);
    if (area === "all") return all;
    return all.filter((feature) => feature.areas.includes(area));
  }, [catalog, config, samples, dayKind, slot, directionMode, area]);

  const selected = useMemo(() => {
    if (!catalog) return null;
    if (selectedKey) {
      const [segmentId, direction] = selectedKey.split("|");
      const segment = catalog.segments.find((item) => item.id === segmentId);
      if (segment) return { segment, direction };
    }
    return null;
  }, [catalog, selectedKey]);

  const series = useMemo(() => {
    if (!selected) return [];
    return metricsFor(samples, selected.segment.id, selected.direction, dayKind, slots);
  }, [samples, selected, dayKind, slots]);

  const ranking = useMemo(() => {
    if (!catalog) return [];
    return rankSlot(samples, catalog, dayKind, slot).filter((row) => area === "all" || row.areas.includes(area));
  }, [catalog, samples, dayKind, slot, area]);

  const cover = useMemo(() => {
    const directed = catalog?.segments.reduce((sum, segment) => sum + segment.directions.length, 0) ?? 0;
    return coverage(samples, dayKind, slots, directed);
  }, [catalog, samples, dayKind, slots]);

  const plan = useMemo(() => {
    if (!catalog || !config) return null;
    const directed = catalog.segments.reduce((sum, segment) => sum + segment.directions.length, 0);
    return planCalls(directed, slots, config);
  }, [catalog, config, slots]);

  function downloadCsv() {
    if (!catalog || !store) return;
    const csv = samplesToCsv(samples, catalog, slots, mode);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${mode}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (error) {
    return <main className="state-page">{error}</main>;
  }
  if (!catalog || !config || !typical || !observed || !plan) {
    return <main className="state-page">Loading the road catalogue…</main>;
  }

  const filled = cover.filter((cell) => cell.samples > 0).length;
  const active = mode === "typical" ? typical : observed;

  return (
    <main className="desk">
      <header className="topbar">
        <div>
          <p className="eyebrow">Colombo routing study</p>
          <h1>Traffic desk</h1>
        </div>
        <div className="mode-switch" role="tablist" aria-label="Data mode">
          <button type="button" role="tab" aria-selected={mode === "typical"} className={mode === "typical" ? "on" : ""} onClick={() => setMode("typical")}>
            Typical profile
          </button>
          <button type="button" role="tab" aria-selected={mode === "observed"} className={mode === "observed" ? "on" : ""} onClick={() => setMode("observed")}>
            Observed
          </button>
        </div>
        <div className="day-switch">
          {(["weekday", "saturday", "sunday"] as DayKind[]).map((kind) => (
            <button key={kind} type="button" className={dayKind === kind ? "on" : ""} onClick={() => setDayKind(kind)}>
              {DAY_LABEL[kind]}
            </button>
          ))}
        </div>
        <div className="top-meta">
          <Badge>{active.label}</Badge>
          <Badge>
            {filled}/{slots.length} slots with samples
          </Badge>
          <Button type="button" variant="outline" size="sm" onClick={downloadCsv}>
            Download CSV
          </Button>
        </div>
      </header>

      <div className="stage">
        <div className="map-wrap">
          <TrafficMap features={features} selectedKey={selectedKey} onSelect={setSelectedKey} />
          <div className="legend">
            <p>Google speed intervals</p>
            <ul>
              <li><i className="swatch normal" /> Normal</li>
              <li><i className="swatch slow" /> Slow</li>
              <li><i className="swatch jam" /> Traffic jam</li>
            </ul>
            <p>Whole segment, duration ratio</p>
            <ul>
              <li><i className="swatch free" /> Under {config.ratioBands.slow}×</li>
              <li><i className="swatch ratio-slow" /> Slow</li>
              <li><i className="swatch heavy" /> Heavy</li>
              <li><i className="swatch jammed" /> {config.ratioBands.jammed}× or more</li>
              <li><i className="swatch none" /> No sample</li>
            </ul>
          </div>
          <div className="map-tools">
            <button type="button" className={directionMode === "slower" ? "on" : ""} onClick={() => setDirectionMode("slower")}>
              Slower direction
            </button>
            <button type="button" className={directionMode === "both" ? "on" : ""} onClick={() => setDirectionMode("both")}>
              Both directions
            </button>
          </div>
          <p className="source-pill">
            {empty
              ? "No samples stored. Dashed lines are road alignments only."
              : `${active.label}${active.generatedAt ? ` · file updated ${active.generatedAt}` : ""}${mode === "observed" ? " · chart values are medians; colors are the latest sample" : ""}`}
          </p>
        </div>
        <SidePanel
          segment={selected?.segment ?? null}
          directionId={selected?.direction ?? null}
          onDirection={(id) => selected && setSelectedKey(`${selected.segment.id}|${id}`)}
          series={series}
          ranking={ranking}
          coverage={cover}
          slot={slot}
          area={area}
          areas={areas}
          onArea={setArea}
          onSelect={(segmentId, direction) => setSelectedKey(`${segmentId}|${direction}`)}
          onSlot={(next) => setIndex(Math.max(0, slots.indexOf(next)))}
          empty={empty}
          modeLabel={mode === "typical" ? "Predicted typical traffic" : "Observed medians"}
          notice={
            empty
              ? {
                  title: "No samples stored yet",
                  body:
                    mode === "typical"
                      ? "Collection has not been run. This page does not estimate, interpolate, or fill speeds. The typical profile is Google’s predicted traffic for a future departure, labeled as a prediction — not a count of vehicles."
                      : "Collection has not been run. This page does not estimate, interpolate, or fill speeds. Observed samples are live Routes API calls stored by the collector. None are in the file yet.",
                  commands: ["python3 collector/sweep.py --dry-run", `python3 collector/sweep.py --mode ${mode}`],
                  detail:
                    mode === "typical"
                      ? `Planned typical sweep: ${plan.typicalEnterprise} Enterprise calls (speed intervals on ${plan.enterpriseSlotCount} peak slots) and ${plan.typicalPro} Pro calls, across ${plan.directed} directed segments. Caps are ${config.caps.enterpriseMonthly} Enterprise and ${config.caps.proMonthly} Pro per UTC month.`
                      : `Each observed run requests only the current 30-minute slot. A full month of every slot would be ${plan.observedMonthEnterprise} Enterprise and ${plan.observedMonthPro} Pro calls, which does not fit the free tier. The collector stops at the cap and leaves missed slots empty.`,
                }
              : null
          }
        />
      </div>

      <TimeControl slots={slots} index={index} playing={playing} onIndex={setIndex} onToggle={() => setPlaying((value) => !value)} />
    </main>
  );
}
