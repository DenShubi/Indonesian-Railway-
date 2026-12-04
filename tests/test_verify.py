"""The national distance check: register rows, printed times and segments.

The rule tests build their graphs from synthetic corridors, each showing one
way the tables can mislead a plain route through every via. The rest hold the
committed GAPEKA 2026 files to the check, as `npm run verify:gapeka` does.
"""
import json
import math
import pathlib
import re
import shutil
import subprocess

import pytest

from conftest import committed
from scripts import verify_distances
from scripts.build_gtfs import run_from_record
from scripts.gapeka.tables import Corridor
from scripts.gapeka.timetables import Row, Run
from scripts.gapeka.topology import build_topology
from scripts.verify_distances import (CHORDS, GATE, HOLE_SLACK, HOLES, REPORT, ROUTED_GATE,
                                      UNTIMETABLED, Chord, Hole, Stretch, band, check_row,
                                      coverage_problems, gate, graph_from, hole_problems,
                                      measure_run, printed_time_problems,
                                      register_time_problems, repeated_stations,
                                      routed_problems, run_distance, segment_problems)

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
        assert [(c.a, c.b) for c in m.chords] == [(codes[0], codes[-1])]


def test_a_chord_across_two_stations_is_taken_rather_than_a_stretch_left_unmeasured():
    # JAKK, KPB, AK, TPK: AK - TPK would go back through KPB and JAKK, so the
    # tables measure the run only by the chord across both, which costs more
    # than across one but less than leaving any stretch unmeasured.
    m = measure_run(JAKARTA, ['JAKK', 'KPB', 'AK', 'TPK'])
    assert (m.km, m.unmeasured, m.passed_over) == (8.115, (), ('KPB', 'AK'))


def test_a_chord_is_only_a_reading_with_no_station_between():
    # The tables print A - C 25 km directly, but measure A - B - C shorter, so
    # a route between them runs through B: no chord across Y, which the run
    # prints out of the way, but a stretch the tables do not measure.
    g = build_topology([corridor('L', ('A', 0.0), ('B', 10.0), ('C', 20.0), ('Y', 30.0))],
                       [('A', 'C', 25.0)])
    m = measure_run(g, ['A', 'Y', 'C'])
    assert (m.unmeasured, m.chords, m.km) == ((Stretch('A', 'Y'),), (), 10.0)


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


# --- the holes the tables have, and only those -----------------------------------

def _row_of(codes: list[str], kms: list[float], register: float, no: str = '9'):
    """A one-run register row over `codes`, its keyframes at `kms`."""
    rows = tuple(Row(c, c, 90, 60 * i, 60 * i, 'stop', '') for i, c in enumerate(codes))
    run = Run(no, 'Test', codes[0], codes[-1], rows)
    trip = {'n': no, 'k': [[60 * i, 60 * i, km, c, 0] for i, (c, km) in enumerate(zip(codes, kms))]}
    return {'no': no, 'service': 'Test', 'km': register, 'runs': [no]}, {no: run}, {no: trip}


def test_two_stations_swapped_in_a_run_fail_though_the_row_still_agrees():
    # A - C - B - D: the tables route A to C through B, which the run prints
    # later, so A - C is measured as a stretch they do not cover, and C - D as
    # the chord across B -- as KA 1 with Kandangan and Benowo swapped was. The
    # routed track makes up the rest, so the row agrees with the register;
    # only the stretch and the chord, neither a known hole, give it away.
    train, runs, trips = _row_of(['A', 'C', 'B', 'D'], [0.0, 20.0, 30.0, 40.0], 30.0)
    c = check_row(LINE, train, runs, trips)
    assert c.unmeasured == (('9', Stretch('A', 'C'), 20.0),) and c.off == 0.0
    assert c.chords == (('9', Stretch('C', 'D', ('B',)), ('B',)),)
    problems = hole_problems([c])
    assert len(problems) == 2
    assert 'A - C is not measured by the tables' in problems[0]
    assert 'C - D straight across B' in problems[1]


