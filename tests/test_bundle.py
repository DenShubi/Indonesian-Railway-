"""The app's bundle: every run a trip, every row a keyframe, segments shared.

The rule tests build runs by hand, so each shows one rule. The rest hold the
committed data/bundle.json to the timetables, the GTFS feed and the segment
library it was built from.
"""
import csv
import gzip
import json
import math
import pathlib
import random
from collections import defaultdict

import pytest

from conftest import committed
from scripts.build_gtfs import row_km, run_from_record
from scripts.gapeka.timetables import Row, Run
from scripts.make_bundle import (CATEGORY_ARC, CATEGORY_HUE, ESTIMATED, FREIGHT,
                                 FREIGHT_COLOR, INK, LAND, MIN_CONTRAST, PASS,
                                 PUBLISHED_APART, ROUTES_APART, TARGET_GZ, build_bundle,
                                 candidates, category_colors, contrast, delta_e, doubling_back,
                                 drop_untimed_passes, encode, keyframes, load_inputs,
                                 oklab, oklch_hex, published_lines, route_colors,
                                 track_neighbours, trip_record)

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUNDLE_PATH = ROOT / 'data' / 'bundle.json'

PRINTED = ('origin', 'destination', 'stop', 'pass')
UNTIMED = ('untimed_pass', 'untimed_stop')

# A small run, one row of each kind: origin 08:00, an untimed stop, a timed
# stop 08:10-08:11, a timed pass at 08:15, an untimed pass, and the
# destination at 08:25.
RUN = Run('9', 'Test', 'A', 'F', (
    Row('A', 'Alpha', 90, None, 28800, 'origin', ''),
    Row('B', 'Bravo', 90, None, None, 'untimed_stop', ''),
    Row('C', 'Charlie', 90, 29400, 29460, 'stop', ''),
    Row('D', 'Delta', 90, 29700, 29700, 'pass', ''),
    Row('E', 'Echo', 90, None, None, 'untimed_pass', ''),
    Row('F', 'Foxtrot', 90, 30300, None, 'destination', ''),
))
KEYS = ['A>B', 'B>C', 'C>D', 'D>E', 'E>F']
LENGTHS = {'A>B': 3.0, 'B>C': 7.0, 'C>D': 5.0, 'D>E': 2.5, 'E>F': 7.5}
TRAIN = {'no': '9', 'jenis': 'REGULER', 'category': 'Argo', 'service': 'Test',
         'operator': 'PT. KAI', 'runs': ['9']}


# --- rules ------------------------------------------------------------------

def test_every_row_is_a_keyframe_with_its_printed_or_estimated_time():
    k = keyframes(RUN, [0.0, 3.0, 10.0, 15.0, 17.5, 25.0])
    assert k == [
        [28800, 28800, 0.0, 'A', 0],                       # origin: arrives as it departs
        [28980, 28980, 3.0, 'B', ESTIMATED],               # 3 of 10 km into 08:00-08:10
        [29400, 29460, 10.0, 'C', 0],
        [29700, 29700, 15.0, 'D', PASS],
        [29850, 29850, 17.5, 'E', PASS | ESTIMATED],       # 2.5 of 10 km into 08:15-08:25
        [30300, 30300, 25.0, 'F', 0],
    ]


def test_a_pass_is_flagged_as_one_and_a_stop_is_not():
    flags = [f for *_, f in keyframes(RUN, [0.0, 3.0, 10.0, 15.0, 17.5, 25.0])]
    assert [bool(f & PASS) for f in flags] == [False, False, False, True, True, False]


def test_keyframe_km_are_where_the_run_s_segments_join():
    trip = trip_record(RUN, TRAIN, KEYS, row_km(KEYS, LENGTHS))
    assert [k[2] for k in trip['k']] == [0.0, 3.0, 10.0, 15.0, 17.5, 25.0]
    assert trip['g'] == KEYS


def test_a_trip_carries_its_route_category_operator_and_headsign():
    trip = trip_record(RUN, TRAIN, KEYS, row_km(KEYS, LENGTHS))
    assert {k: trip[k] for k in 'nrhcof'} == {
        'n': '9', 'r': 'KA_ARGO_TEST', 'h': 'Foxtrot', 'c': 'Argo', 'o': 'KAI', 'f': False}


