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
from scripts.build_shapes import (MAXJUMP, build_graph, build_segments, check_keys, hav,
                                  far_points, row_calls,
                                  excluded_ways,
                                  key_stations, length_m, point_coords, rdp, route_library,
                                  rdp_tolerance, route_between, route_segment_reporting,
                                  routing_point, run_ends, run_segments, segment_key,
                                  station, table_kms, sharp_turns, joint_turn, Point,
                                  reversal_kept, SHORT_GUARD, SHORT_GUARD_KM,
                                  SHORT_PIN_KM,
                                  POINTS, REVERSALS, SHORT, SNAP_M)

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


def test_a_turn_a_little_past_where_two_segments_meet_is_the_joint_s():
    # The run turns round 22 m into its next segment, not on the station node:
    # the joint is judged over TURN_SPAN either side, not at the node alone.
    into = [(0.0, 0.0001 * i) for i in range(10)]
    out = [into[-1], (0.0, 0.001), (0.0, 0.0011)] + [(0.0, 0.0011 - 0.0001 * i)
                                                     for i in range(1, 12)]
    assert joint_turn(into, out) == pytest.approx(180, abs=1)


def test_a_run_that_turns_round_where_its_segments_meet_is_caught():
    into = [(0.0, 0.001 * i) for i in range(10)]
    assert joint_turn(into, into[::-1]) == pytest.approx(180, abs=1)
    assert joint_turn(into, [into[-1], (0.0, 0.01), (0.0, 0.011)]) == pytest.approx(0, abs=1)


def committed_where():
    path = ROOT / 'data' / 'stations.csv'
    if not path.exists():
        committed(path, 'scripts/build_stations.py')
    return {r['code']: (float(r['lat']), float(r['lon']))
            for r in csv.DictReader(open(path, encoding='utf-8'))}


def test_every_routing_point_is_a_node_of_track_near_its_marker():
    # The graph's ways: the rail cache and the sidings (build_shapes.island_ways).
    paths = [ROOT / 'data' / 'osm' / 'java' / name for name in ('rail.geojson', 'sidings.geojson')]
    for path in paths:
        if not path.exists():
            committed(path, 'scripts/fetch_osm.py java')
    nodes = {(round(la, 6), round(lo, 6))
             for path in paths
             for f in json.loads(path.read_text(encoding='utf-8'))['features']
             for lo, la in f['geometry']['coordinates']}
    where = committed_where()
    for code, named in POINTS.items():
        for name, p in named.items():
            if p.at is not None:
                assert p.at in nodes and hav(where[code], p.at) <= SNAP_M, (code, name)


# Routing points: which point a call routes to.
TOY = {'S': {'west': Point((0.0, 0.0), (('A', '*', '*'), ('*', '*', 'A')), ''),
             'east': Point(None, (('B', 'pass', 'C'),), '')}}


def test_a_call_routes_to_the_one_point_its_rule_names():
    assert routing_point('S', ('A', 'stop', 'C'), TOY) == 'west'
    assert routing_point('S', (None, 'start', 'A'), TOY) == 'west'
    assert routing_point('S', ('B', 'pass', 'C'), TOY) == 'east'
    assert routing_point('X', ('A', 'stop', 'C'), TOY) is None     # a station with none


def test_a_call_no_point_takes_fails_rather_than_fall_back_to_the_marker():
    with pytest.raises(ValueError, match='matches no routing point'):
        routing_point('S', ('B', 'stop', 'C'), TOY)


def test_a_call_two_points_take_fails():
    with pytest.raises(ValueError, match='west and east'):
        routing_point('S', ('A', 'pass', 'C'), {'S': {**TOY['S'], 'east': Point(
            None, (('*', 'pass', '*'),), '')}})


def test_a_call_is_read_as_a_stop_or_a_pass_by_its_row_s_kind():
    # An untimed stop ("Berh Sb") is a stop, so it routes as one: read as a
    # pass, it would send a stopping train to Surabaya Kota's throat.
    rows = [['A', 'A', 100, None, 100, 'origin', ''],
            ['B', 'B', 100, None, None, 'untimed_stop', ''],
            ['C', 'C', 100, None, None, 'untimed_pass', ''],
            ['D', 'D', 100, 300, 360, 'stop', ''],
            ['E', 'E', 100, 400, 400, 'pass', ''],
            ['F', 'F', 100, 500, None, 'destination', '']]
    assert row_calls(rows) == [(None, 'start', 'B'), ('A', 'stop', 'C'), ('B', 'pass', 'D'),
                               ('C', 'stop', 'E'), ('D', 'pass', 'F'), ('E', 'end', None)]


