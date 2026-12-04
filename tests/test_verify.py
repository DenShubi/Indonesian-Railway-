"""The national distance check: register rows, printed times and segments.

The rule tests build their graphs from synthetic corridors, each showing one
way the tables can mislead a plain route through every via. The rest hold the
committed GAPEKA 2026 files to the check, as `npm run verify:gapeka` does.
"""
import json
import pathlib

import pytest

from conftest import committed
from scripts import verify_distances
from scripts.build_gtfs import run_from_record
from scripts.gapeka.tables import Corridor
from scripts.gapeka.timetables import Row, Run
from scripts.gapeka.topology import build_topology
from scripts.verify_distances import (GATE, REPORT, Stretch, band, check_row, gate,
                                      graph_from, measure_run, printed_time_problems,
                                      run_distance, segment_problems)

ROOT = pathlib.Path(__file__).resolve().parents[1]


def corridor(name: str, *stations: tuple[str, float]) -> Corridor:
    return Corridor(name, tuple(stations))


# --- how a run is measured ----------------------------------------------------

LINE = build_topology([corridor('L', ('A', 0.0), ('B', 10.0), ('C', 20.0), ('D', 30.0))], [])


def test_a_run_is_measured_through_every_station_the_tables_know():
    m = measure_run(LINE, ['A', 'B', 'C', 'D'])
    assert (m.km, m.pieces, m.unmeasured, m.passed_over) == (
        30.0, (('A', 'B', 'C', 'D'),), (), ())


def test_a_station_the_tables_do_not_print_is_passed_over_not_failed_on():
    m = measure_run(LINE, ['A', 'X', 'B', 'Y', 'D'])
    assert (m.km, m.unmeasured) == (30.0, ())


def test_a_station_the_tables_print_but_the_run_does_not_is_still_measured():
    # Some runs leave Cakung out of the timetable; the track through it counts.
    assert measure_run(LINE, ['A', 'D']).km == 30.0


def test_a_run_s_end_the_tables_do_not_know_is_measured_from_the_nearest_known():
    # Pangrango ends at Bogor Paledang, BOP, which no table prints.
    m = measure_run(LINE, ['A', 'B', 'C', 'P', 'Q'])
    assert m.km == 20.0
    assert m.unmeasured == (Stretch('C', 'Q', ('P',)),)
    assert m.unmeasured[0].name == 'C - P - Q'
    m = measure_run(LINE, ['Q', 'B', 'C'])
    assert (m.km, m.unmeasured) == (10.0, (Stretch('Q', 'B'),))


def test_a_run_with_no_two_stations_in_the_tables_is_kept_whole_as_unmeasured():
    m = measure_run(LINE, ['P', 'A', 'Q'])
    assert (m.km, m.unmeasured) == (0.0, (Stretch('P', 'Q', ('A',)),))


# Page 1877 titles KPB-DU-THB-MRI but its matrix stops at THB: no THB - MRI.
JAKARTA = build_topology([
    corridor('KPB - THB', ('KPB', 0.0), ('AK', 4.102), ('DU', 5.327), ('THB', 8.964)),
    corridor('JAKK - MRI', ('JAKK', 0.0), ('KPB', 1.364), ('GMR', 5.404), ('MRI', 9.754)),
], [('JAKK', 'TPK', 8.115)])


def test_a_link_the_tables_do_not_print_is_unmeasured_not_routed_round():
    # Through every via, AK - MRI would go round by KPB and GMR, back through
    # DU and AK: 24.9 km where the train runs about 11.
    m = measure_run(JAKARTA, ['AK', 'DU', 'THB', 'KAT', 'SUD', 'MRI'])
    assert m.km == pytest.approx(4.862)
    assert m.pieces == (('AK', 'DU', 'THB'),)
    assert m.unmeasured == (Stretch('THB', 'MRI', ('KAT', 'SUD')),)


def test_the_missing_link_is_found_whichever_way_the_run_goes():
    # Out of MRI the detour reaches DU before THB does: the run's later
    # stations count as much as its earlier ones.
    m = measure_run(JAKARTA, ['MRI', 'SUD', 'KAT', 'THB', 'DU'])
    assert m.km == pytest.approx(3.637)
    assert m.unmeasured == (Stretch('MRI', 'THB', ('SUD', 'KAT')),)