def test_a_fakultatif_run_is_marked_as_one():
    train = {**TRAIN, 'no': '9F', 'jenis': 'FAKULTATIF'}
    assert trip_record(RUN, train, KEYS, row_km(KEYS, LENGTHS))['f'] is True


def test_leaving_out_untimed_passes_leaves_every_other_row():
    trip = trip_record(RUN, TRAIN, KEYS, row_km(KEYS, LENGTHS))
    lean = drop_untimed_passes([trip])[0]
    assert [k[3] for k in lean['k']] == ['A', 'B', 'C', 'D', 'F']
    assert [k[3] for k in trip['k']] == ['A', 'B', 'C', 'D', 'E', 'F']


def test_oklch_converts_exactly_at_the_srgb_primaries():
    assert oklch_hex(0.627955, 0.257683, 29.2339) == '#ff0000'
    assert oklch_hex(0.866432, 0.294827, 142.4953) == '#00ff00'
    assert oklch_hex(0.452014, 0.313214, 264.052) == '#0000ff'


def test_a_colour_outside_srgb_keeps_its_lightness_and_hue_and_loses_chroma():
    r, g, b = (int(oklch_hex(0.5, 0.4, 145)[i:i + 2], 16) for i in (1, 3, 5))
    assert g > r and g > b and all(0 <= v <= 255 for v in (r, g, b))


ROWS = {
    'KA_ARGO_X': {'category': 'Argo', 'service': 'X'},
    'KA_ARGO_Y': {'category': 'Argo', 'service': 'Y'},
    'KA_BARANG_Z': {'category': 'Barang', 'service': 'Z'},
    'KA_EKONOMI_LOKAL_COMMUTER_LINE_DHOHO': {'category': 'Ekonomi Lokal',
                                             'service': 'Commuter Line Dhoho'},
}


def test_contrast_is_wcag_s_ratio_of_relative_luminances():
    assert contrast('#ffffff', '#000000') == pytest.approx(21.0)
    assert contrast('#777777', '#ffffff') == pytest.approx(4.48, abs=0.01)
    assert contrast('#E9A13B', LAND) == pytest.approx(1.80, abs=0.01)   # Jenggala


def test_oklab_distance_is_zero_for_one_colour_and_one_from_black_to_white():
    assert delta_e('#3475c4', '#3475c4') == 0
    assert delta_e('#000000', '#ffffff') == pytest.approx(1.0, abs=1e-4)
    assert oklab('#ffffff')[0] == pytest.approx(1.0, abs=1e-4)


def test_every_ground_the_app_draws_on_is_at_least_as_light_as_land():
    """LAND is the darkest light ground the palette is held to: the app's map land
    and its light panels are all at least as light, so a colour that holds 3:1 on
    LAND holds it on each of them. INK is the dark panel colour, kept so the
    palette holds on a dark ground too."""
    import re
    basemap = (ROOT / 'src' / 'map' / 'basemap.ts').read_text(encoding='utf-8')
    styles = (ROOT / 'src' / 'styles.css').read_text(encoding='utf-8')
    land = re.search(r"\bland: '(#[0-9a-f]{6})'", basemap).group(1)
    grounds = [land] + [re.search(rf'--{name}: (#[0-9a-f]{{6}});', styles).group(1)
                        for name in ('bg', 'surface', 'raised')]
    for ground in grounds:
        assert contrast(ground, '#000000') >= contrast(LAND, '#000000'), ground
    assert INK == oklch_hex(0.20, 0.008, 50)


def test_every_generated_colour_holds_3_to_1_on_the_map_and_on_the_panels():
    for color in route_colors(ROWS, {}).values():
        assert contrast(color, LAND) >= MIN_CONTRAST and contrast(color, INK) >= MIN_CONTRAST


def test_every_candidate_colour_holds_3_to_1_on_the_map_and_on_the_panels():
    for arc in set(CATEGORY_ARC.values()):
        for color, _ in candidates(arc):
            assert contrast(color, LAND) >= MIN_CONTRAST, (arc, color)
            assert contrast(color, INK) >= MIN_CONTRAST, (arc, color)