def test_a_routing_point_too_far_from_its_marker_fails():
    # 0.0063 degrees of latitude is 700.5 m, 0.0062 is 689.4 m.
    where = {'S': (0.0, 0.0)}
    assert far_points(where, {'S': (0.0, 0.0), 'S@near': (0.0062, 0.0)}) == []
    far = far_points(where, {'S': (0.0, 0.0), 'S@far': (0.0063, 0.0)})
    assert len(far) == 1 and 'S@far is 701 m' in far[0] and 'over 700' in far[0]


def test_a_run_s_ends_name_the_point_at_each_station_that_has_them():
    rows = [['A', 'A', 100, None, 100, 'origin', ''],
            ['S', 'S', 100, 200, 260, 'stop', ''],
            ['C', 'C', 100, 400, None, 'destination', '']]
    assert run_ends(rows, TOY) == ['A', 'S@west', 'C']
    assert run_segments(run_ends(rows, TOY)) == ['A>S@west', 'S@west>C']
    assert key_stations(['A>S@west', 'S@west>C']) == ['A', 'S', 'C']
    assert station('S@west') == 'S' and station('A') == 'A'


def test_a_named_point_routes_from_its_own_node_and_the_marker_from_the_station():
    ends = point_coords({'S': (1.0, 1.0)}, TOY)
    assert ends == {'S': (1.0, 1.0), 'S@west': (0.0, 0.0), 'S@east': (1.0, 1.0)}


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
        assert key_stations(keys[run['no']]) == [row[0] for row in run['rows']], run['no']
    check_keys({r['no']: [row[0] for row in r['rows']] for r in runs}, keys)


def test_every_run_routes_each_call_to_the_point_its_rule_gives(outputs):
    # Deleting a station from POINTS, or changing a rule, fails here before
    # any build: the committed keys name the points the rules give.
    runs, keys, _ = outputs
    for run in runs:
        assert keys[run['no']] == run_segments(run_ends(run['rows'])), run['no']


def test_every_key_a_run_uses_is_in_the_library_once(outputs):
    runs, keys, lines = outputs
    used = {k for ks in keys.values() for k in ks}
    assert used == set(lines)
    pairs = {(a, b) for run in runs for a, b in zip(run_ends(run['rows']),
                                                     run_ends(run['rows'])[1:])}
    assert len(lines) == len(pairs)


def calls_at(runs, keys, code):
    """(run, before, kind, after, routing end) for every row of `code`, from the committed keys."""
    out = []
    for run in runs:
        rows, ks = run['rows'], keys[run['no']]
        ends = [k.split('>')[0] for k in ks] + [ks[-1].split('>')[1]]
        for i, row in enumerate(rows):
            if row[0] == code:
                out.append((run['no'], rows[i - 1][0] if i else None, row[5],
                            rows[i + 1][0] if i + 1 < len(rows) else None, ends[i]))
    return out


# What each routing station's runs should use, said again in the words of the
# review that asked for it, so a rule in POINTS that drifts from it fails.
def expected_point(code, before, kind, after):
    stops = kind in ('stop', 'untimed_stop')
    passes = kind in ('pass', 'untimed_pass')
    side = {before, after}
    if code == 'SLO':
        if side == {'KDO', 'SK'} and passes:
            return 'junction'           # the 10 that pass, over the triangle's chord
        if side == {'KDO', 'SK'} and stops:
            return 'platforms'          # the 10 Bandara stoppers, which change ends
        if None in side:
            return 'platforms'          # every start and end, from either side
        if side == {'PWS', 'SK'}:
            return 'main'               # Purwosari - Solojebres
    if code == 'BBG':
        return 'gundih' if 'TGG' in side else 'gambringan'
    if code == 'KH':
        return 'cilacap' if 'KKD' in side else 'main'
    if code == 'SB':
        return 'throat' if passes else 'terminus'
    if code == 'CNP':
        return 'semarang' if 'WDW' in side else 'kroya'
    if code in ('GD', 'RJW'):
        return 'main'
    raise AssertionError(f'no expectation for {code} {before}-{kind}-{after}')


