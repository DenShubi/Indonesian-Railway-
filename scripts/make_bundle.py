"""Build the app's animation bundle, data/bundle.json, from GAPEKA 2026.

Reads what the earlier steps committed, and nothing else -- the same inputs
build_gtfs.py reads, so the bundle and the feed cannot disagree:

  data/gapeka/timetables.json    every run, row by row (scripts/parse_gapeka.py)
  data/gapeka/trains.json        the register: category, service, operator, REGULER
                                 or FAKULTATIF, and each row's runs
  data/stations.csv              all 466 printed codes, placed (build_stations.py)
  data/gapeka/run_segments.json  each run's segment keys, and
  gtfs/segments.txt              the segments themselves (build_shapes.py)
  data/regions.json              the published regions, and their lines' colours

The bundle, short keys because the browser downloads it:

  segments  {key: {c: [[lon, lat], ...], d: [km, ...]}}, each segment once,
            shared by every trip that runs it; d is km from the segment's start
  trips     [{n, r, h, c, o, f, g, k}]: run number (unique: the trip's id),
            route, headsign (the station it ends at), register category,
            operator ("KAI" or "KCI"), true when FAKULTATIF, its segment keys
            in order, and its keyframes
  routes    {route id: {name, color, c, g}}: one per service within its
            category, as in the GTFS feed; c is the category, g the published
            region a line belongs to, or ""
  stops     {code: {n, y, x, g}}: all 466, with e: true where build_stations.py
            could only estimate the position
  regions   [{id, name, subtitle, bbox}]: the published regions only

A keyframe is [arr, dep, km, code, flags], times in seconds from midnight,
rolled past 86,400 where the run has crossed it. flags is a bit field: PASS
(1), the train runs through without stopping; ESTIMATED (2), no time is
printed and the time is estimate_times()'s. A printed time is written exactly
as printed; a row printing one side only (an origin, a destination, a timed
pass) has the other side filled from it. Reading "Ls" as a pass and
"Berh Sb" as a stop is an inference: the document has no legend (see
gapeka/timetables.py).

A keyframe's km is where the run's segments join -- the cumulative km at the
row's joint, the very figure gtfs/stop_times.txt writes as
shape_dist_traveled -- not the station's marker projected onto the track. A
routing point (build_shapes.POINTS) can sit up to 0.6 km from its marker, and
the joint is where the train is; projecting the marker would stop it where it
never stands.

The build fails, writing nothing, if any run doubles back where two of its
segments meet, other than at a reversal build_shapes.REVERSALS keeps (the
Ketandan freight in Sidotopo yard), or if the inputs disagree.

The bundle must gzip under TARGET_GZ. If it does not, the untimed passes are
left out -- they carry no printed time, and the segments already give the
geometry they mark -- and the build says so.

Usage:  python scripts/make_bundle.py
"""
import gzip
import json
import math
import pathlib
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_gtfs import (AGENCIES, _load, input_problems, long_names,     # noqa: E402
                        route_id, routes_of, row_km, run_from_record, service_id,
                        FAKULTATIF)
from build_shapes import (TURN_LIMIT, joint_turn, reversal_kept, segment_key,  # noqa: E402
                          station)
from gapeka.timetables import Run, estimate_times                         # noqa: E402

D = ROOT / 'data'
G = ROOT / 'gtfs'

TARGET_GZ = 1_500_000   # bytes, gzipped: the bundle's budget

PASS, ESTIMATED = 1, 2
PASSES = ('pass', 'untimed_pass')

# data/regions.json lists one region that is not one: "java" exists so
# fetch_osm.py can fetch the whole island, and must never reach the picker.
PSEUDO_REGIONS = ('java',)

