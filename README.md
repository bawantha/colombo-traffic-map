# Colombo traffic desk

A road-level map of Colombo for studying traffic by road, area, and time of day, so a routing plan can be designed from measured travel times.

The site is a static export. It only reads JSON and CSV that a standalone Python collector writes. It does not call Google, and it does not estimate speeds. Until a sweep has been run, roads are grey OpenStreetMap alignments and the page says collection has not been run.

## Roads

Centerlines come from OpenStreetMap (ODbL). Each road is one or more directed segments, with via points so a route stays on that road:

- A2 Galle Road (Kollupitiya to Dehiwala)
- A1 Colombo–Kandy Road (Grandpass toward Kelaniya) and A1 Olcott Mawatha (Pettah)
- A4 High Level Road
- Baseline Road (Dematagoda to Borella)
- Duplication Road (R. A. de Mel Mawatha)
- Marine Drive
- Parliament Road (Sri Jayewardenepura Mawatha)
- Kotte Road
- Havelock Road
- Union Place
- D. R. Wijewardene Mawatha
- Orugodawatta (Avissawella Road approach)
- Kelani Bridge approaches
- E03 Colombo–Katunayake Expressway, city entry
- Outer Circular Highway, Kottawa entry

`python3 collector/build_segments.py` rebuilds `data/segments.json` from the OSM API. It does not need a Google key. The committed file is the one the site uses.

## Two data files

| File | What it is |
| --- | --- |
| `data/typical.json` and `data/typical.csv` | Google’s predicted typical traffic. One future departure per slot, for the next weekday, the next Saturday, and the next Sunday. |
| `data/observed.json` and `data/observed.csv` | Live Routes API calls, stored by cron and tagged with the floored 30-minute slot. |

The two files are never mixed. The page has a Typical / Observed switch, and Weekday / Saturday / Sunday are separate. Saturday and Sunday are not blended.

Slots run 07:00, 07:30, … 23:30, 00:00, 00:30, 01:00, 01:30, 02:00 in Asia/Colombo (39 slots). Hours from 00:00 through 02:00 belong to the previous operating day: Friday 02:00 is a weekday sample, Sunday 01:30 is Saturday, Monday 01:00 is Sunday.

Shipped copies of both JSON files have `"samples": []`. That is intentional.

## Why not TomTom

TomTom has no traffic-flow coverage for Colombo. Flow Segment Data returns “Point too far from nearest existing segment” at zoom 10 and 18, and routing `trafficDelayInSeconds` is 0. There is no TomTom adapter.

## Google Routes

The collector posts to `https://routes.googleapis.com/directions/v2:computeRoutes` with `routingPreference: TRAFFIC_AWARE`. `TRAFFIC_AWARE_OPTIMAL` is not used, because it can leave the road being measured. Via intermediates (`"via": true`, at most 10) pin the route. The key is sent in the `X-Goog-Api-Key` header, never in the URL and never written into `data/`.

Congestion is `duration / staticDuration`. Speed is `distanceMeters / durationSeconds * 3.6`. Free-flow speed uses `staticDuration`. If `staticDuration` is missing, free-flow and the ratio stay empty. They are not invented.

`extraComputations: ["TRAFFIC_ON_POLYLINE"]` is requested only on nine peak slots, so those calls return `speedReadingIntervals` (NORMAL, SLOW, TRAFFIC_JAM) and are billed as Enterprise. Every other slot asks only for duration, static duration, distance, and an overview polyline, and is billed as Pro. One request is billed as a single SKU, the higher one.

`departureTime` for driving cannot be in the past. The typical sweep sends the future slot (RFC3339, `+05:30`). The observed collector sends a few seconds ahead of now and labels the sample with the floored slot.

A confirmed Colombo call, Fort `(6.9344, 79.8428)` to `(6.9061, 79.9696)` on a Wednesday at 08:00, returned distance 18770 m, duration 2867s, staticDuration 2702s. Those numbers are a unit-test fixture only. They are not in the data files and they are not shown in the UI.

## Request budget

Global list prices as published 19 November 2026. A billing account in India has higher free caps; do not assume that for Sri Lanka.

