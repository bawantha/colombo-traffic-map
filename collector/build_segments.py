#!/usr/bin/env python3
"""Build data/segments.json from OpenStreetMap centerlines.

This is map geometry only. It does not invent speeds. Via points are samples
along the OSM way so a later Google Routes call is pinned to that road.

The OSM API allows only 50,000 nodes per map request, so Colombo is read as
small tiles. Re-run this if you want to refresh the alignments:

    python3 collector/build_segments.py
"""

from __future__ import annotations

import heapq
import json
import math
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "segments.json"
TILE_DIR = Path("/tmp/osm-colombo-tiles")
USER_AGENT = "ColomboTrafficDesk/1.0 (educational road geometry; one-shot)"

# Strips that cover the named corridors. Each strip is split until the OSM
# map call accepts it.
STRIPS = [
    (79.835, 6.815, 79.875, 6.955),  # coast: Galle, Marine, Duplication
    (79.845, 6.865, 79.905, 6.975),  # center: Baseline, Union, Wijewardena, Havelock
    (79.855, 6.925, 79.970, 7.020),  # north: Kandy, Kelani, Orugodawatta, E03
    (79.875, 6.860, 79.985, 6.950),  # east: Parliament, Kotte, Battaramulla
    (79.850, 6.800, 79.990, 6.890),  # south: High Level, Nugegoda, Dehiwala, E02
]

