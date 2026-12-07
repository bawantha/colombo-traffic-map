"use client";

import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import type { RankRow, Segment, SlotMetrics } from "@/lib/traffic";

export function SidePanel({
  segment,
  directionId,
  onDirection,
  series,
  ranking,
  coverage,
  slot,
  area,
  areas,
  onArea,
  onSelect,
  onSlot,
  empty,
  modeLabel,
  notice,
}: {
  segment: Segment | null;
  directionId: string | null;
  onDirection: (id: string) => void;
  series: SlotMetrics[];
  ranking: RankRow[];
  coverage: { slot: string; samples: number; segments: number; days: number; expected: number }[];
  slot: string;
  area: string;
  areas: string[];
  onArea: (area: string) => void;
  onSelect: (segmentId: string, direction: string) => void;
  onSlot: (slot: string) => void;
  empty: boolean;
  modeLabel: string;
  notice: { title: string; body: string; commands: string[]; detail: string } | null;
}) {
  const direction = segment?.directions.find((item) => item.id === directionId) ?? segment?.directions[0];
  const current = series.find((item) => item.slot === slot);
  const chartRows = series.map((item) => ({
    slot: item.slot,
    speed: item.speed,
    freeFlow: item.freeFlow,
  }));

  return (
    <aside className="panel">
      {notice ? (
        <Card className="panel-card">
          <h2>{notice.title}</h2>
          <p className="muted">{notice.body}</p>
          {notice.commands.map((command) => (
            <p className="cmd" key={command}>
              {command}
            </p>
          ))}
          <p className="fine">{notice.detail}</p>
        </Card>
      ) : null}
      <Card className="panel-card">
        <div className="panel-kicker">{modeLabel}</div>
        <h2>{segment?.name ?? "Choose a road"}</h2>
        {segment ? (
          <div className="dir-row">
            {segment.directions.map((item) => (
              <button
                key={item.id}
                type="button"
                className={item.id === direction?.id ? "chip on" : "chip"}
                onClick={() => onDirection(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
        ) : (
          <p className="muted">Pick a road on the map or in the ranking. The chart stays empty until a sample exists for that slot.</p>
        )}
        {current && current.sampleCount > 0 ? (
          <dl className="stat-grid">
            <div>
              <dt>Segment speed</dt>
              <dd>{current.speed == null ? "—" : `${current.speed.toFixed(1)} km/h`}</dd>
            </div>
            <div>
              <dt>Without traffic</dt>
              <dd>{current.freeFlow == null ? "—" : `${current.freeFlow.toFixed(1)} km/h`}</dd>
            </div>
            <div>
              <dt>Duration ratio</dt>
              <dd>{current.ratio == null ? "—" : current.ratio.toFixed(2)}</dd>
            </div>
            <div>
              <dt>Samples / days</dt>
              <dd>
                {current.sampleCount} / {current.dayCount}
              </dd>
            </div>
          </dl>
        ) : (
          <p className="muted">No stored sample for {slot}.</p>
        )}
        <div className="chart-wrap">
          {segment && series.some((item) => item.speed != null) ? (
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={chartRows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid stroke="#e7e0d4" vertical={false} />
                <XAxis dataKey="slot" interval={7} tick={{ fontSize: 11, fill: "#5c564c" }} />
                <YAxis width={36} tick={{ fontSize: 11, fill: "#5c564c" }} />
                <Tooltip formatter={(value) => (typeof value === "number" ? `${value.toFixed(1)} km/h` : "—")} />
                <Line type="monotone" dataKey="speed" name="Segment speed" stroke="#0f3d4c" strokeWidth={2} dot={false} connectNulls={false} />
                <Line type="monotone" dataKey="freeFlow" name="Without traffic" stroke="#c47b2b" strokeWidth={2} strokeDasharray="5 4" dot={false} connectNulls={false} />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <div className="chart-empty">Speed and free-flow appear here only after a sweep writes this road.</div>
          )}
        </div>
        <p className="fine">Speed is distance ÷ duration. Free-flow is distance ÷ static duration. Missing slots are left blank.</p>
      </Card>

      <Card className="panel-card">
        <div className="row-between">
          <h2>Worst at {slot}</h2>
          <Badge>{ranking.length ? `${ranking.length} measured` : "none yet"}</Badge>
        </div>
        <div className="chip-row">
          <button type="button" className={area === "all" ? "chip on" : "chip"} onClick={() => onArea("all")}>
            All areas
          </button>
          {areas.map((name) => (
            <button key={name} type="button" className={area === name ? "chip on" : "chip"} onClick={() => onArea(name)}>
              {name}
            </button>
          ))}
        </div>
        {ranking.length === 0 ? (
          <p className="muted">{empty ? "No roads ranked — the data file has no samples." : `No samples for this slot${area === "all" ? "" : ` in ${area}`}.`}</p>
        ) : (
          <ol className="rank-list">
            {ranking.map((row, index) => (
              <li key={`${row.segmentId}-${row.direction}`}>
                <button type="button" onClick={() => onSelect(row.segmentId, row.direction)}>
                  <span className="rank-index">{index + 1}</span>
                  <span>
                    <strong>{row.name}</strong>
                    <small>{row.label}</small>
                  </span>
                  <span className="rank-metric">
                    {row.metrics.ratio?.toFixed(2)}×
                    <small>{row.metrics.speed?.toFixed(0)} / {row.metrics.freeFlow?.toFixed(0)} km/h</small>
                  </span>
                </button>
              </li>
            ))}
          </ol>
        )}
      </Card>

      <Card className="panel-card">
        <h2>Coverage</h2>
        <p className="fine">Each cell is one slot. Height is measured directions divided by the catalogue. Days are distinct profile dates, not guesses.</p>
        <div className="coverage" role="list">
          {coverage.map((cell) => {
            const fraction = cell.expected ? cell.segments / cell.expected : 0;
            return (
              <button
                key={cell.slot}
                type="button"
                role="listitem"
                title={`${cell.slot}: ${cell.samples} samples, ${cell.segments}/${cell.expected} directions, ${cell.days} days`}
                className={cell.slot === slot ? "cov on" : "cov"}
                onClick={() => onSlot(cell.slot)}
              >
                <span style={{ height: `${Math.max(4, Math.round(fraction * 100))}%` }} />
              </button>
            );
          })}
        </div>
      </Card>
    </aside>
  );
}