def test_freight_is_one_neutral_grey_that_holds_3_to_1():
    colors = route_colors(ROWS, {})
    assert colors['KA_BARANG_Z'] == FREIGHT_COLOR
    _, a, b = oklab(FREIGHT_COLOR)
    assert (a * a + b * b) ** 0.5 < 0.02
    assert contrast(FREIGHT_COLOR, LAND) >= MIN_CONTRAST
    assert contrast(FREIGHT_COLOR, INK) >= MIN_CONTRAST


def test_routes_sharing_track_are_coloured_apart():
    rows = {f'KA_ARGO_{i}': {'category': 'Argo', 'service': str(i)} for i in range(6)}
    together = {r: set(rows) - {r} for r in rows}
    colors = route_colors(rows, {}, together)
    assert len(set(colors.values())) == 6
    assert min(delta_e(colors[a], colors[b]) for a in rows for b in rows if a < b) >= 0.08


def test_a_route_sharing_track_with_a_published_line_keeps_well_away_from_its_colour():
    # Garut's green against the intercity arc, which runs through green.
    rows = {'KA_EKONOMI_LOKAL_COMMUTER_LINE_GARUT': {'category': 'Ekonomi Lokal',
                                                    'service': 'Commuter Line Garut'},
            'KA_EKONOMI_JARAK_JAUH_SERAYU': {'category': 'Ekonomi Jarak Jauh',
                                             'service': 'Serayu'}}
    garut, serayu = rows
    colors = route_colors(rows, {garut: '#6AA84F'}, {garut: {serayu}, serayu: {garut}})
    assert delta_e(colors[serayu], '#6AA84F') >= PUBLISHED_APART


def test_a_route_keeps_its_category_s_hue_family():
    colors = route_colors(ROWS, {})
    for rid in ('KA_ARGO_X', 'KA_ARGO_Y'):
        _, a, b = oklab(colors[rid])
        hue = math.degrees(math.atan2(b, a)) % 360
        lo, hi = CATEGORY_ARC['Argo']
        assert any(lo - 3 <= h <= hi + 3 for h in (hue - 360, hue, hue + 360)), (rid, hue)


def test_route_colours_do_not_hang_on_the_order_of_the_shares_or_the_published_lines():
    # The colours depend on the register's order, which route_rows carries. The
    # shares come from track_neighbours(), whose sets fill in whatever order
    # the trips come, and published lines from a JSON object: neither order may
    # reach the colours. Routes sharing track with the same number of others
    # are coloured in turn, so a different order here would colour them
    # differently.
    rows = {f'KA_ARGO_{i}': {'category': 'Argo', 'service': str(i)} for i in range(6)}
    rows['KA_EKONOMI_LOKAL_X'] = {'category': 'Ekonomi Lokal', 'service': 'X'}
    ids = list(rows)
    pairs = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (0, 3), (2, 5), (1, 6), (4, 6)]
    shares = {rid: set() for rid in ids}
    for a, b in pairs:
        shares[ids[a]].add(ids[b])
        shares[ids[b]].add(ids[a])
    published = {'KA_EKONOMI_LOKAL_X': '#6AA84F', 'KA_ARGO_5': '#E4572E'}
    expected = route_colors(rows, published, shares)
    for seed in range(8):
        rng = random.Random(seed)
        keys = list(shares)
        rng.shuffle(keys)
        shuffled = {}
        for rid in keys:
            members = sorted(shares[rid])
            rng.shuffle(members)
            shuffled[rid] = set(members)
        pub = list(published.items())
        rng.shuffle(pub)
        assert route_colors(rows, dict(pub), shuffled) == expected, seed


def test_a_published_line_keeps_its_colour():
    colors = route_colors(ROWS, {'KA_EKONOMI_LOKAL_COMMUTER_LINE_DHOHO': '#E4572E'})
    assert colors['KA_EKONOMI_LOKAL_COMMUTER_LINE_DHOHO'] == '#E4572E'


def test_routes_share_track_when_their_runs_share_a_piece_of_it_either_way():
    trips = [{'r': 'P', 'g': ['A>B', 'B>C']}, {'r': 'Q', 'g': ['C>B']},
             {'r': 'R', 'g': ['D>E']}, {'r': 'P', 'g': ['E>F']}]
    assert track_neighbours(trips) == {'P': {'Q'}, 'Q': {'P'}, 'R': set()}


