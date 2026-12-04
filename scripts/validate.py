"""Check the published GTFS feed, data/gtfs_java.zip: fail on what is broken.

Fails, exit 1, on what is structurally wrong: a missing file or column, a
duplicate id, a reference to an unknown agency, route, service, shape, trip
or stop, a trip with no stop times (or one), a stop sequence out of order, a
time going backwards or one GTFS cannot read, a distance going backwards, or a
stop outside the island. "The island" is the `java` bounding box in
data/regions.json, the one the OSM fetch covers.

Reports, without failing, how fast the trains have to go. Between each two
consecutive rows with printed times (timepoint 1), the speed is the km along
the track between them, shape_dist_traveled, over the minutes the timetable
gives. Estimated times are left out: they are interpolated by that same km,
so they could only repeat their neighbours' speed. The fastest stretches are
printed with the highest limit the timetable prints over them (max_kmh in
data/gapeka/timetables.json), and every stretch faster than its own printed
limit is listed. That is not a failure: an average over a limit usually means
the routed track is short there, or a time is printed to the minute, which a
person has to judge.

Usage:  python scripts/validate.py
"""
import csv
import io
import json
import pathlib
import re
import sys
import zipfile
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
ZIP = ROOT / 'data' / 'gtfs_java.zip'

REQUIRED = {
    'agency.txt': ['agency_id', 'agency_name', 'agency_url', 'agency_timezone'],
    'stops.txt': ['stop_id', 'stop_name', 'stop_lat', 'stop_lon'],
    'routes.txt': ['route_id', 'agency_id', 'route_type'],
    'trips.txt': ['route_id', 'service_id', 'trip_id', 'shape_id'],
    'stop_times.txt': ['trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence',
                       'pickup_type', 'drop_off_type', 'shape_dist_traveled', 'timepoint'],
    'calendar.txt': ['service_id', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday',
                     'saturday', 'sunday', 'start_date', 'end_date'],
    'shapes.txt': ['shape_id', 'shape_pt_lat', 'shape_pt_lon', 'shape_pt_sequence',
                   'shape_dist_traveled'],
}
TIME = re.compile(r'^(\d{2,}):([0-5]\d):([0-5]\d)$')
DATE = re.compile(r'^\d{8}$')
ROUTE_TYPES = {'0', '1', '2', '3', '4', '5', '6', '7', '11', '12'}
# A stop time's km may run past its shape's end by rounding, never by more.
SLACK_KM = 0.002


def seconds(t: str) -> int:
    """Seconds from midnight of a GTFS time, hours past 24 allowed."""
    m = TIME.match(t)
    if not m:
        raise ValueError(f'{t!r} is not HH:MM:SS')
    h, mi, s = (int(g) for g in m.groups())
    return h * 3600 + mi * 60 + s


def validate_coords(stops, bbox) -> list[str]:
    """One error per (code, lat, lon) outside `bbox`, [south, west, north, east]."""
    south, west, north, east = bbox
    return [f'stop {code}: {lat}, {lon} is outside the island' for code, lat, lon in stops
            if not (south <= lat <= north and west <= lon <= east)]