def test_each_routing_station_s_runs_use_the_point_their_line_and_call_give(outputs):
    runs, keys, _ = outputs
    tally = collections.Counter()
    for code in POINTS:
        for no, before, kind, after, end in calls_at(runs, keys, code):
            assert end == f'{code}@{expected_point(code, before, kind, after)}', (no, end)
            tally[end] += 1
    assert tally == {
        'SLO@main': 96, 'SLO@platforms': 66, 'SLO@junction': 10,
        'BBG@gambringan': 66, 'BBG@gundih': 28, 'KH@cilacap': 26, 'KH@main': 28,
        'SB@terminus': 36, 'SB@throat': 29, 'CNP@kroya': 78, 'CNP@semarang': 100,
        'GD@main': 30, 'RJW@main': 131}


def test_a_set_going_on_through_solo_balapan_ends_and_starts_at_one_point(outputs):
    # Pandawa 280 arrives from Kadipiro at 07:37 and leaves for Purwosari as 279
    # at 07:45. Drawn at the junction both, it seemed to turn round there.
    _, keys, _ = outputs
    assert keys['280'][-1] == 'KDO>SLO@platforms' and keys['279'][0] == 'SLO@platforms>PWS'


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
         'geometry': {'type': 'LineString',
                      'coordinates': [(107.01, -6.8001), (107.02, -6.8), (107.03, -6.8)]}},
    ]}))
    g, _, _ = build_graph(path, 'test')
    assert set(g.nodes()) == {(-6.8, 107.0), (-6.8, 107.01)}


def way(coords, **tags):
    return {'properties': tags, 'geometry': {'type': 'LineString', 'coordinates': coords}}


def test_light_rail_narrow_gauge_and_their_names_are_left_out():
    left = excluded_ways([
        way([(106.0, -6.0), (106.01, -6.0)], id=1, railway='light_rail', name='LRT Jakarta'),
        way([(113.0, -8.0), (113.01, -8.0)], id=2, railway='narrow_gauge', name='Lori'),
        way([(106.6, -6.1), (106.61, -6.1)], id=3, railway='rail', name='LRT Jabodebek'),
        way([(106.6, -6.2), (106.61, -6.2)], id=4, railway='rail', name='Kalayang Bandar Udara'),
        way([(107.0, -6.8), (107.01, -6.8)], id=5, railway='rail',
            name='Jalur Kereta Cepat Jakarta–Bandung'),
        way([(110.0, -7.0), (110.01, -7.0)], id=6, railway='rail', name='Jalur Kereta Api X'),
    ])
    assert sorted(left) == [1, 2, 3, 4, 5]


def test_a_way_along_track_left_out_is_left_out_but_one_crossing_it_is_not():
    # Near Karawang an unnamed two-node way lay on the high-speed line, the
    # graph's 28th component; a level crossing shares one node and is kept.
    hsr = way([(107.0, -6.4), (107.01, -6.4), (107.02, -6.4)], id=1, railway='rail',
              name='Jalur Kereta Cepat Jakarta–Bandung')
    piece = way([(107.0, -6.4), (107.01, -6.4)], id=2, railway='rail')
    crossing = way([(107.01, -6.39), (107.01, -6.4), (107.01, -6.41)], id=3, railway='rail')
    assert excluded_ways([hsr, piece, crossing]) == {
        1: 'named Jalur Kereta Cepat Jakarta–Bandung', 2: 'on track left out'}


def test_a_light_rail_way_is_not_in_the_graph(tmp_path):
    path = tmp_path / 'rail.geojson'
    path.write_text(json.dumps({'features': [
        way([(106.65, -6.13), (106.66, -6.13)], railway='rail', name='Jalur KA Bandara'),
        way([(106.66, -6.1301), (106.67, -6.13)], railway='light_rail',
            name='Kalayang Bandar Udara')]}))
    g, _, _ = build_graph(path, 'test')
    assert set(g.nodes()) == {(-6.13, 106.65), (-6.13, 106.66)}


@pytest.fixture(scope='module')
def rail_features():
    path = ROOT / 'data' / 'osm' / 'java' / 'rail.geojson'
    if not path.exists():
        committed(path, 'scripts/fetch_osm.py java')
    return json.loads(path.read_text(encoding='utf-8'))['features']