def test_each_category_has_one_colour_freight_its_grey_all_at_3_to_1():
    colors = category_colors(['Argo', 'Barang', 'Eksekutif'])
    assert list(colors) == ['Argo', 'Barang', 'Eksekutif']
    assert colors['Barang'] == FREIGHT_COLOR
    for color in colors.values():
        assert contrast(color, LAND) >= MIN_CONTRAST and contrast(color, INK) >= MIN_CONTRAST


def test_the_category_colours_are_told_apart():
    colors = category_colors(sorted(CATEGORY_HUE) + sorted(FREIGHT))
    names = sorted(colors)
    assert min(delta_e(colors[a], colors[b]) for a in names for b in names if a < b) >= 0.05


def test_a_category_with_no_colour_fails():
    with pytest.raises(SystemExit, match='Kereta Hantu'):
        route_colors({'KA_K_Q': {'category': 'Kereta Hantu', 'service': 'Q'}}, {})


def test_a_region_s_line_is_found_by_its_service_and_the_island_is_not_a_region():
    regions = [{'id': 'surabaya', 'colors': {'Dhoho': 'e4572e'}},
               {'id': 'java', 'colors': {'Ghost': '000000'}}]
    assert published_lines(regions, ROWS) == {
        'KA_EKONOMI_LOKAL_COMMUTER_LINE_DHOHO': ('surabaya', '#E4572E')}


def test_a_region_s_line_the_register_lacks_fails():
    with pytest.raises(SystemExit, match='Prameks'):
        published_lines([{'id': 'yogyakarta', 'colors': {'Prameks': '2e8b74'}}], ROWS)


def _line(*lonlats):
    """A segment's points, (lat, lon, km), from (lon, lat) pairs; km unused here."""
    return [(la, lo, 0.0) for lo, la in lonlats]


def test_a_run_turning_back_where_two_segments_meet_is_refused():
    run = Run('7', 'T', 'P', 'R', (Row('P', 'P', 90, None, 0, 'origin', ''),
                                    Row('Q', 'Q', 90, 60, 60, 'pass', ''),
                                    Row('R', 'R', 90, 120, None, 'destination', '')))
    east = _line((110.000, -7.0), (110.005, -7.0), (110.010, -7.0))
    lines = {'P>Q': east, 'Q>R': east[::-1]}
    refused, kept = doubling_back([run], {'7': ['P>Q', 'Q>R']}, lines)
    assert len(refused) == 1 and 'KA 7' in refused[0] and not kept
    lines['Q>R'] = _line((110.010, -7.0), (110.015, -7.0))
    assert doubling_back([run], {'7': ['P>Q', 'Q>R']}, lines) == ([], [])


# --- the committed bundle ---------------------------------------------------

@pytest.fixture(scope='module')
def bundle_bytes() -> bytes:
    if not BUNDLE_PATH.exists():
        committed(BUNDLE_PATH, 'scripts/make_bundle.py')
    return BUNDLE_PATH.read_bytes()


@pytest.fixture(scope='module')
def bundle(bundle_bytes) -> dict:
    return json.loads(bundle_bytes)


@pytest.fixture(scope='module')
def runs() -> list[Run]:
    path = ROOT / 'data' / 'gapeka' / 'timetables.json'
    if not path.exists():
        committed(path, 'scripts/parse_gapeka.py')
    return [run_from_record(r) for r in json.loads(path.read_text(encoding='utf-8'))['runs']]


@pytest.fixture(scope='module')
def trips(bundle) -> dict[str, dict]:
    return {t['n']: t for t in bundle['trips']}


def test_the_bundle_holds_every_run_once_and_every_station(bundle, trips, runs):
    assert len(bundle['trips']) == len(trips) == len(runs) == 2089
    assert set(trips) == {r.no for r in runs}
    assert len(bundle['stops']) == 466


def test_every_printed_time_reaches_the_bundle_unchanged(trips, runs):
    for run in runs:
        k = trips[run.no]['k']
        assert len(k) == len(run.rows), run.no
        for row, frame in zip(run.rows, k):
            assert frame[3] == row.code
            if row.kind in PRINTED:
                assert not frame[4] & ESTIMATED, (run.no, row.code)
                assert frame[0] == (row.arr if row.arr is not None else row.dep), run.no
                assert frame[1] == (row.dep if row.dep is not None else row.arr), run.no
            else:
                assert frame[4] & ESTIMATED, (run.no, row.code)