def _float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def check_feed(feed: dict[str, list[dict]], bbox) -> list[str]:
    """Every structural error in `feed`, {file name: rows as csv.DictReader gives}."""
    errors = []
    for name, cols in REQUIRED.items():
        if name not in feed:
            errors.append(f'missing file {name}')
        elif feed[name] and (missing := [c for c in cols if c not in feed[name][0]]):
            errors.append(f'{name}: missing columns {", ".join(missing)}')
    if errors:
        return errors

    def ids(name, key):
        seen, dup = set(), set()
        for r in feed[name]:
            (dup if r[key] in seen else seen).add(r[key])
        errors.extend(f'{name}: duplicate {key} {i}' for i in sorted(dup))
        return seen

    agencies, stops = ids('agency.txt', 'agency_id'), ids('stops.txt', 'stop_id')
    routes, trips = ids('routes.txt', 'route_id'), ids('trips.txt', 'trip_id')
    services = ids('calendar.txt', 'service_id')
    shapes: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for r in feed['shapes.txt']:
        seq, d = _float(r['shape_pt_sequence']), _float(r['shape_dist_traveled'])
        if seq is None or d is None or _float(r['shape_pt_lat']) is None \
                or _float(r['shape_pt_lon']) is None:
            errors.append(f"shape {r['shape_id']}: a point that is not numbers")
            continue
        shapes[r['shape_id']].append((seq, d))
    for sid, pts in shapes.items():
        if any(b[0] <= a[0] for a, b in zip(pts, pts[1:])):
            errors.append(f'shape {sid}: point sequence out of order')
        if any(b[1] < a[1] for a, b in zip(pts, pts[1:])):
            errors.append(f'shape {sid}: distance goes backwards')

    for r in feed['routes.txt']:
        if r['agency_id'] not in agencies:
            errors.append(f"route {r['route_id']}: unknown agency {r['agency_id']}")
        if r['route_type'] not in ROUTE_TYPES:
            errors.append(f"route {r['route_id']}: bad route_type {r['route_type']}")
    for c in feed['calendar.txt']:
        if not (DATE.match(c['start_date']) and DATE.match(c['end_date'])) \
                or c['end_date'] < c['start_date']:
            errors.append(f"service {c['service_id']}: bad dates "
                          f"{c['start_date']}-{c['end_date']}")
    shape_of = {}
    for t in feed['trips.txt']:
        for col, known in (('route_id', routes), ('service_id', services),
                           ('shape_id', shapes)):
            if t[col] not in known:
                errors.append(f"trip {t['trip_id']}: unknown {col} {t[col]}")
        shape_of[t['trip_id']] = t['shape_id']

    coords = []
    for s in feed['stops.txt']:
        lat, lon = _float(s['stop_lat']), _float(s['stop_lon'])
        if lat is None or lon is None:
            errors.append(f"stop {s['stop_id']}: coordinates are not numbers")
        else:
            coords.append((s['stop_id'], lat, lon))
    errors += validate_coords(coords, bbox)

    by_trip: dict[str, list[dict]] = defaultdict(list)
    for r in feed['stop_times.txt']:
        if r['trip_id'] not in trips:
            errors.append(f"stop_times: unknown trip {r['trip_id']}")
            continue
        if r['stop_id'] not in stops:
            errors.append(f"trip {r['trip_id']}: unknown stop {r['stop_id']}")
        by_trip[r['trip_id']].append(r)
    for tid in sorted(trips - set(by_trip)):
        errors.append(f'trip {tid}: no stop times')
    for tid, rows in by_trip.items():
        errors += _check_trip(tid, rows, shapes.get(shape_of.get(tid), []))
    return errors


def _check_trip(tid: str, rows: list[dict], shape: list[tuple[int, float]]) -> list[str]:
    """A trip's stop times, in file order, as one feed should carry them."""
    if len(rows) < 2:
        return [f'trip {tid}: only one stop time']
    errors = []
    try:
        seqs = [int(r['stop_sequence']) for r in rows]
    except ValueError:
        return [f'trip {tid}: a stop_sequence that is not a whole number']
    if any(b <= a for a, b in zip(seqs, seqs[1:])):
        errors.append(f'trip {tid}: stop sequence out of order')
    end = shape[-1][1] if shape else None
    last_t = last_d = None
    for r in rows:
        where = f"trip {tid} seq {r['stop_sequence']}"
        try:
            arr, dep = seconds(r['arrival_time']), seconds(r['departure_time'])
        except ValueError as e:
            errors.append(f'{where}: {e}')
            continue
        if dep < arr:
            errors.append(f'{where}: departs before it arrives')
        if last_t is not None and arr < last_t:
            errors.append(f'{where}: time goes backwards')
        last_t = dep
        d = _float(r['shape_dist_traveled'])
        if d is None:
            errors.append(f'{where}: shape_dist_traveled is not a number')
        else:
            if last_d is not None and d < last_d:
                errors.append(f'{where}: distance goes backwards')
            if end is not None and d > end + SLACK_KM:
                errors.append(f'{where}: {d} km is past its shape\'s end, {end} km')
            last_d = d
        if r['pickup_type'] not in ('', '0', '1', '2', '3') \
                or r['drop_off_type'] not in ('', '0', '1', '2', '3'):
            errors.append(f'{where}: bad pickup_type or drop_off_type')
        if r['timepoint'] not in ('', '0', '1'):
            errors.append(f'{where}: bad timepoint {r["timepoint"]}')
    return errors


