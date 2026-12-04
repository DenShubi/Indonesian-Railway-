"""Build the GTFS feed from GAPEKA 2026: every timetabled run is a trip.

Reads what the earlier steps committed, and nothing else:

  data/gapeka/timetables.json    every run, row by row (scripts/parse_gapeka.py)
  data/gapeka/trains.json        the register: class, category, service, operator
  data/stations.csv              a coordinate for every printed code (build_stations.py)
  data/gapeka/run_segments.json  each run's segment keys ("KDO>SLO@platforms":
                                 an end may name a routing point), and
  gtfs/segments.txt              the segments themselves (build_shapes.py)

and writes the feed to gtfs/: agency, stops, routes, trips, stop_times,
calendar, shapes and feed_info. scripts/package.py zips it.

Every row of every run is a stop time, 48,685 of them, kind by kind:

  * A pass, timed ("Ls T") or not ("Ls -"), cannot be boarded or left:
    pickup_type and drop_off_type are 1. That rests on reading "Ls" as a pass,
    which is an inference -- the document has no legend (see timetables.py).
  * An untimed stop ("Berh Sb") is an ordinary stop, read as one by the same
    inference.
  * A printed time is written unchanged, timepoint 1. An untimed row gets the
    time estimate_times() interpolates by distance between the printed rows
    either side, timepoint 0, so no consumer takes it for a printed one.
  * Times past midnight are written past 24:00 ("25:03:00"), as GTFS requires
    of a trip that runs into the next day; timetables.json has already rolled
    them past 86,400 seconds.

Distances are km along the run's own track. Each run's shape is its segments
laid end to end, and each row sits where its segment starts (the last row
where the last one ends); runs with the same segment sequence share a shape.
The same km feed estimate_times() and shape_dist_traveled, so the estimated
times and the drawn line agree.

A route is a service within its category, KA_<CATEGORY>_<SERVICE>, and its
agency is the register's operator. The calendar starts on 1 December 2026,
when GAPEKA 2026 takes effect (decree KP-DJKA 116/2026); see END for when it
stops.

FAKULTATIF paths are the exception. The register marks 101 rows FAKULTATIF,
each with an "F" in its number: a path GAPEKA reserves so the train may run,
on days the document does not name. Their trips are kept, but on their own
service, FAKULTATIF, whose calendar is active on no day, so no GTFS consumer
shows them as running. feed_info.txt says so too. The visualizer reads its own
bundle, not this feed, so this does not hide them there.

Usage:  python scripts/build_gtfs.py
"""
import csv
import json
import pathlib
import re
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from gapeka.timetables import Row, Run, estimate_times   # noqa: E402
from build_shapes import key_stations                     # noqa: E402

D = ROOT / 'data'
G = ROOT / 'gtfs'

START = '20261201'      # GAPEKA 2026 takes effect
# GAPEKA prints when it takes effect and never when it ends: an edition stands
# until the next decree replaces it, 22 months in 2025's case. GTFS needs an
# end, and an open-ended one would be a promise no one made, so the feed claims
# one year and lapses: rebuild it on a new edition, or extend it if none came.
END = '20271130'
DAILY = 'DAILY'
FAKULTATIF = 'FAKULTATIF'

# The register names only these two operators in 2026: the airport lines, once
# Railink's, are printed under PT. KCI. An operator not here fails the build
# rather than reach the feed with an invented name or URL.
AGENCIES = {
    'PT. KAI': ('KAI', 'PT Kereta Api Indonesia (Persero)', 'https://www.kai.id'),
    'PT. KCI': ('KCI', 'PT Kereta Commuter Indonesia', 'https://commuterline.id'),
}

PASSES = ('pass', 'untimed_pass')

# The feed's files and their columns, in the order the feed writes them.
COLUMNS = {
    'agency.txt': ['agency_id', 'agency_name', 'agency_url', 'agency_timezone', 'agency_lang'],
    'stops.txt': ['stop_id', 'stop_name', 'stop_lat', 'stop_lon'],
    'routes.txt': ['route_id', 'agency_id', 'route_short_name', 'route_long_name',
                   'route_desc', 'route_type'],
    'trips.txt': ['route_id', 'service_id', 'trip_id', 'trip_short_name', 'trip_headsign',
                  'shape_id'],
    'stop_times.txt': ['trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence',
                       'pickup_type', 'drop_off_type', 'shape_dist_traveled', 'timepoint'],
    'calendar.txt': ['service_id', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday',
                     'saturday', 'sunday', 'start_date', 'end_date'],
    'shapes.txt': ['shape_id', 'shape_pt_lat', 'shape_pt_lon', 'shape_pt_sequence',
                   'shape_dist_traveled'],
    # feed_notes is not a GTFS field; consumers ignore it, and a person reading
    # the feed learns what the FAKULTATIF service is.
    'feed_info.txt': ['feed_publisher_name', 'feed_publisher_url', 'feed_lang',
                      'feed_start_date', 'feed_end_date', 'feed_version', 'feed_notes'],
}
FEED = tuple(COLUMNS)