def test_a_pass_is_flagged_as_one(trips, runs):
    assert trips['1']['k'][1][3:] == ['TES', PASS]          # KA 1 runs through Tandes
    for run in runs:
        for row, frame in zip(run.rows, trips[run.no]['k']):
            assert bool(frame[4] & PASS) == (row.kind in ('pass', 'untimed_pass'))


# Review Focus 3
def test_keyframe_distances_and_times_never_decrease(bundle):
    for t in bundle['trips']:
        ds = [k[2] for k in t['k']]
        assert ds == sorted(ds), t['n']
        times = [x for k in t['k'] for x in k[:2]]
        assert times == sorted(times), t['n']


def test_no_run_calls_at_a_station_twice(bundle):
    for t in bundle['trips']:
        codes = [k[3] for k in t['k']]
        assert len(codes) == len(set(codes)), t['n']


def test_keyframes_match_the_gtfs_feed_time_for_time_and_km_for_km(trips):
    path = ROOT / 'gtfs' / 'stop_times.txt'
    if not path.exists():
        committed(path, 'scripts/build_gtfs.py')
    rows = defaultdict(list)
    for r in csv.DictReader(open(path, encoding='utf-8')):
        rows[r['trip_id']].append(r)

    def secs(t):
        h, m, s = map(int, t.split(':'))
        return h * 3600 + m * 60 + s
    assert set(rows) == set(trips)
    for no, st in rows.items():
        st.sort(key=lambda r: int(r['stop_sequence']))
        for r, k in zip(st, trips[no]['k']):
            assert [secs(r['arrival_time']), secs(r['departure_time']),
                    float(r['shape_dist_traveled']), r['stop_id']] == k[:4], no
            assert (r['timepoint'] == '0') == bool(k[4] & ESTIMATED), no
            assert (r['pickup_type'] == '1') == bool(k[4] & PASS), no


def test_every_trip_s_segments_are_in_the_bundle_and_meet_end_to_end(bundle):
    segs = bundle['segments']
    used = set()
    for t in bundle['trips']:
        assert len(t['g']) == len(t['k']) - 1, t['n']
        for a, b in zip(t['g'], t['g'][1:]):
            assert segs[a]['c'][-1] == segs[b]['c'][0], (t['n'], a, b)
        km = 0.0
        for key, k in zip(t['g'], t['k'][1:]):
            km = round(km + segs[key]['d'][-1], 3)
            assert k[2] == km, (t['n'], key)
        used.update(t['g'])
    assert used == set(segs)
    for key, s in segs.items():
        assert len(s['c']) == len(s['d']) >= 2 and s['d'][0] == 0, key
        assert s['d'] == sorted(s['d']), key


def test_no_run_doubles_back_but_the_named_reversals(bundle, runs):
    lines = {k: [(la, lo, d) for (lo, la), d in zip(s['c'], s['d'])]
             for k, s in bundle['segments'].items()}
    keys = {t['n']: t['g'] for t in bundle['trips']}
    refused, kept = doubling_back(runs, keys, lines)
    assert refused == []
    assert sorted(k.split(':')[0] for k in kept) == sorted(
        ['KA 2763F', 'KA 2764F'] + [f'KA {n}' for n in range(595, 605)])
    assert all((' at SDT,' in k) == k.startswith(('KA 2763F', 'KA 2764F')) for k in kept)
    assert all(' at SLO' in k for k in kept if not k.startswith(('KA 2763F', 'KA 2764F')))


def test_the_island_pseudo_region_does_not_reach_the_picker(bundle):
    assert [r['id'] for r in bundle['regions']] == ['surabaya', 'bandung', 'yogyakarta']


def test_the_published_lines_keep_their_colours(bundle):
    regions = json.loads((ROOT / 'data' / 'regions.json').read_text(encoding='utf-8'))
    for region in regions:
        if region['id'] == 'java':
            continue
        for name, color in region['colors'].items():
            hits = [r for r in bundle['routes'].values()
                    if r['name'] == f'Commuter Line {name}']
            assert len(hits) == 1, name
            assert (hits[0]['color'], hits[0]['g']) == ('#' + color, region['id'])
    assert sum(r['g'] != '' for r in bundle['routes'].values()) == 12


