"""Google encoded polylines and speed-interval slices.

Interval end indexes are exclusive, matching the Routes API. The drawn slice
includes the boundary vertex so neighboring colors meet. No speed category is
invented for a gap.
"""

from __future__ import annotations

import math


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)
    while index < length:
        result = 0
        shift = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        dlat = ~(result >> 1) if result & 1 else result >> 1
        lat += dlat
        result = 0
        shift = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        dlng = ~(result >> 1) if result & 1 else result >> 1
        lng += dlng
        points.append((lat / 1e5, lng / 1e5))
    return points


def interval_points(points: list[tuple[float, float]], start, end) -> list[tuple[float, float]]:
    if start is None or end is None or not points:
        return []
    s = max(0, int(start))
    e = int(end)
    if s >= len(points) or e <= s:
        return []
    stop = e + 1 if e < len(points) else min(len(points), e)
    stop = max(s, min(len(points), stop))
    return points[s:stop]


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = a
    lat2, lon2 = b
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(x), math.sqrt(1 - x))


def path_length(points: list[tuple[float, float]]) -> float:
    return sum(haversine_m(points[i], points[i + 1]) for i in range(len(points) - 1))


SPEEDS = ("NORMAL", "SLOW", "TRAFFIC_JAM")


def interval_shares(points, intervals) -> dict[str, float] | None:
    totals = {name: 0.0 for name in SPEEDS}
    covered = 0.0
    for interval in intervals or []:
        speed = interval.get("speed")
        if speed not in totals:
            continue
        length = path_length(interval_points(points, interval.get("start"), interval.get("end")))
        totals[speed] += length
        covered += length
    if covered <= 0:
        return None
    return {name: totals[name] / covered for name in SPEEDS}
