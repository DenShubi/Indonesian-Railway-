"""The segment library: one routed polyline per consecutive printed station pair.

The rule tests run on tiny hand-made graphs, so each shows one rule. The last
tests hold the committed outputs, gtfs/segments.txt and run_segments.json, to
the timetables they were built from.
"""
import collections
import csv
import json
import math
import pathlib

import networkx as nx
import pytest

from conftest import committed
from scripts.build_shapes import (build_graph, build_segments, hav, length_m, rdp,
                                  rdp_tolerance, route_between, route_segment_reporting,
                                  run_segments, segment_key, table_kms, sharp_turns,
                                  joint_turn, REVERSALS, SHORT, SNAP, SNAP_M)

ROOT = pathlib.Path(__file__).resolve().parents[1]


def line_graph(points):
    """A graph of one track through `points`, weighted as build_graph weighs."""
    g = nx.Graph()
    for a, b in zip(points, points[1:]):
        g.add_edge(a, b, weight=hav(a, b))
    return g


def write_ways(tmp_path, ways):
    """A rail.geojson of LineStrings, each given as [(lon, lat), ...]."""
    path = tmp_path / 'rail.geojson'
    path.write_text(json.dumps({'features': [
        {'geometry': {'type': 'LineString', 'coordinates': w}} for w in ways]}))
    return path


def test_a_long_straight_inside_a_way_is_track_not_a_break(tmp_path):
    # Cikampek-Cirebon maps the straight between Cipunegara and Pegadenbaru as
    # one 2,263 m edge on each track. Splitting it cut the line, and with the
    # network still joined the long way round, nothing bridged it back.
    line = [(107.80, -6.45), (107.8326, -6.45), (107.84, -6.45)]
    corners = [(107.80, -6.45), (107.80, -6.60), (107.84, -6.60), (107.84, -6.45)]
    loop = [(lo0 + (lo1 - lo0) * i / 30, la0 + (la1 - la0) * i / 30)
            for (lo0, la0), (lo1, la1) in zip(corners, corners[1:]) for i in range(30)]
    loop.append(corners[-1])
    g, _, _ = build_graph(write_ways(tmp_path, [line, loop]), 'test')
    path = route_between(g, (-6.45, 107.80), (-6.45, 107.84))
    assert sum(hav(a, b) for a, b in zip(path, path[1:])) < 4500


def test_a_jump_no_track_makes_still_splits_its_way(tmp_path):
    # A way whose next node is 11 km off is broken, not a straight.
    way = [(110.0, -7.0), (110.001, -7.0), (110.1, -7.0), (110.101, -7.0)]
    g, _, _ = build_graph(write_ways(tmp_path, [way]), 'test')
    assert not g.has_edge((-7.0, 110.001), (-7.0, 110.1))


def test_a_segment_is_stored_once_however_many_runs_use_it():
    lib = build_segments([['A', 'B', 'C'], ['A', 'B', 'D']])
    assert sorted(lib) == ['A>B', 'B>C', 'B>D']


def test_the_reverse_direction_is_its_own_segment():
    assert segment_key('A', 'B') != segment_key('B', 'A')


def test_a_run_that_calls_twice_at_a_station_reuses_its_segments():
    keys = run_segments(['SB', 'WO', 'SGU', 'WO', 'SB'])
    assert keys == ['SB>WO', 'WO>SGU', 'SGU>WO', 'WO>SB']


def test_rdp_tolerance_grows_with_length():
    assert rdp_tolerance(10) == 8.0 and rdp_tolerance(400) == 60.0
    assert rdp_tolerance(20) == 8.0 and rdp_tolerance(300) == 60.0
    assert 8.0 < rdp_tolerance(100) < rdp_tolerance(200) < 60.0


# Within a few metres of a straight line, so 60 m would drop every inner point.
LAT0 = math.radians(-7.0)
PTS = [(-7.0, 110.0 + i * 0.01) for i in range(8)]
PTS = [(la + (0.00002 if i % 2 else 0.0), lo) for i, (la, lo) in enumerate(PTS)]


def test_station_nodes_survive_simplification():
    assert PTS[3] not in rdp(PTS, 60.0, LAT0, pinned=set())
    assert PTS[3] in rdp(PTS, 60.0, LAT0, pinned={PTS[3]})


G_DISCONNECTED = line_graph([(0.0, 0.0), (0.0, 0.01)])
G_DISCONNECTED.add_edge((0.5, 0.5), (0.5, 0.51), weight=hav((0.5, 0.5), (0.5, 0.51)))
WHERE = {'A': (0.0, 0.0), 'B': (0.0, 0.01), 'Z': (0.5, 0.51)}


def test_an_unroutable_pair_is_reported_not_silently_straightened(capsys):
    line, why = route_segment_reporting(G_DISCONNECTED, WHERE, 'A', 'Z')
    out = capsys.readouterr().out
    assert 'A>Z' in out and '79.42 km gap' in out
    assert line == [(0.0, 0.0), (0.5, 0.51)] and 'no track' in why