# The palette, held to the rules above over the whole island. The figures
# before this palette: 53 generated colours and four published lines under 3:1
# on the land, 37 under it on the panels, and 201 pairs of routes sharing track
# within OKLab dE 0.05 (scripts in the Task 13 report).

def _route_track(bundle):
    track = defaultdict(set)
    for t in bundle['trips']:
        track[t['r']].update(t['g'])
    return track


def test_every_track_colour_holds_3_to_1_on_the_map_but_the_published_lines(bundle):
    """The published lines keep their colours whatever their contrast; the
    track layer draws the four that fall short over a darker casing."""
    short = []
    for r in bundle['routes'].values():
        if contrast(r['color'], LAND) < MIN_CONTRAST:
            short.append(r['name'])
        elif not r['g']:
            assert contrast(r['color'], INK) >= MIN_CONTRAST, r['name']
    assert sorted(short) == ['Commuter Line Garut', 'Commuter Line Jenggala',
                             'Commuter Line Penataran', 'Commuter Line Supas']
    for name, color in bundle['categories'].items():
        assert contrast(color, LAND) >= MIN_CONTRAST, name
        assert contrast(color, INK) >= MIN_CONTRAST, name


def test_routes_sharing_track_are_never_within_a_glance_of_each_other(bundle):
    """ROUTES_APART is a floor, not a target: 54 intercity routes share the
    busiest segment, inside one hue family and a lightness band that 3:1 on
    both backgrounds narrows to about 0.1, so they cannot all sit 0.05 apart.
    Freight is one grey by design and is left out of the count."""
    track, routes = _route_track(bundle), bundle['routes']
    close = []
    for a in sorted(routes):
        for b in sorted(routes):
            if a < b and track[a] & track[b] and not (
                    routes[a]['c'] in FREIGHT and routes[b]['c'] in FREIGHT):
                d = delta_e(routes[a]['color'], routes[b]['color'])
                if d < ROUTES_APART:
                    close.append((a, b, round(d, 3)))
                if routes[a]['g'] or routes[b]['g']:
                    if routes[a]['g'] and routes[b]['g']:
                        continue                 # both published: as data/regions.json has them
                    # The freight grey is fixed, and no grey in the lightness band
                    # sits 0.10 from Prameks' muted teal; it is a neutral against
                    # a colour all the same.
                    freight = routes[a]['c'] in FREIGHT or routes[b]['c'] in FREIGHT
                    assert d >= (0.09 if freight else PUBLISHED_APART), (a, b, round(d, 3))
    assert close == []


def test_the_bundle_carries_each_category_s_colour(bundle):
    assert set(bundle['categories']) == {r['c'] for r in bundle['routes'].values()}
    assert bundle['categories']['Barang'] == FREIGHT_COLOR


def test_every_trip_s_route_exists_and_every_route_has_a_trip(bundle):
    assert {t['r'] for t in bundle['trips']} == set(bundle['routes'])
    assert len(bundle['routes']) == 144
    for r in bundle['routes'].values():
        assert len(r['color']) == 7 and r['color'].startswith('#')


def test_fakultatif_runs_are_the_register_s(bundle):
    assert sum(t['f'] for t in bundle['trips']) == 135
    assert all(t['f'] == ('F' in t['n']) for t in bundle['trips'])


# Each field held to the file it comes from. Reproducing the bundle (the last
# test) proves only that the build is deterministic, not that it is right: a
# build writing every segment as [lat, lon] reproduces itself perfectly.

def _rows(path: pathlib.Path, rebuild: str) -> list[dict]:
    if not path.exists():
        committed(path, rebuild)
    return list(csv.DictReader(open(path, encoding='utf-8')))


def _json(path: pathlib.Path, rebuild: str):
    if not path.exists():
        committed(path, rebuild)
    return json.loads(path.read_text(encoding='utf-8'))