def test_a_known_hole_passes_within_its_slack_either_way_round(monkeypatch):
    monkeypatch.setattr(verify_distances, 'HOLES', (Hole('C', 'Q', 4.0, 'test'),))
    for km in (4.0 * (1 + HOLE_SLACK) - 0.001, 4.0 * (1 - HOLE_SLACK) + 0.001):
        for codes, kms in ((['A', 'B', 'C', 'Q'], [0.0, 10.0, 20.0, 20.0 + km]),
                           (['Q', 'C', 'B'], [0.0, km, km + 10.0])):
            c = check_row(LINE, *_row_of(codes, kms, kms[-1]))
            assert c.unmeasured and hole_problems([c]) == []


def test_a_known_hole_routed_more_than_its_slack_off_fails(monkeypatch):
    # Pangrango's last 3.9 km routed twice over is under 2% of its 56.7 km row.
    monkeypatch.setattr(verify_distances, 'HOLES', (Hole('C', 'Q', 4.0, 'test'),))
    for km in (4.0 * (1 + HOLE_SLACK) + 0.002, 4.0 * (1 - HOLE_SLACK) - 0.002, 4.25, 3.75, 8.0):
        c = check_row(LINE, *_row_of(['A', 'B', 'C', 'Q'], [0.0, 10.0, 20.0, 20.0 + km],
                                     20.0 + km))
        assert 'from the 4.000 its hole pins' in hole_problems([c])[0]


def test_a_chord_the_tables_are_not_known_to_print_fails(monkeypatch):
    train, runs, trips = _row_of(['JAKK', 'KPB', 'AC', 'TPK'], [0.0, 1.4, 3.0, 8.1], 8.115)
    c = check_row(JAKARTA, train, runs, trips)
    assert c.chords == (('9', Stretch('JAKK', 'TPK', ('KPB', 'AC')), ('KPB',)),)
    assert hole_problems([c]) == []
    monkeypatch.setattr(verify_distances, 'CHORDS', ())
    assert 'straight across KPB' in hole_problems([c])[0]
    # Nor does a pinned chord's pair pass across stations it does not name.
    monkeypatch.setattr(verify_distances, 'CHORDS', (Chord('JAKK', 'TPK', ('AK',), 'test'),))
    assert hole_problems([c])


# --- the gate -------------------------------------------------------------------

def test_the_gate_fails_on_any_run_more_than_ten_percent_out():
    assert gate([0.01, 0.02, 0.11]) is False
    assert gate([0.01, -0.11]) is False
    assert gate([0.0, GATE, -GATE]) is True


def test_the_gate_has_no_exceptions_list():
    assert not hasattr(verify_distances, 'EXCEPTIONS')
    assert (GATE, REPORT, ROUTED_GATE, HOLE_SLACK) == (0.10, 0.03, 0.05, 0.05)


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


# --- the register against the timetables and the track ------------------------

def _two_legs():
    out = Run('1', 'T', 'A', 'B', (Row('A', 'Alpha', 90, None, 23 * 3600, 'origin', ''),
                                    Row('B', 'Bravo', 90, 86400 + 600, None, 'destination', '')))
    on = Run('2', 'T', 'B', 'C', (Row('B', 'Bravo', 90, None, 1200, 'origin', ''),
                                   Row('C', 'Charlie', 90, 1830, None, 'destination', '')))
    train = {'no': '1-2', 'service': 'T', 'km': 30.0, 'runs': ['1', '2'],
             'dep': '23:00', 'arr': '00:30'}
    return train, {'1': out, '2': on}