ROADS = [
    {
        "id": "a2-galle-road",
        "name": "A2 Galle Road",
        "refs": ["A2"],
        "areas": ["Kollupitiya", "Bambalapitiya", "Dehiwala"],
        "names": ["galle road"],
        "exclude": ["galle face"],
        "start": (6.9120, 79.8495),
        "end": (6.8515, 79.8660),
        "start_label": "Kollupitiya",
        "end_label": "Dehiwala",
    },
    {
        "id": "a1-kandy-road",
        "name": "A1 Colombo–Kandy Road",
        "refs": ["A1"],
        "areas": ["Kelaniya", "Orugodawatta"],
        "names": ["colombo-kandy road", "colombo - kandy road"],
        "exclude": ["new kandy"],
        "start": (6.9562, 79.8832),
        "end": (6.9635, 79.9150),
        "start_label": "Grandpass",
        "end_label": "Kelaniya",
    },
    {
        "id": "a1-olcott",
        "name": "A1 Olcott Mawatha (Pettah)",
        "refs": ["A1"],
        "areas": ["Pettah", "Fort"],
        "names": ["olcott mawatha"],
        "start": (6.9335, 79.8485),
        "end": (6.9338, 79.8595),
        "start_label": "Fort",
        "end_label": "Pettah",
    },
    {
        "id": "a4-high-level",
        "name": "A4 High Level Road",
        "refs": ["A4"],
        "areas": ["Nugegoda"],
        "names": ["high level road", "highlevel road"],
        "start": (6.8820, 79.8705),
        "end": (6.8415, 79.9580),
        "start_label": "Kirulapone",
        "end_label": "Kottawa",
    },
    {
        "id": "baseline-road",
        "name": "Baseline Road",
        "refs": [],
        "areas": ["Borella", "Maradana"],
        "names": ["baseline road"],
        "start": (6.9485, 79.8786),
        "end": (6.9160, 79.8784),
        "start_label": "Dematagoda",
        "end_label": "Borella",
    },
    {
        "id": "duplication-road",
        "name": "Duplication Road (R. A. de Mel Mawatha)",
        "refs": [],
        "areas": ["Kollupitiya", "Bambalapitiya"],
        "names": ["duplication road", "r. a. de mel mawatha", "r a de mel mawatha"],
        "exclude": ["sir henry", "de mel watta", "de melwatta"],
        "start": (6.9120, 79.8516),
        "end": (6.8805, 79.8622),
        "start_label": "Kollupitiya",
        "end_label": "Wellawatte",
    },
    {
        "id": "marine-drive",
        "name": "Marine Drive",
        "refs": [],
        "areas": ["Kollupitiya", "Bambalapitiya", "Dehiwala"],
        "names": ["marine drive"],
        "start": (6.9180, 79.8465),
        "end": (6.8560, 79.8605),
        "start_label": "Kollupitiya",
        "end_label": "Dehiwala",
    },
    {
        "id": "parliament-road",
        "name": "Parliament Road (Sri Jayawardenepura Mawatha)",
        "refs": [],
        "areas": ["Rajagiriya", "Battaramulla"],
        "names": [
            "sri jayawardenepura mawatha",
            "sri jayewardenepura mawatha",
            "parliament road",
            "parliament rd",
        ],
        "start": (6.9095, 79.8940),
        "end": (6.8935, 79.9185),
        "start_label": "Rajagiriya",
        "end_label": "Battaramulla",
    },
    {
        "id": "kotte-road",
        "name": "Kotte Road",
        "refs": [],
        "areas": ["Rajagiriya"],
        "names": ["kotte road", "kotte rd"],
        "exclude": ["old kotte"],
        "start": (6.9088, 79.8975),
        "end": (6.8805, 79.9015),
        "start_label": "Rajagiriya",
        "end_label": "Ethul Kotte",
    },
    {
        "id": "havelock-road",
        "name": "Havelock Road",
        "refs": [],
        "areas": ["Bambalapitiya"],
        "names": ["havelock road"],
        "start": (6.8955, 79.8602),
        "end": (6.8765, 79.8720),
        "start_label": "Bambalapitiya",
        "end_label": "Kirulapone",
    },
    {
        "id": "union-place",
        "name": "Union Place",
        "refs": [],
        "areas": ["Kollupitiya"],
        "names": ["union place"],
        "start": (6.9168, 79.8515),
        "end": (6.9148, 79.8615),
        "start_label": "Kollupitiya",
        "end_label": "Town Hall",
    },
    {
        "id": "dr-wijewardena",
        "name": "D. R. Wijewardena Mawatha",
        "refs": [],
        "areas": ["Fort", "Pettah", "Maradana"],
        "names": ["wijewardene mawatha", "wijewardena mawatha"],
        "start": (6.9322, 79.8482),
        "end": (6.9282, 79.8608),
        "start_label": "Fort",
        "end_label": "Maradana",
    },
    {
        "id": "orugodawatta",
        "name": "Orugodawatta (Avissawella Road approach)",
        "refs": [],
        "areas": ["Orugodawatta"],
        "names": ["avissawella road", "orugodawatta"],
        "start": (6.9488, 79.8775),
        "end": (6.9405, 79.8895),
        "start_label": "Orugodawatta",
        "end_label": "Kotikawatta",
    },
    {
        "id": "kelani-bridge",
        "name": "Kelani Bridge approaches",
        "refs": [],
        "areas": ["Kelaniya"],
        "names": ["new kelani bridge", "kelani bridge", "kelani bridge road"],
        "start": (6.9520, 79.8720),
        "end": (6.9660, 79.8830),
        "start_label": "Grandpass",
        "end_label": "Peliyagoda",
    },
    {
        "id": "e03-katunayake",
        "name": "E03 Colombo–Katunayake Expressway (city entry)",
        "refs": ["E03"],
        "areas": ["Kelaniya"],
        "names": ["katunayake expressway"],
        "start": (6.9588, 79.8825),
        "end": (6.9850, 79.8930),
        "start_label": "New Kelani Bridge",
        "end_label": "Peliyagoda north",
    },
    {
        "id": "e02-outer-circular",
        "name": "E02 Outer Circular Expressway (Kottawa entry)",
        "refs": ["E02"],
        "areas": ["Nugegoda"],
        "names": ["outer circular highway"],
        "start": (6.8475, 79.9680),
        "end": (6.8620, 79.9780),
        "start_label": "Kottawa",
        "end_label": "Athurugiriya side",
    },
]


def hav(a, b) -> float:
    lat1, lon1 = a
    lat2, lon2 = b
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(x), math.sqrt(1 - x))


def path_length(coords) -> float:
    return sum(hav(coords[i], coords[i + 1]) for i in range(len(coords) - 1))