def test_every_segment_is_gtfs_segments_txt_point_for_point_as_lon_lat(bundle):
    points = defaultdict(list)
    for r in _rows(ROOT / 'gtfs' / 'segments.txt', 'scripts/build_shapes.py'):
        points[r['segment_id']].append((int(r['pt_sequence']), r))
    assert set(points) == set(bundle['segments'])
    for key, pts in points.items():
        pts = [r for _, r in sorted(pts, key=lambda p: p[0])]
        seg = bundle['segments'][key]
        assert seg['c'] == [[round(float(r['pt_lon']), 5), round(float(r['pt_lat']), 5)]
                            for r in pts], key
        assert seg['d'] == [round(float(r['dist_traveled']), 3) for r in pts], key
    # Java lies between 105 and 115 degrees east and 5 and 9 south: lon first.
    for seg in bundle['segments'].values():
        assert all(105 < lon < 115 and -9 < lat < -5 for lon, lat in seg['c'])


def test_every_stop_is_its_row_of_stations_csv(bundle):
    rows = _rows(ROOT / 'data' / 'stations.csv', 'scripts/build_stations.py')
    assert set(bundle['stops']) == {r['code'] for r in rows}
    for r in rows:
        stop = bundle['stops'][r['code']]
        assert stop == {'n': r['name'], 'y': round(float(r['lat']), 5),
                        'x': round(float(r['lon']), 5), 'g': r['region'],
                        **({'e': True} if r['source'] == 'estimated' else {})}, r['code']
    assert sum(s.get('e', False) for s in bundle['stops'].values()) == 11
    assert {s['g'] for s in bundle['stops'].values()} == {'', 'surabaya', 'bandung',
                                                          'yogyakarta'}


def test_a_trip_s_category_and_operator_are_its_register_row_s(bundle):
    trains = _json(ROOT / 'data' / 'gapeka' / 'trains.json', 'scripts/parse_gapeka.py')
    row_of = {no: t for t in trains['trains'] for no in t['runs']}
    operator = {'PT. KAI': 'KAI', 'PT. KCI': 'KCI'}
    for t in bundle['trips']:
        assert (t['c'], t['o']) == (row_of[t['n']]['category'],
                                    operator[row_of[t['n']]['operator']]), t['n']
    assert {t['o'] for t in bundle['trips']} == {'KAI', 'KCI'}


def test_a_trip_s_route_and_headsign_are_the_feed_s(bundle):
    feed = {r['trip_id']: r for r in _rows(ROOT / 'gtfs' / 'trips.txt',
                                           'scripts/build_gtfs.py')}
    assert set(feed) == {t['n'] for t in bundle['trips']}
    for t in bundle['trips']:
        assert (t['r'], t['h']) == (feed[t['n']]['route_id'], feed[t['n']]['trip_headsign'])


def test_a_route_s_name_and_category_are_the_feed_s(bundle):
    feed = {r['route_id']: r for r in _rows(ROOT / 'gtfs' / 'routes.txt',
                                            'scripts/build_gtfs.py')}
    assert set(feed) == set(bundle['routes'])
    for rid, route in bundle['routes'].items():
        assert (route['name'], route['c']) == (feed[rid]['route_long_name'],
                                               feed[rid]['route_desc']), rid
    names = [r['name'] for r in bundle['routes'].values()]
    assert len(names) == len(set(names))       # Ambarawa and Banyubiru told apart


def test_the_regions_are_regions_json_s_published_ones(bundle):
    regions = _json(ROOT / 'data' / 'regions.json', 'its own commit; it is hand-written')
    assert bundle['regions'] == [
        {'id': r['id'], 'name': r['name'], 'subtitle': r['subtitle'], 'bbox': r['bbox']}
        for r in regions if r['id'] != 'java']


def test_the_bundle_gzips_under_the_target(bundle_bytes):
    assert len(gzip.compress(bundle_bytes)) < TARGET_GZ


def test_the_committed_bundle_is_what_the_committed_inputs_build(bundle_bytes):
    for path, rebuild in [(ROOT / 'data' / 'gapeka' / 'trains.json', 'scripts/parse_gapeka.py'),
                          (ROOT / 'data' / 'stations.csv', 'scripts/build_stations.py'),
                          (ROOT / 'data' / 'gapeka' / 'run_segments.json',
                           'scripts/build_shapes.py'),
                          (ROOT / 'gtfs' / 'segments.txt', 'scripts/build_shapes.py')]:
        if not path.exists():
            committed(path, rebuild)
    assert encode(build_bundle(*load_inputs())[0]) == bundle_bytes