def test_a_row_departs_with_its_first_run_and_arrives_with_its_last():
    train, runs = _two_legs()
    assert register_time_problems([train], runs) == []
    # Printed the other way round, as ten rows of trains.json once had them.
    backwards = dict(train, runs=['2', '1'])
    assert register_time_problems([backwards], runs) == [
        '1-2: register 23:00-00:30, its runs 2, 1 00:20-00:10']
    assert register_time_problems([dict(train, dep='23:01')], runs)
    assert register_time_problems([dict(train, arr='00:31')], runs)


def test_a_row_s_routed_km_is_held_within_its_own_gate():
    train, _ = _two_legs()
    for km, ok in ((30.0 * (1 + ROUTED_GATE) - 0.01, True), (30.0 * (1 - ROUTED_GATE) + 0.01, True),
                   (30.0 * (1 + ROUTED_GATE) + 0.01, False), (30.0 * (1 - ROUTED_GATE) - 0.01, False),
                   (31.6, False), (28.4, False)):
        trips = {'1': {'k': [[0, 0, 0.0, 'A', 0], [1, 1, 10.0, 'B', 0]]},
                 '2': {'k': [[2, 2, 0.0, 'B', 0], [3, 3, round(km - 10.0, 3), 'C', 0]]}}
        failures, rows = routed_problems([train], trips)
        assert (failures == []) == ok, km
        assert rows[0][1:] == ('1-2', 'T', 30.0, round(km, 3))
    assert routed_problems([train], {'1': trips['1']})[0] == [
        '1-2: runs 2 are not in the bundle']


def test_the_register_and_the_timetables_cover_each_other():
    rows = [{'no': no, 'runs': []} for no in UNTIMETABLED] + [{'no': '1-2', 'runs': ['1', '2']}]
    assert coverage_problems(rows, {'1': None, '2': None}) == []
    assert coverage_problems(rows, {'1': None, '2': None, '3': None}) == ['KA 3: in no register row']
    assert coverage_problems(rows[1:], {'1': None, '2': None})[0].startswith(
        'register rows with no run: R952, R953, R954;')
    assert coverage_problems(rows + [{'no': '5', 'runs': []}], {'1': None, '2': None})
    assert coverage_problems(rows + [{'no': '2', 'runs': ['2']}], {'1': None, '2': None}) == [
        'KA 2: in 2 register rows']
    assert coverage_problems(rows, {'1': None}) == ['KA 2: in the register, not in the timetables']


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


# Every kind of row, with the flags make_bundle.py gives it: 1 pass, 2 estimated.
KINDS = Run('8', 'Test', 'A', 'E', (
    Row('A', 'Alpha', 90, None, 28800, 'origin', ''),
    Row('B', 'Bravo', 90, 29100, 29100, 'pass', ''),
    Row('C', 'Charlie', 90, None, None, 'untimed_pass', ''),
    Row('D', 'Delta', 90, 29700, 29760, 'stop', ''),
    Row('X', 'X-ray', 90, None, None, 'untimed_stop', ''),
    Row('E', 'Echo', 90, 30300, None, 'destination', ''),
))
KIND_FRAMES = [[28800, 28800, 0.0, 'A', 0], [29100, 29100, 5.0, 'B', 1],
               [29400, 29400, 10.0, 'C', 3], [29700, 29760, 15.0, 'D', 0],
               [30000, 30030, 20.0, 'X', 2], [30300, 30300, 25.0, 'E', 0]]


def test_every_kind_of_row_with_its_own_flags_passes():
    assert printed_time_problems([KINDS], {'8': {'k': KIND_FRAMES}}) == []


@pytest.mark.parametrize('row, flags', [
    (1, 0),     # a pass flagged a stop: braked at, and on the departures board
    (3, 1),     # a stop flagged a pass
    (2, 1),     # an untimed pass whose estimated time would show as printed
    (4, 0),     # an untimed stop likewise
    (4, 3),     # an untimed stop flagged a pass
    (0, 2),     # a printed origin flagged estimated
])
def test_a_row_flagged_other_than_its_kind_fails(row, flags):
    frames = [list(k) for k in KIND_FRAMES]
    frames[row][4] = flags
    problems = printed_time_problems([KINDS], {'8': {'k': frames}})
    assert f'KA 8 at {KINDS.rows[row].code}: flags {flags}' in problems[0]