# ---------------------------------------------------------------------------
# The palette, in one place. Task 13 refines it.
#
# Each register category has a base hue and chroma in OKLCH, as the app's own
# colours are declared (README, "Design"); its services take lightness steps
# in register order, cycling once a category has more services than steps.
# The steps stay between 44% and 68% so every line holds its own on the
# flattened basemap, whose land is about 93% and whose rail is a light grey.
# Hues group the categories into the panel's families: commuter blues,
# airport teals, intercity warm hues, local magentas and violets.
#
# Freight is one neutral grey, the rail grey Task 13 gives freight-only track.
# The twelve published regional lines keep the colours data/regions.json gives
# them, so the regional views look as they did.
# ---------------------------------------------------------------------------
CATEGORY_HUE = {                       # category -> (OKLCH hue, chroma)
    'Commuter Line Daop 1 Jak': (255, 0.14),
    'Commuter Line Bandara Soetta': (220, 0.12),
    'Commuter Line Daop 6 YK': (275, 0.14),
    'Bandara YIA': (190, 0.11),
    'Bandara SMO': (170, 0.11),
    'Argo': (25, 0.16),
    'Eksekutif': (55, 0.15),
    'Eksekutif Campuran': (80, 0.13),
    'Ekonomi Jarak Jauh': (145, 0.14),
    'Ekonomi Lokal': (335, 0.15),
    'Ekonomi Lokal (Feeder)': (305, 0.13),
}
FREIGHT = {'Barang'}
FREIGHT_COLOR = '#8a9099'
LIGHTNESS_STEPS = (0.50, 0.62, 0.44, 0.68, 0.56)   # interleaved: neighbours differ


def oklch_hex(lightness: float, chroma: float, hue: float) -> str:
    """#rrggbb for an OKLCH colour, its chroma reduced until it fits sRGB."""
    h = math.radians(hue)

    def linear(c: float) -> tuple[float, float, float]:
        a, b = c * math.cos(h), c * math.sin(h)
        l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
        m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
        s_ = lightness - 0.0894841775 * a - 1.2914855480 * b
        l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
        return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
                -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
                -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)

    def fits(rgb) -> bool:
        return all(-1e-6 <= v <= 1 + 1e-6 for v in rgb)

    lo, hi = 0.0, chroma
    if not fits(linear(hi)):
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if fits(linear(mid)) else (lo, mid)
        hi = lo

    def encode(v: float) -> int:
        v = min(1.0, max(0.0, v))
        v = 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
        return round(v * 255)

    return '#' + ''.join(f'{encode(v):02x}' for v in linear(hi))


def route_colors(route_rows: dict[str, dict], published: dict[str, str]) -> dict[str, str]:
    """Each route's colour: its published one if it is a regional line, the
    freight grey, or its category's hue at the next lightness step.

    `published` maps a route id to the #rrggbb data/regions.json gives it.
    A category with no hue fails rather than reach the map uncoloured.
    """
    out, step = {}, defaultdict(int)
    for rid, t in route_rows.items():
        cat = t['category']
        if cat in FREIGHT:
            out[rid] = FREIGHT_COLOR
            continue
        if cat not in CATEGORY_HUE:
            raise SystemExit(f'category {cat!r} has no colour; give it a hue in CATEGORY_HUE')
        if rid in published:
            out[rid] = published[rid]
            continue
        hue, chroma = CATEGORY_HUE[cat]
        out[rid] = oklch_hex(LIGHTNESS_STEPS[step[cat] % len(LIGHTNESS_STEPS)], chroma, hue)
        step[cat] += 1
    return out


def published_lines(regions: list[dict], route_rows: dict[str, dict]
                    ) -> dict[str, tuple[str, str]]:
    """route id -> (region id, #rrggbb) for every line a published region colours.

    A region names its lines as the regional timetables did, "Dhoho"; the
    register prints the service as "Commuter Line Dhoho". Each name must be
    exactly one route, or the build fails: a regional view silently losing a
    line, or taking another's colour, is what this guards.
    """
    out = {}
    for region in regions:
        if region['id'] in PSEUDO_REGIONS:
            continue
        for name, color in region.get('colors', {}).items():
            hits = [rid for rid, t in route_rows.items()
                    if t['service'].casefold() == f'commuter line {name}'.casefold()]
            if len(hits) != 1:
                raise SystemExit(f"region {region['id']}: line {name!r} is "
                                 f"{len(hits)} routes in the register, not one")
            out[hits[0]] = (region['id'], '#' + color.upper())
    return out


def keyframes(run: Run, km: list[float]) -> list[list]:
    """The run's keyframes, [arr, dep, km, code, flags], one per printed row.

    `km` is each row's km at its joint (build_gtfs.row_km()). Times are
    estimate_times()'s, which keeps every printed time exactly and estimates
    the rest by those same km.
    """
    out = []
    for row, (arr, dep, estimated), d in zip(run.rows, estimate_times(run, km), km):
        flags = (PASS if row.kind in PASSES else 0) | (ESTIMATED if estimated else 0)
        out.append([arr, dep, round(d, 3), row.code, flags])
    return out