def stretches(stop_times: list[dict], limits: dict | None = None) -> list[tuple]:
    """(km/h, trip, from, to, km, seconds, printed limit) for each stretch
    between consecutive printed times, in feed order.

    `limits` maps (trip, stop_sequence) to the max_kmh printed on that row;
    a stretch's limit is the highest printed on any of its rows, or None. A
    stretch whose two ends print the same minute has no speed: km/h is None.
    """
    limits = limits or {}
    out, prev = [], {}
    for r in stop_times:
        if r['timepoint'] == '0':
            continue
        tid, p = r['trip_id'], prev.get(r['trip_id'])
        prev[tid] = r
        if p is None:
            continue
        dt = seconds(r['arrival_time']) - seconds(p['departure_time'])
        km = float(r['shape_dist_traveled']) - float(p['shape_dist_traveled'])
        seqs = range(int(p['stop_sequence']), int(r['stop_sequence']) + 1)
        printed = [limits[(tid, s)] for s in seqs if limits.get((tid, s))]
        out.append((km / dt * 3600 if dt > 0 else None, tid, p['stop_id'], r['stop_id'],
                    km, dt, max(printed) if printed else None))
    return out


def read_feed(path: pathlib.Path) -> dict[str, list[dict]]:
    with zipfile.ZipFile(path) as z:
        return {name: list(csv.DictReader(io.TextIOWrapper(z.open(name), 'utf-8')))
                for name in z.namelist() if name.endswith('.txt')}


def island_bbox() -> list[float]:
    regions = json.load(open(ROOT / 'data' / 'regions.json', encoding='utf-8'))
    return next(r['bbox'] for r in regions if r['id'] == 'java')


def main() -> None:
    if not ZIP.exists():
        raise SystemExit(f'{ZIP} is missing; build it with scripts/build_gtfs.py '
                         'and scripts/package.py')
    feed = read_feed(ZIP)
    errors = check_feed(feed, island_bbox())
    print(f'{ZIP.relative_to(ROOT)}: ' + ', '.join(
        f'{name[:-4]} {len(rows)}' for name, rows in feed.items()))
    if errors:
        print(f'\n{len(errors)} errors:')
        for e in errors[:40]:
            print(f'  {e}')
        if len(errors) > 40:
            print(f'  ... and {len(errors) - 40} more')
        sys.exit(1)
    print('structure: no errors')

    limits = {}
    runs = ROOT / 'data' / 'gapeka' / 'timetables.json'
    if runs.exists():
        for run in json.load(open(runs, encoding='utf-8'))['runs']:
            for seq, row in enumerate(run['rows'], 1):
                limits[(run['no'], seq)] = row[2]
    else:
        print(f'  ({runs.relative_to(ROOT)} is missing; speeds go unchecked against limits)')
    every = stretches(feed['stop_times.txt'], limits)
    fast = sorted((s for s in every if s[0] is not None), key=lambda s: -s[0])
    print(f'\n{len(every)} stretches between printed times; {len(every) - len(fast)} print '
          f'the same minute at both ends, and have no speed')
    # Many runs print the same stretch in the same minutes: list each once.
    groups: dict[tuple, list[str]] = defaultdict(list)
    for kmh, tid, a, b, km, dt, limit in fast:
        groups[(round(kmh, 1), a, b, round(km, 3), dt, limit)].append(tid)

    def show(items):
        for (kmh, a, b, km, dt, limit), tids in items:
            runs_ = f'KA {tids[0]}' + (f' and {len(tids) - 1} more' if len(tids) > 1 else '')
            print(f'  {a:>4} > {b:<4} {km:7.3f} km in {dt / 60:3.0f} min = {kmh:5.1f} km/h, '
                  f'printed limit {limit or "none"}: {runs_}')

    print('fastest:')
    show(list(groups.items())[:12])
    over = [(k, v) for k, v in groups.items() if k[5] and k[0] > k[5]]
    print(f'\n{sum(len(v) for _, v in over)} stretches, {len(over)} distinct, faster than '
          f'the highest limit printed over them' + (':' if over else ''))
    show(over)


if __name__ == '__main__':
    main()