def test_what_the_cache_leaves_out_of_the_graph(rail_features):
    left = excluded_ways(rail_features)
    why = collections.Counter(w if not w.startswith('named') else 'named' for w in left.values())
    assert why == {'railway=light_rail': 260, 'railway=narrow_gauge': 158, 'named': 314,
                   'on track left out': 3}
    assert {i for i, w in left.items() if w == 'on track left out'} == {
        1210774938, 1238927568, 1238927569}
    assert {w for w in left.values() if w.startswith('named')} == {
        'named Jalur Kereta Cepat Jakarta–Bandung'}


def test_no_committed_segment_touches_a_railway_left_out(outputs, rail_features):
    # The Soekarno-Hatta airport segment once ended on a Kalayang node, 125 m
    # past the KAI line's end over a bridged hole.
    _, _, lines = outputs
    left = excluded_ways(rail_features)
    kept = {(round(la, 6), round(lo, 6)) for f in rail_features
            if f['properties']['id'] not in left for lo, la in f['geometry']['coordinates']}
    out = {(round(la, 6), round(lo, 6)) for f in rail_features
           if f['properties']['id'] in left for lo, la in f['geometry']['coordinates']} - kept
    for key, pts in lines.items():
        assert not {(p[1], p[2]) for p in pts} & out, key


def test_no_committed_segment_or_joint_turns_round_but_the_named_reversals(outputs):
    runs, keys, lines = outputs
    track = {k: [p[1:3] for p in pts] for k, pts in lines.items()}
    for key, path in track.items():
        assert sharp_turns(path) == [], key
    turns = {}
    kept = 0
    for run in runs:
        ks = keys[run['no']]
        for row, into, out in zip(run['rows'][1:], ks, ks[1:]):
            if (into, out) not in turns:
                turns[(into, out)] = joint_turn(track[into], track[out]) > 100
            codes = tuple(key_stations([into, out]))
            assert turns[(into, out)] == bool(reversal_kept(codes, row)), (run['no'], into, out)
            kept += turns[(into, out)]
    assert kept == 12               # the Ketandan freight once each way, and the 10 Bandara SMO runs


KETANDAN = ('SGU', 'SDT', 'SB')


def test_a_named_reversal_is_kept_only_at_a_stop_long_enough_to_turn_round():
    minutes = REVERSALS[KETANDAN][0]
    stop = ['SDT', 'Sidotopo', 30, 36000, 36000 + 37 * 60, 'stop', '']
    assert reversal_kept(KETANDAN, stop) == REVERSALS[KETANDAN][1]
    assert reversal_kept(KETANDAN, stop[:4] + [36000 + minutes * 60] + stop[5:])
    assert reversal_kept(KETANDAN, stop[:4] + [36000 + minutes * 60 - 60] + stop[5:]) is None
    assert reversal_kept(('SB', 'SDT', 'STM'), stop) is None       # not named


def test_a_run_passing_a_named_reversal_s_station_is_refused():
    # A future passing run printing SGU-SDT-SB would otherwise be exempt.
    assert reversal_kept(KETANDAN, ['SDT', 'Sidotopo', 30, 36000, 36000, 'pass', '']) is None
    # Kind decides, not times: a pass is refused even printed with two.
    assert reversal_kept(KETANDAN, ['SDT', 'Sidotopo', 30, 36000, 38220, 'pass', '']) is None
    assert reversal_kept(KETANDAN, ['SDT', 'Sidotopo', 30, None, None, 'untimed_pass', '']) is None
    assert reversal_kept(KETANDAN, ['SDT', 'Sidotopo', 30, None, None, 'untimed_stop', '']) is None


def test_every_named_reversal_states_a_dwell_and_why():
    for codes, (minutes, why) in REVERSALS.items():
        assert minutes >= 5 and why, codes


def test_a_route_far_shorter_than_the_tables_fails_the_guard(capsys):
    # A third Sidotopo - Benteng would fail rather than print.
    g = line_graph([(0.0, 0.0), (0.0, 0.0213)])            # 2.37 km
    where = {'A': (0.0, 0.0), 'B': (0.0, 0.0213)}
    route, why = route_segment_reporting(g, where, 'A', 'B', kms=[5.74])
    assert 'A>B' in capsys.readouterr().out and 'only 2.368 km' in why
    assert len(route) == 2                                  # kept, not straightened


