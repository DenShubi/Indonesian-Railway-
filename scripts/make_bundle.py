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
  categories {category: #rrggbb}: the colour the island view draws track in
            where a category's runs are the ones that count (src/map/trackLayer.ts)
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
import functools
import gzip
import json
import math
import pathlib
import sys
from collections import defaultdict

import numpy as np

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
# The palette, in one place.
#
# Colours are declared in OKLCH, as the app's own are (src/styles.css), and
# compared in OKLab, where distance is close to how different two colours look.
#
# Every colour this build makes holds 3:1 (WCAG 2.1, 1.4.11, non-text contrast)
# against both backgrounds it is drawn on: the map's land, where it is track,
# and the panels' ink, where it is a line's dot. The two together leave a
# lightness band of about 0.50-0.62, so routes are told apart by hue and
# chroma more than by lightness.
#
# Each register category has a base hue and chroma, and its colour, the one
# the island view draws its track in, is that hue at lightness CATEGORY_L.
# Its services take colours from their family's arc of hues (CATEGORY_ARC):
# commuter blues, airport teals, intercity reds through greens, local
# magentas and violets. A route is given the colour in its arc furthest from
# the routes it shares track with, most-shared routes first (route_colors()).
#
# Freight is one neutral grey, the rail grey of freight-only track, and every
# freight route has it. The twelve published regional lines keep the colours
# data/regions.json gives them, so the regional views look as they did; four
# of them fall under 3:1 on the land, and the track layer draws those over a
# darker casing rather than change them.
# ---------------------------------------------------------------------------
LAND = '#e8e9eb'                # no lighter than any ground the app draws on (GROUND.land, the panels)
MIN_CONTRAST = 3.0              # WCAG 2.1 SC 1.4.11

CATEGORY_HUE = {                       # category -> (OKLCH hue, chroma)
    'Commuter Line Daop 1 Jak': (250, 0.14),
    'Commuter Line Daop 6 YK': (285, 0.14),
    'Commuter Line Bandara Soetta': (226, 0.12),
    'Bandara YIA': (195, 0.11),
    'Bandara SMO': (163, 0.11),
    'Argo': (25, 0.16),
    'Eksekutif': (55, 0.15),
    'Eksekutif Campuran': (85, 0.13),
    'Ekonomi Jarak Jauh': (140, 0.14),
    'Ekonomi Lokal': (340, 0.15),
    'Ekonomi Lokal (Feeder)': (310, 0.13),
}
CATEGORY_L = 0.56
INTERCITY_ARC = (-20, 160)
CATEGORY_ARC = {                       # category -> hues its routes may take
    'Commuter Line Daop 1 Jak': (230, 270),
    'Commuter Line Daop 6 YK': (270, 300),
    'Commuter Line Bandara Soetta': (210, 240),
    'Bandara YIA': (180, 215),
    'Bandara SMO': (150, 180),
    'Argo': INTERCITY_ARC,
    'Eksekutif': INTERCITY_ARC,
    'Eksekutif Campuran': INTERCITY_ARC,
    'Ekonomi Jarak Jauh': INTERCITY_ARC,
    'Ekonomi Lokal': (295, 375),
    'Ekonomi Lokal (Feeder)': (295, 330),
}
FREIGHT = {'Barang'}
FREIGHT_COLOR = '#73787f'              # OKLCH 0.57 0.012 255: 3.66:1 on the land

# How far apart, in OKLab, routes sharing track are kept. A generated route
# keeps PUBLISHED_APART from any published line on its track, so a regional
# view's lines stay unmistakable. Between other routes ROUTES_APART is a
# floor, nearly twice a just-noticeable difference (about 0.02 in OKLab),
# since routes are thin lines and small trains: the closest pair the refined
# assignment leaves is 0.040, and without refining 0.036. More cannot be had
# everywhere: 54 intercity routes share the busiest segment, inside one hue
# family and the lightness band above. That family's arc is wide for the
# same reason, crimson through green: at 0-150 degrees, 175 pairs sharing
# track came within 0.05; at -20-160, 112. SPREAD is where spreading stops paying, and the hue
# nearest the category's own is preferred instead.
PUBLISHED_APART = 0.10
ROUTES_APART = 0.038
SPREAD = 0.08
REFINE = 2

# The candidates: hues every 3 degrees, lightness every 0.01, four chromas.
HUE_STEP = 3
LIGHTNESSES = tuple(round(0.44 + 0.01 * i, 2) for i in range(22))
CHROMAS = (0.20, 0.16, 0.12, 0.08)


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


INK = oklch_hex(0.20, 0.008, 50)         # a dark panel, so the palette holds on one too


def _linear(hex_: str) -> tuple[float, float, float]:
    def one(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(one(int(hex_[i:i + 2], 16)) for i in (1, 3, 5))


def contrast(x: str, y: str) -> float:
    """WCAG 2.1 contrast ratio between two #rrggbb colours."""
    def luminance(hex_: str) -> float:
        r, g, b = _linear(hex_)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    lo, hi = sorted((luminance(x), luminance(y)))
    return (hi + 0.05) / (lo + 0.05)


@functools.lru_cache(maxsize=None)
def oklab(hex_: str) -> tuple[float, float, float]:
    """(L, a, b) of a #rrggbb colour."""
    r, g, b = _linear(hex_)
    lms = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
           0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
           0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    l, m, s = (math.copysign(abs(v) ** (1 / 3), v) for v in lms)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def delta_e(x: str, y: str) -> float:
    """OKLab distance between two #rrggbb colours."""
    return math.dist(oklab(x), oklab(y))


def _hue_gap(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


_CANDIDATES: dict[tuple[int, int], list[tuple[str, int]]] = {}


def candidates(arc: tuple[int, int]) -> list[tuple[str, int]]:
    """(#rrggbb, hue) for every candidate colour in a hue arc that holds
    MIN_CONTRAST on the land and on the ink, in a fixed order."""
    if arc not in _CANDIDATES:
        out = {}
        for hue in range(arc[0], arc[1] + 1, HUE_STEP):
            for lightness in LIGHTNESSES:
                for chroma in CHROMAS:
                    c = oklch_hex(lightness, chroma, hue % 360)
                    if (c not in out and contrast(c, LAND) >= MIN_CONTRAST
                            and contrast(c, INK) >= MIN_CONTRAST):
                        out[c] = hue % 360
        _CANDIDATES[arc] = list(out.items())
    return _CANDIDATES[arc]


def track_neighbours(trips: list[dict]) -> dict[str, set[str]]:
    """route id -> the other routes whose runs share a piece of its track.

    A segment and its reverse (A>B, B>A) are one piece of track: both are
    drawn there."""
    on = defaultdict(set)
    for t in trips:
        for key in t['g']:
            a, b = key.split('>')
            on[tuple(sorted((a, b)))].add(t['r'])
    out = {t['r']: set() for t in trips}
    for routes in on.values():
        for r in routes:
            out[r] |= routes - {r}
    return out


def route_colors(route_rows: dict[str, dict], published: dict[str, str],
                 shares: dict[str, set[str]] | None = None) -> dict[str, str]:
    """Each route's colour: its published one if it is a regional line, the
    freight grey, or a colour from its category's arc.

    `published` maps a route id to the #rrggbb data/regions.json gives it;
    `shares` maps a route id to the routes sharing its track
    (track_neighbours()). Routes are coloured most-shared first, then in
    register order, each taking the candidate that is, in turn: furthest from
    the published lines on its track, up to PUBLISHED_APART; furthest from the
    routes on its track already coloured, up to SPREAD; nearest its category's
    own hue; furthest from those routes outright; and first in candidates()
    order. Then each is chosen again, in the same order, against all its
    neighbours, REFINE times over, which lifts the ones the first pass left
    till last. The result depends on the register alone.

    A category with no hue fails rather than reach the map uncoloured.
    """
    shares = shares or {}
    out: dict[str, str] = {}
    for rid, t in route_rows.items():
        cat = t['category']
        if cat in FREIGHT:
            out[rid] = FREIGHT_COLOR
        elif cat not in CATEGORY_HUE:
            raise SystemExit(f'category {cat!r} has no colour; give it a hue in CATEGORY_HUE')
        elif rid in published:
            out[rid] = published[rid]
    order = list(route_rows)
    todo = sorted((rid for rid in order if rid not in out),
                  key=lambda rid: (-len(shares.get(rid, ())), order.index(rid)))
    for _ in range(1 + REFINE):
        for rid in todo:
            out[rid] = _furthest(rid, route_rows[rid]['category'], out, published,
                                 sorted(shares.get(rid, ())))
    return {rid: out[rid] for rid in order}


def _distances(points: np.ndarray, color: str) -> np.ndarray:
    """OKLab distance from each of `points` to `color`, written out
    term by term so it rounds the same on every machine."""
    l, a, b = oklab(color)
    return np.sqrt((points[:, 0] - l) ** 2 + (points[:, 1] - a) ** 2
                   + (points[:, 2] - b) ** 2)


def _furthest(rid: str, cat: str, out: dict[str, str], published: dict[str, str],
              neighbours: list[str]) -> str:
    """route_colors()'s choice for one route, given the colours so far."""
    pool = candidates(CATEGORY_ARC[cat])
    points = np.array([oklab(c) for c, _ in pool])
    base = CATEGORY_HUE[cat][0]
    apart = np.full(len(pool), np.inf)
    from_lines = np.full(len(pool), np.inf)
    for other in neighbours:
        if other in out and other != rid:
            d = _distances(points, out[other])
            apart = np.minimum(apart, d)
            if other in published:
                from_lines = np.minimum(from_lines, d)
    gap = np.array([-_hue_gap(hue, base) for _, hue in pool])
    first = -np.arange(len(pool))
    best = np.lexsort((first, apart, gap, np.minimum(apart, SPREAD),
                       np.minimum(from_lines, PUBLISHED_APART)))[-1]
    return pool[best][0]


def category_colors(categories) -> dict[str, str]:
    """category -> the colour its track is drawn in on the island view: its
    base hue at CATEGORY_L, or the freight grey. In the order given."""
    out = {}
    for cat in categories:
        if cat in FREIGHT:
            out[cat] = FREIGHT_COLOR
        elif cat in CATEGORY_HUE:
            hue, chroma = CATEGORY_HUE[cat]
            out[cat] = oklch_hex(CATEGORY_L, chroma, hue)
        else:
            raise SystemExit(f'category {cat!r} has no colour; give it a hue in CATEGORY_HUE')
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
    color = route_colors(route_rows, {rid: c for rid, (_, c) in published.items()},
                         track_neighbours(trips))
    used = sorted({k for t in trips for k in t['g']})
    bundle = {
        'regions': [{'id': r['id'], 'name': r['name'], 'subtitle': r.get('subtitle', ''),
                     'bbox': r['bbox']}
                    for r in regions if r['id'] not in PSEUDO_REGIONS],
        'routes': {rid: {'name': name[rid], 'color': color[rid], 'c': t['category'],
                         'g': published.get(rid, ('', ''))[0]}
                   for rid, t in route_rows.items()},
        'categories': category_colors(sorted({t['category'] for t in route_rows.values()})),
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