def gtfs_time(seconds: int) -> str:
    """HH:MM:SS, hours running past 24 for a time after midnight."""
    return f'{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'


def slug(text: str) -> str:
    return re.sub(r'[^A-Z0-9]+', '_', text.upper()).strip('_')


def route_id(category: str, service: str) -> str:
    """KA_<CATEGORY>_<SERVICE>: one route per service within its category."""
    return f'KA_{slug(category)}_{slug(service)}'


def service_id(train: dict) -> str:
    """The calendar a register row's runs keep: DAILY, or FAKULTATIF.

    The class column and the "F" in the number are two prints of one fact;
    a row where they disagree fails rather than pick one.
    """
    fakultatif = train['jenis'] == 'FAKULTATIF'
    if fakultatif != ('F' in train['no']):
        raise ValueError(f"register row {train['no']} is {train['jenis']}, "
                         f"but its number says otherwise")
    return FAKULTATIF if fakultatif else DAILY


def run_from_record(rec: dict) -> Run:
    """A timetables.json record back as the Run parse_runs() made it."""
    return Run(rec['no'], rec['service'], rec['origin'], rec['destination'],
               tuple(Row(*r) for r in rec['rows']))


def row_km(keys: list[str], lengths: dict[str, float]) -> list[float]:
    """Each row's km along the run: where its segment starts, or the last one ends."""
    km = [0.0]
    for key in keys:
        km.append(round(km[-1] + lengths[key], 3))
    return km


def stop_time_for(row: Row, time: tuple[int, int, bool], km: float) -> dict[str, str]:
    """One row's stop time, less its trip and sequence. `time` is what
    estimate_times() gives the row: (arr, dep, estimated)."""
    arr, dep, estimated = time
    shut = '1' if row.kind in PASSES else '0'
    return {'arrival_time': gtfs_time(arr), 'departure_time': gtfs_time(dep),
            'stop_id': row.code, 'pickup_type': shut, 'drop_off_type': shut,
            'shape_dist_traveled': f'{km:.3f}', 'timepoint': '0' if estimated else '1'}


def stop_times_for(run: Run, km: list[float]) -> list[dict[str, str]]:
    """Every row of the run as a stop time, in printed order."""
    out = []
    for seq, (row, time, d) in enumerate(zip(run.rows, estimate_times(run, km), km), 1):
        out.append({'trip_id': run.no, 'stop_sequence': str(seq), **stop_time_for(row, time, d)})
    return out


def assemble_shape(keys: list[str], lines: dict[str, list[tuple[float, float, float]]]
                   ) -> list[tuple[float, float, float]]:
    """The run's segments end to end, as (lat, lon, km) from the run's start.

    Consecutive segments meet exactly (build_shapes.py pins their ends), so
    each after the first drops its first point, the previous one's last.
    """
    out: list[tuple[float, float, float]] = []
    offset = 0.0
    for key in keys:
        line = lines[key]
        if out and out[-1][:2] != line[0][:2]:
            raise ValueError(f'segment {key} does not start where the one before it ends')
        out.extend((la, lo, round(offset + d, 3)) for la, lo, d in line[1 if out else 0:])
        offset = round(offset + line[-1][2], 3)
    return out


def input_problems(runs: list[Run], keys: dict, lines: dict, train_of: dict,
                   placed: dict) -> list[str]:
    """Every way the inputs disagree: a run in no register row, keys that do not
    give back its printed stations or name a segment segments.txt lacks, or a
    station with no coordinate."""
    problems = []
    for run in runs:
        codes = [r.code for r in run.rows]
        ks = keys.get(run.no)
        if run.no not in train_of:
            problems.append(f'run {run.no} is in no register row')
        if not ks or key_stations(ks) != codes:
            problems.append(f'run {run.no}: its segment keys do not give back its stations')
        elif any(k not in lines for k in ks):
            problems.append(f'run {run.no}: a segment key is not in gtfs/segments.txt')
        problems += [f'run {run.no}: {c} has no coordinate' for c in codes if c not in placed]
    return problems