def point_at(coords, distance_m: float):
    if distance_m <= 0:
        return coords[0]
    walked = 0.0
    for i in range(len(coords) - 1):
        step = hav(coords[i], coords[i + 1])
        if walked + step >= distance_m:
            t = 0 if step == 0 else (distance_m - walked) / step
            lat = coords[i][0] + (coords[i + 1][0] - coords[i][0]) * t
            lon = coords[i][1] + (coords[i + 1][1] - coords[i][1]) * t
            return (lat, lon)
        walked += step
    return coords[-1]


def decimate(coords, limit=220):
    if len(coords) <= limit:
        return [[round(c[0], 6), round(c[1], 6)] for c in coords]
    out = []
    last = len(coords) - 1
    step = last / (limit - 1)
    for i in range(limit):
        idx = min(last, int(round(i * step)))
        lat, lon = coords[idx]
        pair = [round(lat, 6), round(lon, 6)]
        if not out or out[-1] != pair:
            out.append(pair)
    if out[-1] != [round(coords[-1][0], 6), round(coords[-1][1], 6)]:
        out.append([round(coords[-1][0], 6), round(coords[-1][1], 6)])
    return out


def sample_via(coords, max_via=10):
    length = path_length(coords)
    if length < 700:
        n_via = 1
    else:
        n_via = min(max_via, max(1, int(round(length / 1200)) - 1))
    n_via = max(1, n_via)
    points = []
    for i in range(n_via + 2):
        points.append(point_at(coords, length * i / (n_via + 1)))
    return points, length


def split_box(box):
    w, s, e, n = box
    mx = (w + e) / 2
    my = (s + n) / 2
    return [(w, s, mx, my), (mx, s, e, my), (w, my, mx, n), (mx, my, e, n)]


def fetch_tiles():
    TILE_DIR.mkdir(parents=True, exist_ok=True)
    queue = list(STRIPS)
    saved = []
    attempts: dict[str, int] = {}
    while queue:
        box = queue.pop(0)
        w, s, e, n = box
        if (e - w) < 0.008 or (n - s) < 0.006:
            print(f"  give up tiny {box}")
            continue
        key = f"{w:.4f}_{s:.4f}_{e:.4f}_{n:.4f}.xml"
        dest = TILE_DIR / key
        if dest.exists() and dest.stat().st_size > 500:
            saved.append(dest)
            continue
        url = f"https://api.openstreetmap.org/api/0.6/map?bbox={w:.5f},{s:.5f},{e:.5f},{n:.5f}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read()
            dest.write_bytes(raw)
            saved.append(dest)
            print(f"  ok {key} {len(raw)} bytes", flush=True)
            time.sleep(0.6)
        except Exception as exc:
            msg = ""
            if hasattr(exc, "read"):
                try:
                    msg = exc.read().decode("utf-8", "replace")
                except Exception:
                    msg = str(exc)
            else:
                msg = str(exc)
            if "too many nodes" in msg.lower() or "400" in str(exc):
                queue.extend(split_box(box))
                print(f"  split {key}", flush=True)
            else:
                attempts[key] = attempts.get(key, 0) + 1
                print(f"  error {key}: {exc}", flush=True)
                if attempts[key] <= 2:
                    time.sleep(2)
                    queue.append(box)
    return saved


def parse_tiles(paths):
    nodes = {}
    ways = {}
    for path in paths:
        # Two-pass per file so way node refs resolve.
        node_chunk = {}
        for event, elem in ET.iterparse(path, events=("end",)):
            if elem.tag == "node":
                node_chunk[elem.get("id")] = (float(elem.get("lat")), float(elem.get("lon")))
                elem.clear()
            elif elem.tag == "way":
                wid = elem.get("id")
                tags = {t.get("k"): t.get("v") for t in elem.findall("tag")}
                refs = [nd.get("ref") for nd in elem.findall("nd")]
                coords = [node_chunk[r] for r in refs if r in node_chunk]
                highway = tags.get("highway") or ""
                keep = len(coords) >= 2 and highway and highway not in {
                    "footway", "path", "cycleway", "steps", "pedestrian",
                    "corridor", "service", "track", "bridleway",
                }
                if keep and (wid not in ways or len(coords) > len(ways[wid]["coords"])):
                    oneway = (tags.get("oneway") or "").lower()
                    ways[wid] = {
                            "id": wid,
                            "name": tags.get("name") or "",
                            "ref": tags.get("ref") or "",
                            "highway": tags.get("highway") or "",
                            "oneway": oneway in {"yes", "true", "1"},
                            "oneway_rev": oneway in {"-1", "reverse"},
                            "coords": coords,
                        }
                elem.clear()
        nodes.update(node_chunk)
    return ways