def test_a_station_a_chord_measures_across_is_passed_over():
    # JAKK-TPK 8,115 runs through Kampungbandan without naming it.
    for codes in (['JAKK', 'KPB', 'AC', 'TPK'], ['TPK', 'AC', 'KPB', 'JAKK']):
        m = measure_run(JAKARTA, codes)
        assert (m.km, m.unmeasured, m.passed_over) == (8.115, (), ('KPB',))


def test_a_chord_is_not_taken_where_the_run_s_own_stations_measure():
    g = build_topology([corridor('L', ('A', 0.0), ('B', 10.0), ('C', 20.0))],
                       [('A', 'C', 19.0)])
    m = measure_run(g, ['A', 'B', 'C'])
    assert (m.km, m.passed_over) == (20.0, ())


def test_a_run_record_and_a_run_measure_alike():
    rows = [['A', 'Alpha', 90, None, 0, 'origin', ''], ['X', 'X-ray', 90, 60, 60, 'pass', ''],
            ['D', 'Delta', 90, 600, None, 'destination', '']]
    record = {'no': '9', 'service': 'Test', 'origin': 'A', 'destination': 'D', 'rows': rows}
    assert run_distance(LINE, record) == run_distance(LINE, run_from_record(record)) == 30.0


# --- the gate -------------------------------------------------------------------

def test_the_gate_fails_on_any_run_more_than_ten_percent_out():
    assert gate([0.01, 0.02, 0.11]) is False
    assert gate([0.01, -0.11]) is False
    assert gate([0.0, GATE, -GATE]) is True


def test_the_gate_has_no_exceptions_list():
    assert not hasattr(verify_distances, 'EXCEPTIONS')
    assert (GATE, REPORT) == (0.10, 0.03)


def test_a_row_is_banded_by_its_disagreement():
    assert band(0.0, 100.0, 100.0) == 'exact'
    assert band(0.0004 / 100, 100.0004, 100.0) == 'exact'
    assert band(0.005, 100.5, 100.0) == 'under 1%'
    assert band(-0.03, 97.0, 100.0) == '1-3%'
    assert band(0.05, 105.0, 100.0) == '3-10%'
    assert band(-0.2, 80.0, 100.0) == 'over 10%'


def test_a_row_adds_the_track_over_what_the_tables_do_not_measure():
    rows = (Row('A', 'Alpha', 90, None, 0, 'origin', ''),
            Row('C', 'Charlie', 90, 600, 660, 'stop', ''),
            Row('Q', 'Quebec', 90, 900, None, 'destination', ''))
    run = Run('9', 'Test', 'A', 'Q', rows)
    trip = {'n': '9', 'k': [[0, 0, 0.0, 'A', 0], [600, 660, 20.5, 'C', 0],
                            [900, 900, 24.0, 'Q', 0]]}
    train = {'no': '9', 'service': 'Test', 'km': 24.0, 'runs': ['9']}
    c = check_row(LINE, train, {'9': run}, {'9': trip})
    assert (c.tables, c.routed, c.km) == (20.0, 3.5, 23.5)
    assert c.unmeasured == (('9', Stretch('C', 'Q'), 3.5),)
    assert c.off == pytest.approx(-0.5 / 24.0)


def test_a_row_of_several_runs_is_measured_run_after_run():
    leg = (Row('A', 'Alpha', 90, None, 0, 'origin', ''),
           Row('B', 'Bravo', 90, 600, None, 'destination', ''))
    back = (Row('B', 'Bravo', 90, None, 900, 'origin', ''),
            Row('D', 'Delta', 90, 1800, None, 'destination', ''))
    runs = {'1': Run('1', 'T', 'A', 'B', leg), '2': Run('2', 'T', 'B', 'D', back)}
    trips = {'1': {'k': []}, '2': {'k': []}}
    c = check_row(LINE, {'no': '1-2', 'service': 'T', 'km': 30.0, 'runs': ['1', '2']},
                  runs, trips)
    assert (c.km, c.off) == (30.0, 0.0)


# --- printed times and segments -------------------------------------------------

