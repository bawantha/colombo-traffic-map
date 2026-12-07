"""Google Routes computeRoutes client.

One directed segment is one request. TRAFFIC_ON_POLYLINE is sent only when the
caller asks for it, because that field moves the request onto the Enterprise SKU.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

ENDPOINT = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_PRO = "routes.duration,routes.staticDuration,routes.distanceMeters,routes.polyline.encodedPolyline"
FIELD_ENTERPRISE = FIELD_PRO + ",routes.travelAdvisory.speedReadingIntervals"
KNOWN_SPEEDS = {"NORMAL", "SLOW", "TRAFFIC_JAM"}


def parse_duration(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("s"):
            text = text[:-1]
        try:
            return float(text)
        except ValueError:
            return None
    if isinstance(value, dict) and "seconds" in value:
        seconds = float(value["seconds"])
        nanos = float(value.get("nanos") or 0) / 1_000_000_000
        return seconds + nanos
    return None


def build_body(direction: dict, departure_iso: str, want_intervals: bool, routing_preference: str) -> dict:
    def waypoint(point, via=False):
        body = {"location": {"latLng": {"latitude": point["lat"], "longitude": point["lon"]}}}
        if via:
            body["via"] = True
        return body

    body = {
        "origin": waypoint(direction["origin"]),
        "destination": waypoint(direction["destination"]),
        "intermediates": [waypoint(point, via=True) for point in direction.get("via") or []],
        "travelMode": "DRIVE",
        "routingPreference": routing_preference,
        "departureTime": departure_iso,
        "computeAlternativeRoutes": False,
        "polylineQuality": "HIGH_QUALITY" if want_intervals else "OVERVIEW",
        "polylineEncoding": "ENCODED_POLYLINE",
        "languageCode": "en",
        "regionCode": "LK",
    }
    if want_intervals:
        body["extraComputations"] = ["TRAFFIC_ON_POLYLINE"]
    return body


def parse_route_payload(payload: dict) -> dict | None:
    routes = payload.get("routes") if isinstance(payload, dict) else None
    if not routes:
        return None
    route = routes[0]
    distance = route.get("distanceMeters")
    duration = parse_duration(route.get("duration"))
    static = parse_duration(route.get("staticDuration"))
    if distance is None or duration is None or duration <= 0 or distance <= 0:
        return None
    intervals = []
    advisory = route.get("travelAdvisory") or {}
    for item in advisory.get("speedReadingIntervals") or []:
        speed = item.get("speed")
        if speed not in KNOWN_SPEEDS:
            continue
        if item.get("startPolylinePointIndex") is None or item.get("endPolylinePointIndex") is None:
            continue
        intervals.append(
            {
                "start": int(item["startPolylinePointIndex"]),
                "end": int(item["endPolylinePointIndex"]),
                "speed": speed,
            }
        )
    polyline = (route.get("polyline") or {}).get("encodedPolyline")
    return {
        "distanceM": int(distance),
        "durationS": duration,
        "staticDurationS": static,
        "polyline": polyline,
        "intervals": intervals,
    }


def error_message(payload) -> str:
    if isinstance(payload, dict):
        err = payload.get("error") or {}
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:500]
    return str(payload)[:500]


def post_compute_routes(api_key: str, body: dict, want_intervals: bool, timeout: int = 45):
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": FIELD_ENTERPRISE if want_intervals else FIELD_PRO,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"error": {"message": raw[:500]}}
        return exc.code, payload