def norm(s: str) -> str:
    return " ".join((s or "").lower().replace(".", " ").split())


def way_matches(way, road) -> bool:
    name = norm(way["name"])
    for bad in road.get("exclude") or []:
        if norm(bad) and norm(bad) in name:
            return False
    ref = (way["ref"] or "").upper()
    for n in road["names"]:
        if norm(n) and norm(n) in name:
            return True
    for r in road.get("refs_ok") or []:
        if ref == r or ref.startswith(r + ";") or ref.endswith(";" + r) or f";{r};" in f";{ref};":
            return True
    return False


def orient(coords, start_hint, end_hint):
    direct = hav(coords[0], start_hint) + hav(coords[-1], end_hint)
    flipped = hav(coords[-1], start_hint) + hav(coords[0], end_hint)
    if flipped < direct:
        return list(reversed(coords))
    return coords


def _stitch(ways, way_ids):
    coords = list(ways[way_ids[0]]["coords"])
    if len(way_ids) > 1:
        nxt = ways[way_ids[1]]["coords"]
        end_gap = min(hav(coords[-1], nxt[0]), hav(coords[-1], nxt[-1]))
        start_gap = min(hav(coords[0], nxt[0]), hav(coords[0], nxt[-1]))
        if start_gap < end_gap:
            coords = list(reversed(coords))
    for index in way_ids[1:]:
        nxt = list(ways[index]["coords"])
        if hav(coords[-1], nxt[-1]) < hav(coords[-1], nxt[0]):
            nxt.reverse()
        coords.extend(nxt[1:] if hav(coords[-1], nxt[0]) < 25 else nxt)
    return coords


def chain_ways(ways, start_hint, end_hint, max_gap=80):
    """Shortest path along matched ways between the two hint points. No loops."""
    if not ways:
        return None
    ends = []
    for index, way in enumerate(ways):
        ends.append((index, way["coords"][0]))
        ends.append((index, way["coords"][-1]))
    parent = list(range(len(ends)))

    def find(item):
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left, right):
        ra, rb = find(left), find(right)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(ends)):
        for j in range(i + 1, len(ends)):
            if hav(ends[i][1], ends[j][1]) <= max_gap:
                union(i, j)
    cluster = [find(i) for i in range(len(ends))]
    rep = {}
    for index, cid in enumerate(cluster):
        rep.setdefault(cid, ends[index][1])
    graph: dict[int, list] = {}
    for index, way in enumerate(ways):
        start_id = cluster[index * 2]
        end_id = cluster[index * 2 + 1]
        length = max(path_length(way["coords"]), 1)
        graph.setdefault(start_id, []).append((end_id, index, length))
        graph.setdefault(end_id, []).append((start_id, index, length))

    def nearest(hint):
        found = sorted((hav(point, hint), cid) for cid, point in rep.items())
        return [item for item in found if item[0] <= 2500][:6]

    best = None
    for _, source in nearest(start_hint):
        dist = {source: 0.0}
        prev = {}
        heap = [(0.0, source)]
        while heap:
            cost, node = heapq.heappop(heap)
            if cost != dist.get(node):
                continue
            for nxt, way_index, length in graph.get(node, []):
                alt = cost + length
                if alt < dist.get(nxt, 1e18):
                    dist[nxt] = alt
                    prev[nxt] = (node, way_index)
                    heapq.heappush(heap, (alt, nxt))
        for _, target in nearest(end_hint):
            if target not in dist or target == source:
                continue
            way_ids = []
            node = target
            guard = 0
            while node != source and guard < 10000:
                guard += 1
                if node not in prev:
                    way_ids = []
                    break
                node, way_index = prev[node]
                way_ids.append(way_index)
            if node != source or not way_ids:
                continue
            way_ids.reverse()
            coords = orient(_stitch(ways, way_ids), start_hint, end_hint)
            i0 = min(range(len(coords)), key=lambda i: hav(coords[i], start_hint))
            i1 = min(range(len(coords)), key=lambda i: hav(coords[i], end_hint))
            if i0 == i1:
                continue
            coords = coords[i0 : i1 + 1] if i0 < i1 else list(reversed(coords[i1 : i0 + 1]))
            length = path_length(coords)
            d0 = hav(coords[0], start_hint)
            d1 = hav(coords[-1], end_hint)
            score = (d0 + d1, -length)
            if best is None or score < best[0]:
                best = (score, coords, d0, d1, length, len(set(way_ids)))
    return best