RUN = Run('9', 'Test', 'A', 'C', (
    Row('A', 'Alpha', 90, None, 28800, 'origin', ''),
    Row('B', 'Bravo', 90, None, None, 'untimed_stop', ''),
    Row('C', 'Charlie', 90, 29400, None, 'destination', ''),
))
FRAMES = [[28800, 28800, 0.0, 'A', 0], [29100, 29100, 5.0, 'B', 2],
          [29400, 29400, 10.0, 'C', 0]]


def test_printed_times_that_reach_the_bundle_pass():
    assert printed_time_problems([RUN], {'9': {'k': FRAMES}}) == []


def test_a_printed_time_changed_in_the_bundle_fails():
    frames = [list(k) for k in FRAMES]
    frames[2][0] = frames[2][1] = 29460
    assert 'KA 9 at C' in printed_time_problems([RUN], {'9': {'k': frames}})[0]


def test_a_printed_time_flagged_estimated_fails():
    frames = [list(k) for k in FRAMES]
    frames[0][4] = 2
    assert printed_time_problems([RUN], {'9': {'k': frames}})


def test_a_run_missing_from_the_bundle_or_a_row_from_its_trip_fails():
    assert printed_time_problems([RUN], {}) == ['KA 9: not in the bundle']
    assert 'keyframes' in printed_time_problems([RUN], {'9': {'k': FRAMES[:2]}})[0]
    assert printed_time_problems([], {'9': {'k': FRAMES}}) == [
        'KA 9: in the bundle, not in the timetables']


def _seg(km):
    return {'c': [[0.0, 0.0], [0.0, 0.0]], 'd': [0.0, km]}


TABLES = {('A', 'B'): [10.0], ('B', 'A'): [10.0]}


def test_a_segment_within_its_table_km_passes():
    assert segment_problems({'A>B': _seg(10.4)}, TABLES, {}) == ([], [], 1)


def test_a_segment_with_no_table_km_is_not_judged():
    assert segment_problems({'A>Z': _seg(99.0)}, TABLES, {}) == ([], [], 0)


def test_a_segment_over_the_detour_bound_or_under_the_short_bound_fails():
    # 10 km in the tables: the detour bound is 16 km, the short bound 8.3.
    assert segment_problems({'A>B': _seg(15.9)}, TABLES, {})[0] == []
    assert segment_problems({'A>B': _seg(16.1)}, TABLES, {})[0]
    assert segment_problems({'A>B': _seg(8.4)}, TABLES, {})[0] == []
    assert segment_problems({'A>B': _seg(8.2)}, TABLES, {})[0]


def test_a_segment_far_from_its_table_km_is_reported():
    failures, reports, _ = segment_problems({'A>B': _seg(13.0)}, TABLES, {})
    assert failures == [] and 'A>B' in reports[0]


def test_a_segment_at_a_routing_point_is_held_to_its_pin():
    class Point:
        km = {'A': 8.0}
    points = {'B': {'west': Point()}}
    assert segment_problems({'A>B@west': _seg(8.1)}, TABLES, points)[0] == []
    assert segment_problems({'A>B@west': _seg(10.0)}, TABLES, points)[0]


def test_an_allowed_short_pair_is_held_to_its_own_km():
    tables = {('SDT', 'SBE'): [5.74]}
    assert segment_problems({'SDT>SBE': _seg(2.366)}, tables, {})[0] == []
    assert segment_problems({'SDT>SBE': _seg(3.0)}, tables, {})[0]


# --- the committed data ---------------------------------------------------------

