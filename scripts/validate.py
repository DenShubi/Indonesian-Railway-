"""Check the published GTFS feed, data/gtfs_java.zip: fail on what is broken.

Fails, exit 1, on what is structurally wrong: a missing file or column,
header-only files included; a required file with no rows; a required field
left empty; a duplicate id; a reference to an unknown agency, route, service,
shape, trip or stop; a route with no trips, or a trip with no stop times (or
one); a calendar day that is not 0 or 1, or a bad date; a feed_info.txt
that is not one row; a stop sequence out of order; a time going backwards or
one GTFS cannot read; a distance going backwards or past its shape's end; or
a stop outside the island. "The island" is the `java` bounding box in
data/regions.json, the one the OSM fetch covers.

This checks this feed's own form, which is stricter than GTFS, and it says
so rather than pass as a general validator. GTFS lets a stop time leave its
times empty where timepoint is 0, and lets stop_times.txt list a trip's rows
in any order, consumers sorting by stop_sequence; it makes shapes.txt,
shape_dist_traveled, timepoint and feed_info.txt optional. build_gtfs.py
writes all of them, every row with a time - an estimated one marked
timepoint 0, never a blank - and every trip's rows in sequence, because the
visualizer and simple consumers read times and order straight from the file.
A blank time or a row out of place here is a regression in build_gtfs.py,
which a general validator would let through, so this one fails on it. Run a
general validator (MobilityData's, say) for what GTFS itself requires.

Reports, without failing, how fast the trains have to go. Between each two
consecutive rows with printed times (timepoint 1), the speed is a distance
over the minutes the timetable gives: the distance tables' km where they print
one for every station pair in the stretch, the routed km along the track,
shape_dist_traveled, where they do not. Estimated times are left out: they
are interpolated by the routed km, so they could only repeat their
neighbours' speed. The fastest stretches are printed with the highest limit
the timetable prints over them (max_kmh in data/gapeka/timetables.json), and
every stretch faster than its limit is listed, by cause:

  * over the limit at the tables' own km: the timetable's minutes are too few
    for its own distances, which is minute rounding (or a limit the train does
    not keep), whatever track the feed draws;
  * over the limit at the routed km, where the tables print none: the routed
    track may be long, or the minutes rounded; a person has to judge.

Stretches over their limit at the routed km but within it at the tables' are
counted apart: the routed track runs longer than the tables there, as at a
routing point short of its station, and the timetable is not at fault.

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
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_shapes import nearest_table_km, table_kms   # noqa: E402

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
    'feed_info.txt': ['feed_publisher_name', 'feed_publisher_url', 'feed_lang'],
}
# Every REQUIRED field must hold something in every row: this feed leaves none
# empty, though GTFS would allow an empty time where timepoint is 0.
DAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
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


def check_feed(feed: dict[str, list[dict]], bbox, headers: dict | None = None) -> list[str]:
    """Every structural error in `feed`, {file name: rows as csv.DictReader gives}.

    `headers` is each file's header, as read_feed() gives it; a file not in it
    is taken to have its first row's columns, so a file with neither rows nor
    a header has no columns at all.
    """
    headers = headers or {}
    errors = []
    for name, cols in REQUIRED.items():
        if name not in feed:
            errors.append(f'missing file {name}')
            continue
        header = headers.get(name) or (list(feed[name][0]) if feed[name] else [])
        if missing := [c for c in cols if c not in header]:
            errors.append(f'{name}: missing columns {", ".join(missing)}')
        elif not feed[name]:
            errors.append(f'{name}: no rows')
    if errors:
        return errors
    for name, cols in REQUIRED.items():
        for i, r in enumerate(feed[name], 2):           # line 1 is the header
            if empty := [c for c in cols if not (r.get(c) or '').strip()]:
                errors.append(f'{name} line {i}: empty {", ".join(empty)}')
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
        if not (r.get('route_short_name') or r.get('route_long_name')):
            errors.append(f"route {r['route_id']}: neither a short nor a long name")
        if r['agency_id'] not in agencies:
            errors.append(f"route {r['route_id']}: unknown agency {r['agency_id']}")
        if r['route_type'] not in ROUTE_TYPES:
            errors.append(f"route {r['route_id']}: bad route_type {r['route_type']}")
    for c in feed['calendar.txt']:
        if not (DATE.match(c['start_date']) and DATE.match(c['end_date'])) \
                or c['end_date'] < c['start_date']:
            errors.append(f"service {c['service_id']}: bad dates "
                          f"{c['start_date']}-{c['end_date']}")
        if bad := [d for d in DAYS if c[d] not in ('0', '1')]:
            errors.append(f"service {c['service_id']}: {', '.join(bad)} not 0 or 1")
    if len(feed['feed_info.txt']) != 1:
        errors.append(f"feed_info.txt: {len(feed['feed_info.txt'])} rows, not one")
    for f in feed['feed_info.txt']:
        for col in ('feed_start_date', 'feed_end_date'):
            if f.get(col) and not DATE.match(f[col]):
                errors.append(f'feed_info.txt: bad {col} {f[col]}')
    shape_of = {}
    for t in feed['trips.txt']:
        for col, known in (('route_id', routes), ('service_id', services),
                           ('shape_id', shapes)):
            if t[col] not in known:
                errors.append(f"trip {t['trip_id']}: unknown {col} {t[col]}")
        shape_of[t['trip_id']] = t['shape_id']
    served = {t['route_id'] for t in feed['trips.txt']}
    errors.extend(f'route {rid}: no trips' for rid in sorted(routes - served))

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


class Stretch(NamedTuple):
    """The run between two consecutive printed times of one trip."""
    trip: str
    a: str                      # the stop it leaves, and
    b: str                      # the stop it reaches
    km: float                   # routed, along the shape
    table_km: float | None      # the tables', where they print every pair in it
    seconds: int
    limit: int | None           # the highest max_kmh printed on any of its rows

    @property
    def kmh(self) -> float | None:
        """By the tables' km where they give one, else the routed km; None
        where both ends print the same minute."""
        km = self.km if self.table_km is None else self.table_km
        return km / self.seconds * 3600 if self.seconds > 0 else None

    @property
    def routed_kmh(self) -> float | None:
        return self.km / self.seconds * 3600 if self.seconds > 0 else None


def stretches(stop_times: list[dict], limits: dict | None = None,
              tables: dict | None = None) -> list[Stretch]:
    """Each stretch between consecutive printed times, in feed order.

    `limits` maps (trip, stop_sequence) to the max_kmh printed on that row.
    `tables` maps a station pair to the km the distance tables print for it
    (build_shapes.table_kms()); a stretch has a table km only if every pair
    of consecutive stops in it has one, each taken as the printed km nearest
    the routed (Alastua - Brumbung prints 5.976 and 6.856, by line).
    """
    limits, tables = limits or {}, tables or {}
    out, since = [], {}
    for r in stop_times:
        tid = r['trip_id']
        if r['timepoint'] == '0':
            if tid in since:
                since[tid].append(r)
            continue
        rows, since[tid] = since.get(tid), [r]
        if rows is None:
            continue
        rows.append(r)
        p = rows[0]
        dist = [float(x['shape_dist_traveled']) for x in rows]
        table = 0.0
        for x, y, d0, d1 in zip(rows, rows[1:], dist, dist[1:]):
            kms = tables.get((x['stop_id'], y['stop_id']))
            if not kms:
                table = None
                break
            table += nearest_table_km(d1 - d0, kms)
        seqs = range(int(p['stop_sequence']), int(r['stop_sequence']) + 1)
        printed = [limits[(tid, s)] for s in seqs if limits.get((tid, s))]
        out.append(Stretch(tid, p['stop_id'], r['stop_id'], dist[-1] - dist[0],
                           None if table is None else round(table, 3),
                           seconds(r['arrival_time']) - seconds(p['departure_time']),
                           max(printed) if printed else None))
    return out


def read_feed(path: pathlib.Path) -> tuple[dict[str, list[dict]], dict[str, list[str]]]:
    """({file name: rows}, {file name: header}) of every .txt file in the zip."""
    feed, headers = {}, {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if name.endswith('.txt'):
                reader = csv.DictReader(io.TextIOWrapper(z.open(name), 'utf-8'))
                feed[name] = list(reader)
                headers[name] = list(reader.fieldnames or [])
    return feed, headers


def island_bbox() -> list[float]:
    regions = json.load(open(ROOT / 'data' / 'regions.json', encoding='utf-8'))
    return next(r['bbox'] for r in regions if r['id'] == 'java')


def main() -> None:
    if not ZIP.exists():
        raise SystemExit(f'{ZIP} is missing; build it with scripts/build_gtfs.py '
                         'and scripts/package.py')
    feed, headers = read_feed(ZIP)
    errors = check_feed(feed, island_bbox(), headers)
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
    tables = {}
    network = ROOT / 'data' / 'gapeka' / 'network.json'
    if network.exists():
        net = json.load(open(network, encoding='utf-8'))
        tables = table_kms(net['corridors'], net.get('pairs', ()))
    else:
        print(f'  ({network.relative_to(ROOT)} is missing; speeds are by routed km only)')
    every = stretches(feed['stop_times.txt'], limits, tables)
    fast = sorted((s for s in every if s.kmh is not None), key=lambda s: -s.kmh)
    tabled = sum(s.table_km is not None for s in every)
    print(f'\n{len(every)} stretches between printed times, {tabled} with a table km for '
          f'every pair in them; {len(every) - len(fast)} print the same minute at both '
          f'ends, and have no speed')

    def group(items, routed=False):
        # Many runs print the same stretch in the same minutes: list each once.
        out: dict[tuple, list[str]] = defaultdict(list)
        for s in items:
            tabled_ = s.table_km is not None and not routed
            out[(round(s.kmh if tabled_ else s.routed_kmh, 1), s.a, s.b,
                 round(s.table_km if tabled_ else s.km, 3), tabled_,
                 s.seconds, s.limit)].append(s.trip)
        return list(out.items())

    def show(items):
        for (kmh, a, b, km, tabled_, dt, limit), tids in items:
            runs_ = f'KA {tids[0]}' + (f' and {len(tids) - 1} more' if len(tids) > 1 else '')
            print(f'  {a:>4} > {b:<4} {km:7.3f} km {"tables" if tabled_ else "routed"} in '
                  f'{dt / 60:3.0f} min = {kmh:5.1f} km/h, printed limit {limit or "none"}: '
                  f'{runs_}')

    def report(title, items):
        groups = group(items)
        print(f'\n{len(items)} stretches, {len(groups)} distinct, {title}'
              + (':' if items else ''))
        show(groups)

    print('fastest:')
    show(group(fast)[:12])
    limited = [s for s in fast if s.limit]
    report('over their limit at the tables\' own km: the printed minutes are too few for '
           'the tables\' distances, minute rounding whatever the track',
           [s for s in limited if s.table_km is not None and s.kmh > s.limit])
    report('over their limit at the routed km, where the tables print no km: the track or '
           'the minutes, for a person to judge',
           [s for s in limited if s.table_km is None and s.kmh > s.limit])
    spared = [s for s in limited if s.table_km is not None and s.kmh <= s.limit < s.routed_kmh]
    print(f'\n({len(spared)} more are over their limit at the routed km but within it at '
          f'the tables\': the routed track runs long there, not the timetable)')
    show(group(spared, routed=True))


if __name__ == '__main__':
    main()