def test_a_routable_pair_comes_back_with_no_complaint(capsys):
    assert route_segment_reporting(G_DISCONNECTED, WHERE, 'A', 'B') == (
        [(0.0, 0.0), (0.0, 0.01)], None)
    assert capsys.readouterr().out == ''


def ring(n=200, r=0.5):
    """A circle of track round (0, 0), whose two nearest nodes are joined only the long way."""
    pts = [(r * math.sin(2 * math.pi * i / n), r * math.cos(2 * math.pi * i / n))
           for i in range(n)]
    return line_graph(pts), {'A': pts[0], 'Z': pts[-1]}


def test_a_detour_round_the_network_fails_the_guard_against_the_tables(capsys):
    # Cipunegara - Pegadenbaru: 7.29 km in the tables, 653 km by OSM's track.
    g, where = ring()
    _, why = route_segment_reporting(g, where, 'A', 'Z', kms=[1.6])
    assert 'A>Z' in capsys.readouterr().out and '1.600' in why


def test_a_detour_fails_the_guard_against_the_straight_line_where_no_table_speaks(capsys):
    g, where = ring()
    _, why = route_segment_reporting(g, where, 'A', 'Z')
    assert 'A>Z' in capsys.readouterr().out and 'straight line' in why


def test_a_route_a_little_over_the_tables_is_kept():
    # Surabaya Kota - Sidotopo routes 2.590 km against 2.046.
    g = line_graph([(0.0, 0.0), (0.0, 0.0233)])
    route, why = route_segment_reporting(g, {'A': (0.0, 0.0), 'B': (0.0, 0.0233)},
                                         'A', 'B', kms=[2.046])
    assert why is None and len(route) == 2


def test_every_km_the_tables_print_for_a_pair_is_kept_both_ways():
    corridors = [{'stations': [['ATA', 0.0], ['BBG', 6.856]]},
                 {'stations': [['TGG', 0.0], ['ATA', 1.0], ['BBG', 6.976]]}]
    kms = table_kms(corridors, [['BBG', 'SMT', 3.0]])
    assert kms[('ATA', 'BBG')] == kms[('BBG', 'ATA')] == [5.976, 6.856]
    assert kms[('TGG', 'BBG')] == [6.976] and kms[('SMT', 'BBG')] == [3.0]


def test_a_segment_that_doubles_back_has_a_sharp_turn():
    # Brumbung - Tanggung ran 619 m past the junction and back: 175 degrees.
    out = [(0.0, 0.001 * i) for i in range(10)]
    path = out + out[-2::-1] + [(-0.001 * i, 0.0) for i in range(1, 10)]
    (deg, m), = sharp_turns(path)
    assert deg == pytest.approx(180, abs=1) and m == pytest.approx(9 * 111.2, rel=0.01)


def test_a_kink_with_no_node_shared_is_a_sharp_turn():
    # Solojebres - Solo Balapan kinked 122 degrees at the apex of a wye.
    apex = (0.0, 0.0)
    path = [(-0.001 * i, 0.001 * i) for i in range(5, 0, -1)] + [apex]
    path += [(-0.001 * i, -0.0004 * i) for i in range(1, 6)]
    assert sharp_turns(path) and sharp_turns(path)[0][0] > 100


def test_a_curve_a_train_can_run_is_not_a_turn():
    # A quarter circle of 300 m radius, far tighter than any running line.
    r = 300 / 111195
    path = [(r * math.sin(math.pi / 2 * i / 30), r * math.cos(math.pi / 2 * i / 30))
            for i in range(31)]
    assert sharp_turns(path) == []


def test_a_run_that_turns_round_where_its_segments_meet_is_caught():
    into = [(0.0, 0.001 * i) for i in range(10)]
    assert joint_turn(into, into[::-1]) == pytest.approx(180, abs=1)
    assert joint_turn(into, [into[-1], (0.0, 0.01), (0.0, 0.011)]) == pytest.approx(0, abs=1)


def test_every_snapped_station_is_near_its_osm_point():
    path = ROOT / 'data' / 'stations.csv'
    if not path.exists():
        committed(path, 'scripts/build_stations.py')
    where = {r['code']: (float(r['lat']), float(r['lon']))
             for r in csv.DictReader(open(path, encoding='utf-8'))}
    for code, p in SNAP.items():
        assert 100 < hav(where[code], p) <= SNAP_M, code


def committed_outputs():
    paths = {'timetables': ROOT / 'data' / 'gapeka' / 'timetables.json',
             'run_segments': ROOT / 'data' / 'gapeka' / 'run_segments.json',
             'segments': ROOT / 'gtfs' / 'segments.txt'}
    for name, path in paths.items():
        if not path.exists():
            committed(path, 'scripts/build_shapes.py' if name != 'timetables'
                      else 'scripts/parse_gapeka.py')
    runs = json.loads(paths['timetables'].read_text(encoding='utf-8'))['runs']
    keys = json.loads(paths['run_segments'].read_text(encoding='utf-8'))
    lines = collections.defaultdict(list)
    with open(paths['segments'], encoding='utf-8') as fh:
        for r in csv.DictReader(fh):
            lines[r['segment_id']].append((int(r['pt_sequence']), float(r['pt_lat']),
                                           float(r['pt_lon']), float(r['dist_traveled'])))
    return runs, keys, lines