def test_a_run_printing_a_station_twice_fails():
    assert repeated_stations([KINDS, RUN]) == []
    twice = Run('7', 'Test', 'A', 'A', RUN.rows + (RUN.rows[0],))
    assert repeated_stations([KINDS, twice]) == ['KA 7 prints A more than once']


def test_no_committed_run_prints_a_station_twice(runs):
    assert repeated_stations(list(runs.values())) == []


def test_a_printed_pass_time_changed_in_the_bundle_fails():
    # Passes are most of the printed times: 18,242 of 35,535.
    frames = [list(k) for k in KIND_FRAMES]
    frames[1][0] = frames[1][1] = 29160
    assert printed_time_problems([KINDS], {'8': {'k': frames}}) == [
        'KA 8 at B: bundle 29160-29160, printed 29100-29100']


def test_an_estimated_time_is_not_held_to_a_print_it_does_not_have():
    frames = [list(k) for k in KIND_FRAMES]
    frames[2][0] = frames[2][1] = 29450
    frames[4][0], frames[4][1] = 30010, 30040
    assert printed_time_problems([KINDS], {'8': {'k': frames}}) == []


def test_a_keyframe_for_another_station_fails_however_its_times_and_flags_agree():
    frames = [list(k) for k in KIND_FRAMES]
    frames[3][3] = 'Q'
    assert printed_time_problems([KINDS], {'8': {'k': frames}}) == [
        'KA 8: keyframe Q where the timetable prints D']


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
    assert 'over the detour bound' in segment_problems({'A>B': _seg(16.1)}, TABLES, {})[0][0]
    assert segment_problems({'A>B': _seg(8.4)}, TABLES, {})[0] == []
    assert 'under the short bound' in segment_problems({'A>B': _seg(8.2)}, TABLES, {})[0][0]


def test_a_segment_more_than_a_quarter_over_its_table_km_fails_inside_the_detour_bound():
    # A route 1.4 times as long as the tables', as Brebes - Bulakamba was
    # routed on a broken copy, is inside build_shapes.py's detour bound, and,
    # on runs of 130 km, inside the routed gate too.
    assert segment_problems({'A>B': _seg(12.4)}, TABLES, {})[0] == []
    failures, reports, _ = segment_problems({'A>B': _seg(12.6)}, TABLES, {})
    assert 'more than 25%' in failures[0] and 'A>B' in reports[0]
    assert segment_problems({'A>B': _seg(14.0)}, TABLES, {})[0]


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


def test_every_unmeasured_stretch_and_chord_is_a_known_hole(checks):
    assert hole_problems(checks.values()) == []
    seen = {frozenset((s.a, s.b)) for c in checks.values() for _, s, _ in c.unmeasured}
    assert seen == {frozenset((h.a, h.b)) for h in HOLES}
    chords = {(frozenset((s.a, s.b)), across) for c in checks.values() for _, s, across in c.chords}
    assert chords == {(frozenset((ch.a, ch.b)), ch.across) for ch in CHORDS}


def test_each_hole_is_pinned_to_the_km_the_register_implies(checks):
    # A row whose only unmeasured stretches are one hole implies the hole's km:
    # its register km less the tables' km, per stretch. Every row but
    # 5505-5506, the register's own inconsistency, agrees to the metre.
    for hole in HOLES:
        implied = {}
        for no, c in checks.items():
            if c.unmeasured and all(hole.joins(s.a, s.b) for _, s, _ in c.unmeasured):
                implied[no] = round((c.register - c.tables) / len(c.unmeasured), 3)
        assert implied, hole
        off = {no: km for no, km in implied.items() if km != hole.km}
        assert off == ({'5505-5506': 2.929} if hole.a == 'THB' else {}), hole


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