| SKU | When | Published free cap | Cap in `data/collection.json` |
| --- | --- | --- | --- |
| Routes: Compute Routes Pro `02F7-1B55-DC90` | `TRAFFIC_AWARE` without speed intervals | 5,000 / month | 4,500 |
| Routes: Compute Routes Enterprise `6EBD-08E5-319A` | the same request plus `TRAFFIC_ON_POLYLINE` | 1,000 / month | 950 |

The catalogue is 16 roads, 32 directed segments, 39 slots, 3 day profiles. Peak slots are 07:30, 08:00, 08:30, 09:00, 16:30, 17:00, 17:30, 18:00, and 18:30.

- Typical Enterprise: 32 × 9 × 3 = **864**
- Typical Pro: 32 × 30 × 3 = **2,880**
- Typical total: **3,744**, under both caps

A full month of observed collection, every slot for 30 days, is 32 × 9 × 30 = 8,640 Enterprise and 32 × 30 × 30 = 28,800 Pro. That does not fit the free tier. Cron stores calls until the ledger (`data/ledger.json`, UTC month, gitignored) reaches the cap, then stops. Missed slots stay empty. No speeds are filled in.

`trafficOnPolyline` in `data/collection.json` is `peaks` (default), `all`, or `none`. `all` would bill every typical call as Enterprise (3,744) and the sweep refuses that unless you pass `--allow-over-cap`, which spends past the free tier.

`--dry-run` prints these counts and sends nothing.

## Run the sweep

On the Linux machine that has the key. Python 3.11 or newer, standard library only. Nothing to pip-install.

```bash
export GOOGLE_MAPS_API_KEY=your-key
python3 collector/sweep.py --dry-run
python3 collector/sweep.py --mode typical
```

The key may also be a line in `.env` (`GOOGLE_MAPS_API_KEY=...`, see `.env.example`). Existing environment variables win.

A typical sweep that cannot finish inside the caps exits 1 before any request, unless `--allow-over-cap` is set. Re-running skips samples already stored. After two HTTP 400s for the same slot the collector skips that slot and records it in `data/typical-errors.json`. HTTP 429 stops the run (exit 2). A rejected key stops the run (exit 3). 500 and 503 are retried once. The ledger is flushed after every call.

Observed collection, every 30 minutes. Outside 07:00–02:00 Asia/Colombo the process exits 0 and writes nothing.

```cron
*/30 * * * * cd /path/to/this/repo && GOOGLE_MAPS_API_KEY=your-key python3 collector/sweep.py --mode observed >> /var/log/colombo-traffic.log 2>&1
```

`python3 collector/sweep.py --status` prints how many samples are stored and what the ledger has used this month.

Copy `data/typical.json`, `data/typical.csv`, `data/observed.json`, and `data/observed.csv` back to the machine that builds the site. Then rebuild. The site does not read the API key.

## Build and serve

```bash
npm install
npm test
npm run build
python3 -m http.server 43123 --directory out
```

Open `http://127.0.0.1:43123`. `npm run build` writes a static `out/` directory (`output: "export"`). `prebuild` copies `data/*.json` and `data/*.csv` into `public/data/`, skipping the ledger and error files. Deploy `out/` to any static host, or keep serving it with `python3 -m http.server`.

For local development with a live reload:

```bash
npm run dev
```

That syncs `data/` and serves the same UI on port 43123.

## Tests

```bash
npm test
```

runs `tests/traffic.test.ts` and `python3 collector/test_sweep.py`. Google responses are mocked inside the tests. The mock payload uses the confirmed Colombo duration pair so the ratio, speed, and interval maths can be checked. Those mocks are not written into `data/` and are not rendered.

## CSV

Both the collector and the in-browser download use the same columns:

`mode,day_kind,slot,segment_id,segment_name,direction,direction_label,areas,median_speed_kmh,median_free_flow_speed_kmh,median_duration_s,median_static_duration_s,median_congestion_ratio,median_distance_m,normal_share,slow_share,jam_share,sample_count,day_count,speed_intervals,possible_detour`

An empty file is the header and a newline. Medians ignore nulls. A missing slot stays blank.