def direction_pair(coords, road, length_m):
    points, _ = sample_via(coords, 10)
    rounded = [(round(p[0], 6), round(p[1], 6)) for p in points]
    forward_via = [{"lat": p[0], "lon": p[1]} for p in rounded[1:-1]]
    back_via = list(reversed(forward_via))
    origin = {"lat": rounded[0][0], "lon": rounded[0][1], "label": road["start_label"]}
    dest = {"lat": rounded[-1][0], "lon": rounded[-1][1], "label": road["end_label"]}
    ab = f"{road['start_label']} → {road['end_label']}"
    ba = f"{road['end_label']} → {road['start_label']}"
    return [
        {
            "id": "ab",
            "label": ab,
            "origin": origin,
            "destination": dest,
            "via": forward_via,
        },
        {
            "id": "ba",
            "label": ba,
            "origin": {**dest, "label": road["end_label"]},
            "destination": {**origin, "label": road["start_label"]},
            "via": back_via,
        },
    ], length_m


def main():
    print("fetching OSM tiles…", flush=True)
    tiles = fetch_tiles()
    print(f"{len(tiles)} tiles", flush=True)
    ways = list(parse_tiles(tiles).values())
    print(f"{len(ways)} highway ways", flush=True)
    segments = []
    for road in ROADS:
        matched = [w for w in ways if way_matches(w, road)]
        chained = chain_ways(matched, road["start"], road["end"], max_gap=90)
        if chained is None or chained[4] < 400 or chained[2] + chained[3] > 700:
            wider = chain_ways(matched, road["start"], road["end"], max_gap=400)
            if wider is not None and (chained is None or wider[2] + wider[3] < chained[2] + chained[3]):
                chained = wider
        if chained is None:
            print(f"MISSING {road['id']} matched={len(matched)}")
            continue
        _score, coords, d0, d1, length, used = chained
        if length < 350:
            print(f"SHORT {road['id']} {length:.0f}m matched={len(matched)} — skipped")
            continue
        directions, length_m = direction_pair(coords, road, length)
        if len(directions[0]["via"]) > 10:
            raise SystemExit(f"{road['id']} has too many via points")
        segments.append(
            {
                "id": road["id"],
                "name": road["name"],
                "refs": road["refs"],
                "areas": road["areas"],
                "alignmentMeters": round(length_m),
                "hintErrorMeters": round(d0 + d1),
                "osmWayCount": used,
                "alignment": decimate(coords),
                "directions": directions,
            }
        )
        print(
            f"OK {road['id']:22} {length_m/1000:5.2f} km  hint±{d0:.0f}/{d1:.0f} m  "
            f"via={len(directions[0]['via'])} ways={used}/{len(matched)}"
        )
    doc = {
        "source": "openstreetmap",
        "licence": "ODbL. © OpenStreetMap contributors.",
        "note": "Road centerlines and via points only. No speeds are stored here.",
        "fetchedOn": "2026-12-07",
        "segments": segments,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {OUT} segments={len(segments)} directions={sum(len(s['directions']) for s in segments)}")


if __name__ == "__main__":
    main()