def test_the_known_short_segment_is_allowed_both_ways():
    g = line_graph([(0.0, 0.0), (0.0, 0.0213)])
    where = {'SDT': (0.0, 0.0), 'SBE': (0.0, 0.0213)}
    for a, b in [('SDT', 'SBE'), ('SBE', 'SDT')]:
        assert route_segment_reporting(g, where, a, b, kms=[5.74])[1] is None
    # Gumilir - Karangtalun was the second, until sidings.geojson brought the
    # line to Karangtalun into the graph.
    assert {k: v[0] for k, v in SHORT.items()} == {frozenset(('SDT', 'SBE')): 2.366}
    assert SHORT_PIN_KM == 0.2


@pytest.mark.parametrize('pair, km', [(('SDT', 'SBE'), 2.366), (('SBE', 'SDT'), 2.366)])
@pytest.mark.parametrize('off, kept', [(-0.19, True), (0.19, True), (-0.21, False),
                                       (0.21, False)])
def test_an_allowed_short_segment_is_held_to_its_km(pair, km, off, kept):
    # Allowed, but only at the km it routes now: Sidotopo - Benteng fixed to
    # 5.7 km, or grown a kilometre shorter, is for a person to see.
    a, b = pair
    g, where = u_route(0.5, km + off)
    where = {a: where['A'], b: where['B']}
    route, why = route_segment_reporting(g, where, a, b, kms=[5.74 if 'SDT' in pair else 3.407])
    assert (why is None) == kept, why


def u_route(gap_km, length_km):
    """A graph of one track from A to B, `gap_km` apart, that runs `length_km` round."""
    side = (length_km - gap_km) / 2 / 111.195
    gap = gap_km / 111.195
    corners = [(0.0, 0.0), (side, 0.0), (side, gap), (0.0, gap)]
    pts = [(la0 + (la1 - la0) * i / 50, lo0 + (lo1 - lo0) * i / 50)
           for (la0, lo0), (la1, lo1) in zip(corners, corners[1:]) for i in range(50)]
    pts.append(corners[-1])
    return line_graph(pts), {'A': pts[0], 'B': pts[-1]}


@pytest.mark.parametrize('times, kept', [(1.4, True), (1.55, True), (1.65, False)])
def test_the_guard_allows_half_as_much_again_as_the_tables_and_a_kilometre(times, kept):
    # The bound for 10 km in the tables is 10 * 1.5 + 1 = 16 km.
    g, where = u_route(1.0, 10 * times)
    assert (route_segment_reporting(g, where, 'A', 'B', kms=[10.0])[1] is None) == kept


def test_the_guard_judges_by_the_largest_km_the_tables_print():
    g, where = u_route(1.0, 15.5)
    assert route_segment_reporting(g, where, 'A', 'B', kms=[5.0, 10.0])[1] is None


def test_the_short_guard_judges_by_the_smallest_km_the_tables_print():
    # Alastua - Brumbung prints 5.976 and 6.856: a route fitting the smaller is
    # not short. Against 5 km the bound is 4.05; against 10 it would be 8.3.
    g, where = u_route(1.0, 4.5)
    assert route_segment_reporting(g, where, 'A', 'B', kms=[5.0, 10.0])[1] is None


@pytest.mark.parametrize('length, kept', [(11.5, True), (12.5, False)])
def test_with_no_table_the_guard_allows_twice_the_straight_line_and_two_km(length, kept):
    # A 5 km gap: the bound is 5 * 2 + 2 = 12 km.
    g, where = u_route(5.0, length)
    assert (route_segment_reporting(g, where, 'A', 'B')[1] is None) == kept


def test_a_route_well_under_the_tables_but_inside_the_bound_is_kept():
    # The lower bound for 10 km is 10 * 0.85 - 0.2 = 8.3 km.
    for length, kept in [(8.4, True), (8.2, False)]:
        g, where = u_route(1.0, length)
        assert (route_segment_reporting(g, where, 'A', 'B', kms=[10.0])[1] is None) == kept


def test_two_stations_on_one_node_are_not_a_segment(capsys):
    g = line_graph([(0.0, 0.0), (0.0, 0.01)])
    _, why = route_segment_reporting(g, {'A': (0.0, 0.0), 'B': (0.0, 0.0001)}, 'A', 'B')
    assert 'one node' in why and 'A>B' in capsys.readouterr().out