def routes_of(trains: list[dict]) -> tuple[dict[str, dict], dict[str, str], dict[str, Counter]]:
    """The routes, in register order: (route id -> its first register row,
    route id -> its agency's operator, route id -> runs per operator).

    A service's agency is its rows' operator. The one service printed under
    two, Commuter Line Jenggala (twelve rows PT. KCI, KA 506 PT. KAI), takes
    the one most of its runs print. Rows with no runs (R951-R954, empty-stock
    moves with no timetable) make no route.
    """
    operators: dict[str, Counter] = defaultdict(Counter)
    route_rows: dict[str, dict] = {}
    for t in trains:
        if not t['runs']:
            continue
        if t['operator'] not in AGENCIES:
            raise SystemExit(f"register row {t['no']}: operator {t['operator']!r} is not in "
                             f'AGENCIES; give it a name and URL first')
        rid = route_id(t['category'], t['service'])
        seen = route_rows.setdefault(rid, t)
        if (seen['category'], seen['service']) != (t['category'], t['service']):
            raise SystemExit(f"route id {rid} is both {seen['category']}/{seen['service']} "
                             f"and {t['category']}/{t['service']}")
        operators[rid][t['operator']] += len(t['runs'])
    agency_of = {rid: c.most_common(1)[0][0] for rid, c in operators.items()}
    return route_rows, agency_of, dict(operators)


def long_names(route_rows: dict[str, dict]) -> dict[str, str]:
    """Each route's long name: its service, and its category too where another
    route has the same service name.

    A route is a service within its category, so a name can recur: Ambarawa
    and Banyubiru each run once as Eksekutif Campuran and once as Ekonomi
    Jarak Jauh. That is valid GTFS, but two routes a rider cannot tell apart,
    so those become "Ambarawa (Ekonomi Jarak Jauh)" and so on.
    """
    seen = Counter(t['service'].casefold() for t in route_rows.values())
    return {rid: t['service'] if seen[t['service'].casefold()] == 1
            else f"{t['service']} ({t['category']})" for rid, t in route_rows.items()}


def trip_for(run: Run, train: dict, shape_id: str) -> dict[str, str]:
    """The run's trip: its route and calendar from its register row, and the
    name of the station it ends at as its headsign."""
    return {'route_id': route_id(train['category'], train['service']),
            'service_id': service_id(train), 'trip_id': run.no,
            'trip_short_name': run.no, 'trip_headsign': run.rows[-1].name,
            'shape_id': shape_id}


def _load(path: pathlib.Path, rebuild: str):
    if not path.exists():
        raise SystemExit(f'{path} is missing; it is committed - rebuild it with {rebuild}')
    if path.suffix in ('.csv', '.txt'):
        return list(csv.DictReader(open(path, encoding='utf-8')))
    return json.load(open(path, encoding='utf-8'))


def write(name: str, rows) -> int:
    with open(G / name, 'w', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS[name], lineterminator='\n')
        w.writeheader()
        n = 0
        for row in rows:
            w.writerow(row)
            n += 1
    return n