def _read(path: pathlib.Path, rebuild: str):
    if not path.exists():
        committed(path, rebuild)
    return json.loads(path.read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def graph():
    return graph_from(_read(ROOT / 'data' / 'gapeka' / 'network.json',
                            'scripts/parse_gapeka.py'))


@pytest.fixture(scope='module')
def runs() -> dict[str, Run]:
    records = _read(ROOT / 'data' / 'gapeka' / 'timetables.json',
                    'scripts/parse_gapeka.py')['runs']
    return {r['no']: run_from_record(r) for r in records}


@pytest.fixture(scope='module')
def trains() -> dict[str, dict]:
    rows = _read(ROOT / 'data' / 'gapeka' / 'trains.json', 'scripts/parse_gapeka.py')
    return {t['no']: t for t in rows['trains']}


@pytest.fixture(scope='module')
def bundle() -> dict:
    return _read(ROOT / 'data' / 'bundle.json', 'scripts/make_bundle.py')


@pytest.fixture(scope='module')
def trips(bundle) -> dict[str, dict]:
    return {t['n']: t for t in bundle['trips']}


@pytest.fixture(scope='module')
def checks(graph, runs, trains, trips):
    return {no: check_row(graph, t, runs, trips) for no, t in trains.items() if t['runs']}


def test_a_run_s_table_distance_follows_its_printed_stations(graph, runs, trains):
    assert trains['1']['km'] == 720.109
    assert run_distance(graph, runs['1']) == pytest.approx(720.109, abs=0.0005)


def test_a_run_through_gadobangkong_is_measured_past_it(graph, runs, trains):
    # Gadobangkong, GK, is in no table; the Argo Parahyangan pair 97-100 runs
    # through it and comes out at the register's km.
    assert 'GK' in [row.code for row in runs['100'].rows]
    assert run_distance(graph, runs['100']) > 0
    total = sum(run_distance(graph, runs[no]) for no in trains['97-100']['runs'])
    assert total == pytest.approx(trains['97-100']['km'], abs=0.0005)


def test_a_gundih_line_run_takes_the_gundih_line_s_brumbung(graph, runs, trains):
    # Brumbung is 5.976 past Alastua on the Gundih line's table and 6.856 on
    # the carried-forward main line's. Brawijaya, KA 51, runs TGG - BBG - ATA.
    codes = [row.code for row in runs['51'].rows]
    at = codes.index('BBG')
    assert codes[at - 1:at + 2] == ['TGG', 'BBG', 'ATA']
    for way in (['TGG', 'BBG', 'ATA'], ['ATA', 'BBG', 'TGG']):
        assert measure_run(graph, way).km == pytest.approx(174.554 - 156.966)
    assert measure_run(graph, ['ATA', 'BBG', 'TGW']).km == pytest.approx(173.249 - 156.966)
    assert run_distance(graph, runs['51']) == pytest.approx(trains['51']['km'], abs=0.0005)


def test_pangrango_is_measured_to_batutulis_and_bogor_paledang_named(graph, runs, checks):
    m = measure_run(graph, [row.code for row in runs['265'].rows])
    assert m.km == pytest.approx(52.795)
    assert m.unmeasured == (Stretch('BTT', 'BOP'),)
    c = checks['265']
    assert c.routed > 0 and abs(c.off) < 0.01


def test_tanah_abang_manggarai_is_unmeasured_and_kampungbandan_passed_over(graph, runs):
    m = measure_run(graph, [row.code for row in runs['5776'].rows])
    assert m.unmeasured == (Stretch('THB', 'MRI', ('KAT', 'SUDB', 'SUD')),)
    m = measure_run(graph, [row.code for row in runs['2200'].rows])
    assert (m.km, m.passed_over) == (8.115, ('KPB',))


def test_every_register_row_with_a_timetable_is_measured_and_within_the_gate(checks, trains):
    assert len(checks) == 1811
    assert sorted(set(trains) - set(checks)) == ['R951', 'R952', 'R953', 'R954']
    assert gate(c.off for c in checks.values())


def test_the_one_row_over_three_percent_is_the_register_s_own_inconsistency(checks, trains,
                                                                              runs):
    # 5505-5506 prints 88,231 for the CKR - KPB - CKR loop that 5517-5518, on
    # the same track (5505 also prints the Rawabebek halt), prints at 91,328.
    assert sorted(no for no, c in checks.items() if abs(c.off) > REPORT) == ['5505-5506']
    same = [[s for s in (r.code for r in runs[no].rows) if s != 'RWB']
            for no in trains['5505-5506']['runs']]
    assert same == [[r.code for r in runs[no].rows] for no in trains['5517-5518']['runs']]
    assert trains['5517-5518']['km'] - trains['5505-5506']['km'] == pytest.approx(3.097)


def test_every_printed_time_reaches_the_committed_bundle(runs, trips):
    assert printed_time_problems(list(runs.values()), trips) == []


def test_every_committed_segment_agrees_with_its_table_km(bundle):
    network = _read(ROOT / 'data' / 'gapeka' / 'network.json', 'scripts/parse_gapeka.py')
    from scripts.build_shapes import table_kms
    failures, _, tabled = segment_problems(
        bundle['segments'], table_kms(network['corridors'], network['pairs']))
    assert failures == [] and tabled > 700