@pytest.mark.parametrize('metres, kept', [(4900, True), (5100, False)])
def test_maxjump_is_five_kilometres(tmp_path, metres, kept):
    # Above the longest real edge, 3,631 m; a way jumping farther is broken.
    way = [(110.0, -7.0), (110.0 + metres / 110370, -7.0)]
    g, _, _ = build_graph(write_ways(tmp_path, [way + [(way[1][0] + 0.001, -7.0)]]), 'test')
    assert g.has_edge((-7.0, 110.0), (-7.0, round(way[1][0], 6))) == kept


def test_maxjump_is_above_every_edge_the_cache_maps():
    path = ROOT / 'data' / 'osm' / 'java' / 'rail.geojson'
    if not path.exists():
        committed(path, 'scripts/fetch_osm.py java')
    longest = max(hav((a[1], a[0]), (b[1], b[0]))
                  for f in json.loads(path.read_text(encoding='utf-8'))['features']
                  for a, b in zip(f['geometry']['coordinates'], f['geometry']['coordinates'][1:]))
    assert 3600 < longest < MAXJUMP <= 5000


def test_a_stitched_edge_weighs_its_length(tmp_path):
    # Two ways whose ends are 20 m apart are joined, and the join is 20 m long.
    a = [(110.0, -7.0), (110.01, -7.0)]
    b = [(110.01 + 20 / 110370, -7.0), (110.02, -7.0)]
    g, _, _ = build_graph(write_ways(tmp_path, [a, b]), 'test')
    u, v = (-7.0, 110.01), (-7.0, round(110.01 + 20 / 110370, 6))
    assert g[u][v]['weight'] == pytest.approx(hav(u, v)) and hav(u, v) > 15


def test_simplification_keeps_both_ends_with_nothing_pinned():
    assert rdp(PTS, 60.0, LAT0, pinned=set()) == [PTS[0], PTS[-1]]


def test_rdp_tolerance_rises_in_a_straight_line_between_20_and_300_km():
    assert rdp_tolerance(160) == pytest.approx(34.0)


def test_a_pair_s_reverse_is_its_track_reversed_and_routed_once():
    track = [(0.0, 0.001 * i) for i in range(20)]
    g = line_graph(track)
    where = {'A': track[0], 'B': track[-1]}
    full, lines, once, failed = route_library(
        g, where, build_segments([['A', 'B'], ['B', 'A']]), {})
    assert once == ['A>B'] and failed == []
    assert full['B>A'] == full['A>B'][::-1] and lines['B>A'] == lines['A>B'][::-1]
    assert full['A>B'][0] == track[0]


def pinned(km):
    """Station A with one routing point, west, pinning its segment to B at `km`."""
    return {'A': {'west': Point(None, (('*', '*', '*'),), '', km)}}


def test_the_library_holds_each_segment_to_the_km_its_stations_print():
    # A 10 km route across a 5 km gap is inside the straight-line guard's 12 km
    # but not the tables' 5 km times 1.5 plus 1: only the table km catches it,
    # looked up by station, whatever routing point each end names - a pin
    # does not excuse a detour.
    g, where = u_route(5.0, 10.0)
    where = {'A@west': where['A'], 'B': where['B']}
    lib = build_segments([['A@west', 'B']])
    assert route_library(g, where, lib, {}, pinned({'B': 10.0}))[3] == []
    (keys, why), = route_library(g, where, lib, {('A', 'B'): [5.0]}, pinned({'B': 10.0}))[3]
    assert keys == 'A@west>B' and "tables' 5.000" in why
    # From below too: 8.2 km is short against 10, and only the tables say so.
    g, where = u_route(3.5, 8.2)                            # 9 km straight-line bound
    where = {'A': where['A'], 'B': where['B']}
    bare = build_segments([['A', 'B']])
    assert route_library(g, where, bare, {})[3] == []
    assert 'only 8.2' in route_library(g, where, bare, {('A', 'B'): [10.0]})[3][0][1]


def test_a_routing_point_s_segment_is_held_to_its_pin_not_the_short_guard():
    # Solo Balapan's junction sits 605 m towards Solojebres, and its segment
    # routes 1.674 km against the tables' 2.141, 54 m above the short guard:
    # the pin holds it, both ways, and the guard does not.
    g, where = u_route(3.5, 8.2)
    where = {'A@west': where['A'], 'B': where['B']}
    lib = build_segments([['A@west', 'B'], ['B', 'A@west']])
    tables = {('A', 'B'): [10.0], ('B', 'A'): [10.0]}
    assert route_library(g, where, lib, tables, pinned({'B': 8.2}))[3] == []