def trip_record(run: Run, train: dict, keys: list[str], km: list[float]) -> dict:
    """The run as the bundle's trip."""
    return {'n': run.no, 'r': route_id(train['category'], train['service']),
            'h': run.rows[-1].name, 'c': train['category'],
            'o': AGENCIES[train['operator']][0],
            'f': service_id(train) == FAKULTATIF, 'g': list(keys),
            'k': keyframes(run, km)}


def doubling_back(runs: list[Run], keys: dict[str, list[str]],
                  lines: dict[str, list[tuple[float, float, float]]]
                  ) -> tuple[list[str], list[str]]:
    """(refused, kept): every place a run turns over TURN_LIMIT where two of
    its segments meet, measured on the segments as the bundle stores them.

    A turn is kept only where build_shapes.REVERSALS names the three stations
    and the run stops there long enough to change ends (reversal_kept()).
    """
    joints = defaultdict(list)
    for run in runs:
        ks = keys[run.no]
        for i in range(1, len(ks)):
            a, s = ks[i - 1].split('>')
            joints[(a, s, ks[i].split('>')[1])].append((run.no, run.rows[i]))
    refused, kept = [], []
    for (a, s, b), calls in sorted(joints.items()):
        into = [(la, lo) for la, lo, _ in lines[segment_key(a, s)]]
        out = [(la, lo) for la, lo, _ in lines[segment_key(s, b)]]
        deg = joint_turn(into, out)
        if deg <= TURN_LIMIT:
            continue
        codes = (station(a), station(s), station(b))
        for no, row in calls:
            r = (row.code, row.name, row.max_kmh, row.arr, row.dep, row.kind)
            why = reversal_kept(codes, r)
            (kept if why else refused).append(
                f'KA {no}: {deg:.0f} degrees at {s}, between {a} and {b}'
                + (f'; kept: {why}' if why else ''))
    return refused, kept


def drop_untimed_passes(trips: list[dict]) -> list[dict]:
    """The trips with their untimed passes' keyframes left out."""
    return [{**t, 'k': [k for k in t['k'] if k[4] != PASS | ESTIMATED]} for t in trips]


def build_bundle(records: list[dict], trains: list[dict], placed: list[dict],
                 keys: dict[str, list[str]],
                 lines: dict[str, list[tuple[float, float, float]]],
                 regions: list[dict]) -> tuple[dict, list[str]]:
    """(the bundle, the reversals kept), from the committed inputs as
    main() loads them; the second is doubling_back()'s kept list.

    `lines` holds each segment's points as (lat, lon, km from its start).
    SystemExit if the inputs disagree or a run doubles back.
    """
    where = {r['code']: r for r in placed}
    train_of: dict[str, dict] = {}
    for t in trains:
        for no in t['runs']:
            if no in train_of:
                raise SystemExit(f"run {no} is in register rows {train_of[no]['no']} "
                                 f"and {t['no']}")
            train_of[no] = t
    runs = [run_from_record(rec) for rec in records]
    problems = input_problems(runs, keys, lines, train_of, where)
    if problems:
        raise SystemExit('the inputs disagree, and nothing was written:\n'
                         + '\n'.join(f'  {p}' for p in problems))
    refused, kept = doubling_back(runs, keys, lines)
    if refused:
        raise SystemExit(f'{len(refused)} calls double back where segments meet, and '
                         'nothing was written:\n' + '\n'.join(f'  {r}' for r in refused))

    lengths = {k: v[-1][2] for k, v in lines.items()}
    trips = [trip_record(run, train_of[run.no], keys[run.no], row_km(keys[run.no], lengths))
             for run in runs]

    route_rows, _, _ = routes_of(trains)
    name = long_names(route_rows)
    published = published_lines(regions, route_rows)
    color = route_colors(route_rows, {rid: c for rid, (_, c) in published.items()})
    used = sorted({k for t in trips for k in t['g']})
    bundle = {
        'regions': [{'id': r['id'], 'name': r['name'], 'subtitle': r.get('subtitle', ''),
                     'bbox': r['bbox']}
                    for r in regions if r['id'] not in PSEUDO_REGIONS],
        'routes': {rid: {'name': name[rid], 'color': color[rid], 'c': t['category'],
                         'g': published.get(rid, ('', ''))[0]}
                   for rid, t in route_rows.items()},
        'stops': {r['code']: {'n': r['name'], 'y': round(float(r['lat']), 5),
                              'x': round(float(r['lon']), 5), 'g': r['region'],
                              **({'e': True} if r['source'] == 'estimated' else {})}
                  for r in placed},
        'segments': {k: {'c': [[round(lo, 5), round(la, 5)] for la, lo, _ in lines[k]],
                         'd': [round(d, 3) for *_, d in lines[k]]} for k in used},
        'trips': trips,
    }
    return bundle, kept