def test_every_committed_row_departs_and_arrives_with_its_runs(trains, runs):
    assert register_time_problems(list(trains.values()), runs) == []
    assert trains['6003-5704']['runs'] == ['6003', '5704']


def test_every_committed_row_is_within_its_routed_gate(trains, trips):
    failures, rows = routed_problems(list(trains.values()), trips)
    assert failures == [] and len(rows) == 1811
    # The two worst, and nothing else within two points of the gate.
    assert [r[1] for r in rows[:2]] == ['5505-5506', '5502']
    assert abs(rows[2][0]) < ROUTED_GATE - 0.02


def test_the_committed_register_and_timetables_cover_each_other(trains, runs):
    assert coverage_problems(list(trains.values()), runs) == []


def test_every_printed_time_reaches_the_committed_bundle(runs, trips):
    assert printed_time_problems(list(runs.values()), trips) == []


# --- verify:geometry -----------------------------------------------------------

def test_verify_geometry_allows_the_reversals_build_shapes_allows():
    from scripts.build_shapes import REVERSALS
    text = (ROOT / 'scripts' / 'check-geometry.mjs').read_text(encoding='utf-8')
    block = text[text.index('const REVERSALS = {'):]
    block = block[:block.index('};')]
    named = {tuple(k.split()): int(m) for k, m in re.findall(r"'([A-Z@ ]+)': (\d+)", block)}
    assert named == {codes: minutes for codes, (minutes, _) in REVERSALS.items()}


def _geometry(bundle: dict, tmp_path: pathlib.Path) -> subprocess.CompletedProcess:
    node = shutil.which('node')
    if node is None:
        pytest.fail('node is not on PATH; verify:geometry needs it')
    path = tmp_path / 'bundle.json'
    path.write_text(json.dumps(bundle), encoding='utf-8')
    return subprocess.run([node, str(ROOT / 'scripts' / 'check-geometry.mjs'), str(path)],
                          capture_output=True, text=True, encoding='utf-8')


def _hav_km(a, b):
    p = math.pi / 180
    h = (math.sin((b[1] - a[1]) * p / 2) ** 2
         + math.cos(a[1] * p) * math.cos(b[1] * p) * math.sin((b[0] - a[0]) * p / 2) ** 2)
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def _segment(lon0: float, lon1: float) -> dict:
    """A straight segment along latitude -7, a point every 0.001 degree."""
    n = round(abs(lon1 - lon0) / 0.001)
    c = [[round(lon0 + (lon1 - lon0) * i / n, 5), -7.0] for i in range(n + 1)]
    d = [0.0]
    for a, b in zip(c, c[1:]):
        d.append(round(d[-1] + _hav_km(a, b), 3))
    return {'c': c, 'd': d}


def _tiny_bundle(trips: list[dict]) -> dict:
    """Gubeng, Sidotopo and Surabaya Kota on one line, west to east."""
    segments = {'SGU>SDT': _segment(110.0, 110.01), 'SDT>SB': _segment(110.01, 110.02),
                'SDT>SGU': _segment(110.01, 110.0), 'SB>SDT': _segment(110.02, 110.01)}
    stops = {c: {'n': c, 'x': x, 'y': -7.0, 'g': ''}
             for c, x in (('SGU', 110.0), ('SDT', 110.01), ('SB', 110.02))}
    used = {k for t in trips for k in t['g']}
    return {'regions': [], 'routes': {'R': {'name': 'R', 'color': '#000000', 'c': 'X', 'g': ''}},
            'stops': stops, 'segments': {k: v for k, v in segments.items() if k in used},
            'trips': trips}


