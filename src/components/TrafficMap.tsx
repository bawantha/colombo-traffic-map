"use client";

import { useEffect, useRef } from "react";
import { MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import type { LatLngBoundsExpression } from "leaflet";
import "leaflet/dist/leaflet.css";
import type { MapFeature } from "@/lib/traffic";

const INTERVAL_COLOR = { NORMAL: "#1f7a4d", SLOW: "#e0a100", TRAFFIC_JAM: "#d23b2f" } as const;
const RATIO_COLOR = { free: "#2f6f4e", slow: "#c4920a", heavy: "#e06a1f", jammed: "#8f1d2c", unknown: "#8d877c" } as const;

function FitOnce({ bounds }: { bounds: LatLngBoundsExpression | null }) {
  const map = useMap();
  const fitted = useRef(false);
  useEffect(() => {
    if (!bounds || fitted.current) return;
    fitted.current = true;
    map.fitBounds(bounds, { padding: [28, 28] });
  }, [map, bounds]);
  return null;
}

export default function TrafficMap({
  features,
  selectedKey,
  onSelect,
}: {
  features: MapFeature[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
}) {
  const points = features.flatMap((feature) => feature.positions);
  const bounds: LatLngBoundsExpression | null = points.length
    ? [
        [Math.min(...points.map((p) => p[0])), Math.min(...points.map((p) => p[1]))],
        [Math.max(...points.map((p) => p[0])), Math.max(...points.map((p) => p[1]))],
      ]
    : null;

  return (
    <MapContainer center={[6.915, 79.875]} zoom={12} className="map-canvas" scrollWheelZoom>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <FitOnce bounds={bounds} />
      {features.map((feature) => {
        const selected = feature.key === selectedKey;
        const tip = <FeatureTip feature={feature} />;
        if (feature.kind === "intervals") {
          return feature.pieces.map((piece, index) => (
            <Polyline
              key={`${feature.key}-${piece.speed}-${index}`}
              positions={piece.positions}
              pathOptions={{
                color: INTERVAL_COLOR[piece.speed],
                weight: selected ? 8 : 5,
                opacity: 0.95,
              }}
              eventHandlers={{ click: () => onSelect(feature.key) }}
            >
              {tip}
            </Polyline>
          ));
        }
        const color = feature.kind === "ratio" ? RATIO_COLOR[feature.ratioClass] : "#2a2622";
        return (
          <Polyline
            key={feature.key}
            positions={feature.positions}
            pathOptions={{
              color,
              weight: selected ? 8 : feature.kind === "alignment" ? 5 : 5,
              opacity: 0.95,
              dashArray: feature.kind === "ratio" ? "8 6" : feature.kind === "alignment" ? "7 5" : undefined,
            }}
            eventHandlers={{ click: () => onSelect(feature.key) }}
          >
            {tip}
          </Polyline>
        );
      })}
    </MapContainer>
  );
}

function FeatureTip({ feature }: { feature: MapFeature }) {
  const speed = feature.speedKmh == null ? "No sample" : `${feature.speedKmh.toFixed(0)} km/h`;
  const free = feature.freeFlowKmh == null ? "—" : `${feature.freeFlowKmh.toFixed(0)} km/h without traffic`;
  const ratio = feature.ratio == null ? "" : ` · ${feature.ratio.toFixed(2)}×`;
  const how =
    feature.kind === "intervals"
      ? "Colored from Google speed intervals"
      : feature.kind === "ratio"
        ? "Whole segment, from duration ÷ static duration"
        : "Alignment only";
  return (
    <Tooltip>
      <strong>{feature.name}</strong>
      <br />
      {feature.label}
      <br />
      {speed} {feature.kind === "alignment" ? "" : free}
      {ratio}
      <br />
      {how}
      {feature.possibleDetour ? <><br />Route may have left this road</> : null}
    </Tooltip>
  );
}