def encode(bundle: dict) -> bytes:
    """The bundle as written: one line with no newline at its end, so git's
    line-ending conversion (core.autocrlf) has nothing to change, and a
    checkout holds the bytes the build wrote."""
    return json.dumps(bundle, separators=(',', ':')).encode('utf-8')


def gz(data: bytes) -> int:
    return len(gzip.compress(data, 9, mtime=0))


def load_lines() -> dict[str, list[tuple[float, float, float]]]:
    """gtfs/segments.txt as {key: [(lat, lon, km from the segment's start)]}."""
    pts: dict[str, list] = defaultdict(list)
    for r in _load(G / 'segments.txt', 'scripts/build_shapes.py'):
        pts[r['segment_id']].append((int(r['pt_sequence']), float(r['pt_lat']),
                                     float(r['pt_lon']), float(r['dist_traveled'])))
    return {k: [p[1:] for p in sorted(v)] for k, v in pts.items()}


def load_inputs() -> tuple:
    """(records, trains, placed, keys, lines, regions), as build_bundle() takes them."""
    return (_load(D / 'gapeka' / 'timetables.json', 'scripts/parse_gapeka.py')['runs'],
            _load(D / 'gapeka' / 'trains.json', 'scripts/parse_gapeka.py')['trains'],
            _load(D / 'stations.csv', 'scripts/build_stations.py'),
            _load(D / 'gapeka' / 'run_segments.json', 'scripts/build_shapes.py'),
            load_lines(),
            json.load(open(D / 'regions.json', encoding='utf-8')))


def main() -> None:
    inputs = load_inputs()
    bundle, kept = build_bundle(*inputs)

    full = encode(bundle)
    lean = encode({**bundle, 'trips': drop_untimed_passes(bundle['trips'])})
    print(f'with every row:            {len(full) / 1e6:5.2f} MB raw, '
          f'{gz(full) / 1e6:5.3f} MB gzipped')
    print(f'without untimed passes:    {len(lean) / 1e6:5.2f} MB raw, '
          f'{gz(lean) / 1e6:5.3f} MB gzipped')
    out = full
    if gz(full) >= TARGET_GZ:
        if gz(lean) >= TARGET_GZ:
            raise SystemExit(f'the bundle gzips over {TARGET_GZ / 1e6:.1f} MB even without '
                             'its untimed passes, and nothing was written')
        print(f'over {TARGET_GZ / 1e6:.1f} MB gzipped with every row: untimed passes left out')
        out = lean
    p = D / 'bundle.json'
    p.write_bytes(out)

    written = json.loads(out)
    frames = [k for t in written['trips'] for k in t['k']]
    passes = sum(k[4] & PASS != 0 for k in frames)
    estimated = sum(k[4] & ESTIMATED != 0 for k in frames)
    fakultatif = sum(t['f'] for t in written['trips'])
    print(f'{p.relative_to(ROOT).as_posix()}: {len(out) / 1e6:.2f} MB, '
          f'{gz(out) / 1e6:.3f} MB gzipped')
    print(f"{len(written['trips'])} trips ({fakultatif} FAKULTATIF) on "
          f"{len(written['routes'])} routes, {len(written['segments'])} segments, "
          f"{len(written['stops'])} stops, {len(written['regions'])} regions")
    print(f'{len(frames)} keyframes: {passes} passes, {estimated} estimated, '
          f'{len(frames) - estimated} printed')
    print(f'no run doubles back where its segments meet, but for {len(kept)} calls kept '
          f'by build_shapes.REVERSALS:')
    for k in kept:
        print(f'  {k}')


if __name__ == '__main__':
    main()