@pytest.fixture(scope='module')
def outputs():
    return committed_outputs()


def test_every_run_s_keys_give_back_its_printed_stations(outputs):
    runs, keys, _ = outputs
    assert len(keys) == len(runs) == 2089
    for run in runs:
        ks = keys[run['no']]
        codes = [k.split('>')[0] for k in ks] + [ks[-1].split('>')[1]]
        assert codes == [row[0] for row in run['rows']], run['no']


def test_every_key_a_run_uses_is_in_the_library_once(outputs):
    runs, keys, lines = outputs
    used = {k for ks in keys.values() for k in ks}
    assert used == set(lines)
    pairs = {(row[0], nxt[0]) for run in runs for row, nxt in zip(run['rows'], run['rows'][1:])}
    assert len(lines) == len(pairs)


def test_consecutive_segments_of_a_run_meet_exactly(outputs):
    _, keys, lines = outputs
    for no, ks in keys.items():
        for a, b in zip(ks, ks[1:]):
            assert lines[a][-1][1:3] == lines[b][0][1:3], (no, a, b)


def test_a_segment_and_its_reverse_are_one_track(outputs):
    _, _, lines = outputs
    for key, pts in lines.items():
        a, b = key.split('>')
        back = lines.get(f'{b}>{a}')
        if back:
            assert [p[1:3] for p in pts] == [p[1:3] for p in reversed(back)], key


def test_each_segment_counts_its_km_from_its_own_start(outputs):
    _, _, lines = outputs
    for key, pts in lines.items():
        assert [p[0] for p in pts] == list(range(1, len(pts) + 1)), key
        assert pts[0][3] == 0.0 and len(pts) >= 2, key
        km = length_m([p[1:3] for p in pts]) / 1000
        assert pts[-1][3] == pytest.approx(km, abs=0.002), key


def test_the_high_speed_line_is_left_out_of_the_graph(tmp_path):
    # Near Padalarang KAI's track and the Jakarta-Bandung high-speed line pass
    # within STITCH of each other, and Padalarang - Sukatani ran 9.6 km on it.
    path = tmp_path / 'rail.geojson'
    path.write_text(json.dumps({'features': [
        {'properties': {'name': 'Jalur Kereta Api Bogor\u2013Padalarang'},
         'geometry': {'type': 'LineString', 'coordinates': [(107.0, -6.8), (107.01, -6.8)]}},
        {'properties': {'name': 'Jalur Kereta Cepat Jakarta\u2013Bandung'},
         'geometry': {'type': 'LineString', 'coordinates': [(107.01, -6.8001), (107.1, -6.8)]}},
    ]}))
    g, _, _ = build_graph(path, 'test')
    assert set(g.nodes()) == {(-6.8, 107.0), (-6.8, 107.01)}


def test_no_committed_segment_or_joint_turns_round_but_the_named_reversals(outputs):
    runs, keys, lines = outputs
    track = {k: [p[1:3] for p in pts] for k, pts in lines.items()}
    for key, path in track.items():
        assert sharp_turns(path) == [], key
    seen = set()
    for run in runs:
        codes = [row[0] for row in run['rows']]
        for a, s, b in zip(codes, codes[1:], codes[2:]):
            if (a, s, b) in seen:
                continue
            seen.add((a, s, b))
            turned = joint_turn(track[f'{a}>{s}'], track[f'{s}>{b}']) > 100
            assert turned == ((a, s, b) in REVERSALS), (a, s, b)


def test_a_route_far_shorter_than_the_tables_fails_the_guard(capsys):
    # A third Sidotopo - Benteng would fail rather than print.
    g = line_graph([(0.0, 0.0), (0.0, 0.0213)])            # 2.37 km
    where = {'A': (0.0, 0.0), 'B': (0.0, 0.0213)}
    route, why = route_segment_reporting(g, where, 'A', 'B', kms=[5.74])
    assert 'A>B' in capsys.readouterr().out and 'only 2.368 km' in why
    assert len(route) == 2                                  # kept, not straightened


def test_the_two_known_short_segments_are_allowed_both_ways():
    g = line_graph([(0.0, 0.0), (0.0, 0.0213)])
    where = {'SDT': (0.0, 0.0), 'SBE': (0.0, 0.0213)}
    for a, b in [('SDT', 'SBE'), ('SBE', 'SDT')]:
        assert route_segment_reporting(g, where, a, b, kms=[5.74])[1] is None
    assert set(SHORT) == {frozenset(('SDT', 'SBE')), frozenset(('GM', 'KRL'))}