@pytest.mark.parametrize('off, kept', [(-0.19, True), (0.19, True), (-0.21, False),
                                       (0.21, False)])
def test_a_routing_point_s_segment_fails_beyond_its_pin(off, kept, capsys):
    g, where = u_route(3.5, 8.2)
    where = {'A@west': where['A'], 'B': where['B']}
    km = length_m(route_between(g, where['A@west'], where['B'])) / 1000
    for a, b in [('A@west', 'B'), ('B', 'A@west')]:
        _, why = route_segment_reporting(g, where, a, b, points=pinned({'B': km + off}))
        assert (why is None) == kept, (a, b)
        if not kept:
            assert 'pinned at' in why and 'A@west' in why


def test_a_routing_point_with_no_pin_for_its_neighbour_fails(capsys):
    g, where = u_route(3.5, 8.2)
    where = {'A@west': where['A'], 'B': where['B']}
    for points in (pinned({'C': 8.2}), pinned(None)):
        _, why = route_segment_reporting(g, where, 'A@west', 'B', points=points)
        assert 'no km pinned for B' in why
    assert 'A@west>B' in capsys.readouterr().out


def test_every_routing_point_segment_routes_to_its_pin_and_every_pin_is_used(outputs):
    _, _, lines = outputs
    used = set()
    for key, pts in lines.items():
        a, b = key.split('>')
        for end, other in ((a, b), (b, a)):
            if '@' not in end:
                continue
            code, name = end.split('@')
            pin = POINTS[code][name].km[station(other)]
            assert abs(pts[-1][3] - pin) <= SHORT_PIN_KM, (key, pts[-1][3], pin)
            used.add((code, name, station(other)))
    assert used == {(code, name, n) for code, named in POINTS.items()
                    for name, p in named.items() for n in p.km}


def test_keys_that_do_not_give_back_a_run_s_stations_fail():
    check_keys({'1': ['A', 'B', 'C']}, {'1': ['A>B', 'B>C']})
    with pytest.raises(SystemExit, match='run 1'):
        check_keys({'1': ['A', 'B', 'C']}, {'1': ['A>B', 'C>B']})
    with pytest.raises(SystemExit, match='run 1'):
        check_keys({'1': ['A', 'B', 'C']}, {'1': ['A>B']})
    check_keys({'1': ['A', 'B', 'C']}, {'1': ['A>B@x', 'B@x>C']})
    with pytest.raises(SystemExit, match='do not meet'):
        check_keys({'1': ['A', 'B', 'C']}, {'1': ['A>B@x', 'B@y>C']})


def table_km_of(runs_path=ROOT / 'data' / 'gapeka' / 'network.json'):
    if not runs_path.exists():
        committed(runs_path, 'scripts/parse_gapeka.py')
    network = json.loads(runs_path.read_text(encoding='utf-8'))
    return table_kms(network['corridors'], network['pairs'])


def test_the_short_guard_bounds_even_the_shortest_tabled_pair():
    # Jakarta Gudang - Kampungbandan prints 0.644 km; 0.75 and 0.5 km left it
    # no lower bound at all.
    assert (SHORT_GUARD, SHORT_GUARD_KM) == (0.85, 0.2)
    assert 0.644 * SHORT_GUARD - SHORT_GUARD_KM > 0.3


def test_every_committed_segment_is_close_to_its_table_km(outputs):
    # Above, tighter than the detour guard: the worst trusted segment is 1.24
    # times its table km and 0.63 km over it. Below, the short guard itself.
    # The pairs SHORT allows, and every segment with a routing point at an end,
    # are held to their own km instead (see the pin tests).
    _, _, lines = outputs
    tables = table_km_of()
    for key, pts in lines.items():
        a, b = key_stations([key])
        kms = tables.get((a, b))
        if not kms or frozenset((a, b)) in SHORT or '@' in key:
            continue
        km = pts[-1][3]
        assert min(kms) * SHORT_GUARD - SHORT_GUARD_KM <= km <= max(kms) * 1.3 + 0.6, \
            (key, km, kms)