def _trip(n: str, g: list[str], codes: list[str], middle: tuple[int, int, int]) -> dict:
    """A trip over `g`, its middle keyframe (arrival, departure, flags) as given."""
    kms = [0.0]
    for key in g:
        kms.append(round(kms[-1] + _segment(0, 0.01)['d'][-1], 3))
    arr, dep, flags = middle
    k = [[0, 0, kms[0], codes[0], 0], [arr, dep, kms[1], codes[1], flags],
         [dep + 600, dep + 600, kms[2], codes[2], 0]]
    return {'n': n, 'r': 'R', 'h': codes[-1], 'c': 'X', 'o': 'KAI', 'f': False, 'g': g, 'k': k}


def test_verify_geometry_passes_a_run_that_runs_straight_through(tmp_path):
    trip = _trip('1', ['SGU>SDT', 'SDT>SB'], ['SGU', 'SDT', 'SB'], (600, 600, 1))
    p = _geometry(_tiny_bundle([trip]), tmp_path)
    assert p.returncode == 0, p.stderr


def test_verify_geometry_fails_a_run_that_turns_back_where_its_segments_meet(tmp_path):
    # As a run printing two stations swapped is drawn: out past one, and back.
    trip = _trip('1', ['SGU>SDT', 'SDT>SGU'], ['SGU', 'SDT', 'SGU'], (600, 4200, 0))
    p = _geometry(_tiny_bundle([trip]), tmp_path)
    assert p.returncode == 1 and 'KA 1 @ SDT: turns 180 degrees' in p.stderr


def test_verify_geometry_fails_a_segment_that_does_not_join_its_keyframes(tmp_path):
    # A station renamed in the keyframes and not the segments: the trip's line
    # no longer runs through the stations it says it does.
    trip = _trip('1', ['SGU>SDT', 'SDT>SB'], ['SGU', 'SB', 'SB'], (600, 600, 1))
    p = _geometry(_tiny_bundle([trip]), tmp_path)
    assert p.returncode == 1 and 'KA 1: segment SGU>SDT between keyframes SGU and SB' in p.stderr
    # A routing point names its station before the @.
    trip = _trip('1', ['SGU>SDT', 'SDT>SB'], ['SGU', 'SDT', 'SB'], (600, 600, 1))
    bundle = _tiny_bundle([trip])
    bundle['segments']['SGU>SDT@east'] = bundle['segments'].pop('SGU>SDT')
    bundle['segments']['SDT@east>SB'] = bundle['segments'].pop('SDT>SB')
    trip['g'] = ['SGU>SDT@east', 'SDT@east>SB']
    p = _geometry(bundle, tmp_path)
    assert p.returncode == 0, p.stderr


def test_verify_geometry_keeps_a_named_reversal_only_at_a_long_enough_timed_stop(tmp_path):
    # Sidotopo's reversal is real: from Gubeng in, and out to Surabaya Kota,
    # here drawn back along the same track.
    g = ['SGU>SDT', 'SDT>SGU']
    for middle, ok in (((600, 600 + 30 * 60, 0), True), ((600, 600 + 29 * 60, 0), False),
                       ((600, 600, 1), False), ((600, 600 + 40 * 60, 2), False)):
        trip = _trip('1', g, ['SGU', 'SDT', 'SB'], middle)
        bundle = _tiny_bundle([trip])
        bundle['segments']['SDT>SB'] = bundle['segments'].pop('SDT>SGU')
        trip['g'] = ['SGU>SDT', 'SDT>SB']
        p = _geometry(bundle, tmp_path)
        assert (p.returncode == 0) == ok, (middle, p.stdout, p.stderr)
        if ok:
            assert 'KA 1 at SDT, 180 degrees' in p.stdout


def test_every_committed_segment_agrees_with_its_table_km(bundle):
    network = _read(ROOT / 'data' / 'gapeka' / 'network.json', 'scripts/parse_gapeka.py')
    from scripts.build_shapes import table_kms
    failures, _, tabled = segment_problems(
        bundle['segments'], table_kms(network['corridors'], network['pairs']))
    assert failures == [] and tabled > 700
