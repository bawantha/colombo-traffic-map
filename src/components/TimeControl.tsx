"use client";

import { Button } from "@/components/ui/button";

export function TimeControl({
  slots,
  index,
  playing,
  onIndex,
  onToggle,
}: {
  slots: string[];
  index: number;
  playing: boolean;
  onIndex: (index: number) => void;
  onToggle: () => void;
}) {
  const slot = slots[index] ?? "07:00";
  return (
    <div className="time-dock">
      <Button type="button" size="sm" onClick={onToggle} aria-pressed={playing}>
        {playing ? "Pause" : "Play"}
      </Button>
      <div className="time-readout">
        <span className="time-clock">{slot}</span>
        <span className="time-caption">Asia/Colombo · 30 min</span>
      </div>
      <label className="time-slider">
        <span className="sr-only">Time slot</span>
        <input
          type="range"
          min={0}
          max={Math.max(0, slots.length - 1)}
          step={1}
          value={index}
          aria-valuetext={slot}
          onChange={(event) => onIndex(Number(event.target.value))}
        />
        <span className="time-scale">
          <span>07:00</span>
          <span>12:00</span>
          <span>17:00</span>
          <span>22:00</span>
          <span>02:00</span>
        </span>
      </label>
    </div>
  );
}