def main() -> None:
    records = _load(D / 'gapeka' / 'timetables.json', 'scripts/parse_gapeka.py')['runs']
    trains = _load(D / 'gapeka' / 'trains.json', 'scripts/parse_gapeka.py')['trains']
    placed = {r['code']: r for r in _load(D / 'stations.csv', 'scripts/build_stations.py')}
    keys = _load(D / 'gapeka' / 'run_segments.json', 'scripts/build_shapes.py')
    lines: dict[str, list] = defaultdict(list)
    for r in _load(G / 'segments.txt', 'scripts/build_shapes.py'):
        lines[r['segment_id']].append((int(r['pt_sequence']), float(r['pt_lat']),
                                       float(r['pt_lon']), float(r['dist_traveled'])))
    lines = {k: [p[1:] for p in sorted(v)] for k, v in lines.items()}
    lengths = {k: v[-1][2] for k, v in lines.items()}

    train_of: dict[str, dict] = {}
    for t in trains:
        for no in t['runs']:
            if no in train_of:
                raise SystemExit(f"run {no} is in register rows {train_of[no]['no']} "
                                 f"and {t['no']}")
            train_of[no] = t
    runs = [run_from_record(rec) for rec in records]
    problems = input_problems(runs, keys, lines, train_of, placed)
    if problems:
        raise SystemExit('the inputs disagree, and nothing was written:\n'
                         + '\n'.join(f'  {p}' for p in problems))

    route_rows, agency_of, operators = routes_of(trains)
    long_name = long_names(route_rows)

    shape_of: dict[tuple, str] = {}
    trips, stop_times, shapes = [], [], []
    for run in runs:
        ks = tuple(keys[run.no])
        if ks not in shape_of:
            shape_of[ks] = sid = f'shp_{len(shape_of) + 1:04d}'
            shapes += [{'shape_id': sid, 'shape_pt_lat': f'{la:.6f}', 'shape_pt_lon': f'{lo:.6f}',
                        'shape_pt_sequence': i, 'shape_dist_traveled': f'{d:.3f}'}
                       for i, (la, lo, d) in enumerate(assemble_shape(ks, lines), 1)]
        trips.append(trip_for(run, train_of[run.no], shape_of[ks]))
        stop_times += stop_times_for(run, row_km(list(ks), lengths))

    G.mkdir(parents=True, exist_ok=True)
    used = sorted({st['stop_id'] for st in stop_times})
    counts = {
        'agency.txt': write('agency.txt', (
            {'agency_id': aid, 'agency_name': name, 'agency_url': url,
             'agency_timezone': 'Asia/Jakarta', 'agency_lang': 'id'}
            for op, (aid, name, url) in AGENCIES.items() if op in agency_of.values())),
        'stops.txt': write('stops.txt', (
            {'stop_id': c, 'stop_name': placed[c]['name'], 'stop_lat': placed[c]['lat'],
             'stop_lon': placed[c]['lon']} for c in used)),
        'routes.txt': write('routes.txt', (
            {'route_id': rid, 'agency_id': AGENCIES[agency_of[rid]][0], 'route_short_name': '',
             'route_long_name': long_name[rid], 'route_desc': t['category'], 'route_type': 2}
            for rid, t in route_rows.items())),
        'trips.txt': write('trips.txt', trips),
        'stop_times.txt': write('stop_times.txt', stop_times),
        'calendar.txt': write('calendar.txt', (
            {'service_id': sid, **{day: on for day in COLUMNS['calendar.txt'][1:8]},
             'start_date': START, 'end_date': END}
            for sid, on in ((DAILY, 1), (FAKULTATIF, 0)))),
        'shapes.txt': write('shapes.txt', shapes),
        'feed_info.txt': write('feed_info.txt', [{
            'feed_publisher_name': 'Indonesian Railway Visualizer (unofficial)',
            'feed_publisher_url': 'https://github.com/DenShubi/Indonesian-Railway-',
            'feed_lang': 'id', 'feed_start_date': START, 'feed_end_date': END,
            'feed_version': 'GAPEKA 2026 (KP-DJKA 116/2026)',
            'feed_notes': 'Unofficial; built from GAPEKA 2026. Trips on service FAKULTATIF '
                          'are paths reserved for trains that may run on days GAPEKA does '
                          'not name; their calendar is active on no day. Times with '
                          'timepoint=0 are estimated by distance, not printed.'}]),
    }

    kinds = Counter(r.kind for run in runs for r in run.rows)
    estimated = sum(st['timepoint'] == '0' for st in stop_times)
    overnight = sum(any(t is not None and t >= 86400 for r in run.rows for t in (r.arr, r.dep))
                    for run in runs)
    fakultatif = sum(t['service_id'] == FAKULTATIF for t in trips)
    for name in FEED:
        size = (G / name).stat().st_size
        print(f'  gtfs/{name:<16}{counts[name]:>7} rows  {size / 1e6:6.2f} MB')
    print(f'{len(trips)} trips on {len(route_rows)} routes, {len(shape_of)} shapes; '
          f'{fakultatif} on the FAKULTATIF service')
    print(f'{len(stop_times)} stop times: {kinds["pass"] + kinds["untimed_pass"]} passes, '
          f'{estimated} estimated, {len(stop_times) - estimated} printed')
    print(f'{overnight} trips run past midnight')
    for rid, c in operators.items():
        if len(c) > 1:
            print(f'  note: {rid} is printed under {", ".join(c)}; its agency is '
                  f'{agency_of[rid]}, the one most of its runs print')


if __name__ == '__main__':
    main()
