"""The GTFS feed: every timetabled run a trip, every row a stop time.

The rule tests build rows by hand, so each shows one rule. The last tests hold
the committed feed, gtfs/*.txt and data/gtfs_java.zip, to the timetables it
was built from, and run validate.py's structural check over it.
"""
import copy
import csv
import json
import pathlib
import zipfile

import pytest

from conftest import committed
from scripts.build_gtfs import (DAILY, END, FAKULTATIF, FEED, START, assemble_shape,
                                gtfs_time, input_problems, long_names, route_id, routes_of,
                                row_km,
                                run_from_record, service_id, stop_time_for, stop_times_for,
                                trip_for)
from scripts.gapeka.timetables import Row, Run
from scripts.package import FILE_644, STAMP, UNIX, zip_feed
from scripts.validate import check_feed, seconds, stretches, validate_coords

ROOT = pathlib.Path(__file__).resolve().parents[1]

PASS_ROW = Row('TES', 'Tandes', 115, 30060, 30060, 'pass', '')
UNTIMED_PASS = Row('KDA', 'Kandangan', 115, None, None, 'untimed_pass', '')
UNTIMED_STOP = Row('CTA', 'Citayam', 90, None, None, 'untimed_stop', '')
STOP = Row('SMT', 'Semarang Tawang', 50, 40140, 40440, 'stop', '')
# KA 1802 at Cisauk: arrives 23:59:00, departs 00:01:00, rolled past midnight.
AFTER_MIDNIGHT = Row('CSK', 'Cisauk', 70, 86340, 86460, 'stop', '')


def test_a_pass_cannot_be_boarded_or_left():
    row = stop_time_for(PASS_ROW, (30060, 30060, False), 5.0)
    assert (row['pickup_type'], row['drop_off_type']) == ('1', '1')
    row = stop_time_for(UNTIMED_PASS, (30100, 30100, True), 6.0)
    assert (row['pickup_type'], row['drop_off_type']) == ('1', '1')


def test_an_untimed_stop_is_an_ordinary_stop():
    row = stop_time_for(UNTIMED_STOP, (30100, 30100, True), 6.0)
    assert (row['pickup_type'], row['drop_off_type']) == ('0', '0')


def test_an_estimated_time_is_not_a_timepoint():
    assert stop_time_for(UNTIMED_STOP, (30100, 30100, True), 6.0)['timepoint'] == '0'


def test_a_printed_time_is_a_timepoint_and_is_written_as_printed():
    row = stop_time_for(STOP, (40140, 40440, False), 300.0)
    assert (row['arrival_time'], row['departure_time'], row['timepoint']) == \
        ('11:09:00', '11:14:00', '1')


def test_a_time_past_midnight_is_written_past_24_00():
    row = stop_time_for(AFTER_MIDNIGHT, (86340, 86460, False), 20.0)
    assert (row['arrival_time'], row['departure_time']) == ('23:59:00', '24:01:00')
    assert gtfs_time(86400 + 15 * 60) == '24:15:00' and gtfs_time(90180) == '25:03:00'


def test_national_route_ids_are_distinct_per_service():
    assert route_id('Argo', 'ARGO SEMERU') != route_id('Argo', 'BIMA')
    assert route_id('Argo', 'Argo Semeru') == 'KA_ARGO_ARGO_SEMERU'
    assert route_id('Ekonomi Lokal (Feeder)', 'Ka Feeder') == 'KA_EKONOMI_LOKAL_FEEDER_KA_FEEDER'


def test_a_fakultatif_row_gets_the_service_that_runs_on_no_day():
    assert service_id({'no': '70F-67F', 'jenis': 'FAKULTATIF'}) == FAKULTATIF
    assert service_id({'no': '32-33', 'jenis': 'REGULER'}) == DAILY


def test_a_row_whose_class_and_number_disagree_fails():
    with pytest.raises(ValueError):
        service_id({'no': '75', 'jenis': 'FAKULTATIF'})
    with pytest.raises(ValueError):
        service_id({'no': '75F', 'jenis': 'REGULER'})


def register_row(no, runs, operator='PT. KCI', service='Commuter Line Jenggala'):
    return {'no': no, 'runs': runs, 'operator': operator, 'category': 'Ekonomi Lokal',
            'service': service, 'jenis': 'REGULER'}


def test_a_route_s_agency_is_the_operator_most_of_its_runs_print():
    # Commuter Line Jenggala: twelve rows PT. KCI, KA 506 PT. KAI.
    trains = [register_row('506', ['506'], 'PT. KAI')] + [
        register_row(str(500 + i), [str(500 + i)]) for i in range(1, 4)]
    rows, agency_of, operators = routes_of(trains)
    rid = route_id('Ekonomi Lokal', 'Commuter Line Jenggala')
    assert list(rows) == [rid] and agency_of == {rid: 'PT. KCI'}
    assert operators[rid] == {'PT. KCI': 3, 'PT. KAI': 1}


def test_a_register_row_with_no_runs_makes_no_route_and_an_unknown_operator_fails():
    assert routes_of([register_row('R951', [])]) == ({}, {}, {})
    with pytest.raises(SystemExit, match='PT. Railink'):
        routes_of([register_row('1', ['1'], 'PT. Railink')])


def test_routes_sharing_a_service_name_are_told_apart_by_class():
    rows = {'KA_EKSEKUTIF_CAMPURAN_AMBARAWA': {'service': 'Ambarawa',
                                               'category': 'Eksekutif Campuran'},
            'KA_EKONOMI_JARAK_JAUH_AMBARAWA': {'service': 'AMBARAWA',
                                               'category': 'Ekonomi Jarak Jauh'},
            'KA_ARGO_ANGGREK': {'service': 'Anggrek', 'category': 'Argo'}}
    assert long_names(rows) == {
        'KA_EKSEKUTIF_CAMPURAN_AMBARAWA': 'Ambarawa (Eksekutif Campuran)',
        'KA_EKONOMI_JARAK_JAUH_AMBARAWA': 'AMBARAWA (Ekonomi Jarak Jauh)',
        'KA_ARGO_ANGGREK': 'Anggrek'}


def test_no_two_committed_routes_share_a_long_name(feed):
    names = [r['route_long_name'].casefold() for r in feed['routes.txt']]
    assert len(names) == len(set(names)) == 144
    assert 'banyubiru (ekonomi jarak jauh)' in names


def test_a_trip_is_headed_for_the_station_it_ends_at():
    run = Run('9', 'Test', 'A', 'C', (
        Row('A', 'Asal', 100, None, 36000, 'origin', ''),
        Row('C', 'Tujuan', None, 36600, None, 'destination', '')))
    trip = trip_for(run, register_row('9', ['9']), 'shp_0001')
    assert trip == {'route_id': route_id('Ekonomi Lokal', 'Commuter Line Jenggala'),
                    'service_id': DAILY, 'trip_id': '9', 'trip_short_name': '9',
                    'trip_headsign': 'Tujuan', 'shape_id': 'shp_0001'}


def test_inputs_that_disagree_are_each_named():
    run = Run('9', 'Test', 'A', 'C', (
        Row('A', 'A', 100, None, 36000, 'origin', ''),
        Row('B', 'B', 100, 36300, 36300, 'pass', ''),
        Row('C', 'C', None, 36600, None, 'destination', '')))
    lines = {'A>B@x': [], 'B@x>C': []}
    placed = {'A': {}, 'B': {}, 'C': {}}
    ok = {'9': ['A>B@x', 'B@x>C']}
    assert input_problems([run], ok, lines, {'9': {}}, placed) == []
    assert input_problems([run], {'9': ['A>B@x', 'B@x>D']}, lines, {'9': {}}, placed) == [
        'run 9: its segment keys do not give back its stations']
    assert input_problems([run], {'9': ['A>B', 'B>C']}, lines, {'9': {}}, placed) == [
        'run 9: a segment key is not in gtfs/segments.txt']
    assert input_problems([run], ok, lines, {}, {'A': {}, 'C': {}}) == [
        'run 9 is in no register row', 'run 9: B has no coordinate']


def test_each_row_sits_where_its_segment_starts():
    assert row_km(['A>B', 'B>C'], {'A>B': 1.25, 'B>C': 2.5}) == [0.0, 1.25, 3.75]


LINES = {'A>B': [(-7.0, 110.0, 0.0), (-7.0, 110.01, 1.104)],
         'B>C': [(-7.0, 110.01, 0.0), (-7.01, 110.01, 0.5), (-7.02, 110.01, 1.112)]}


def test_a_shape_is_its_segments_end_to_end_counted_from_the_run_s_start():
    assert assemble_shape(['A>B', 'B>C'], LINES) == [
        (-7.0, 110.0, 0.0), (-7.0, 110.01, 1.104), (-7.01, 110.01, 1.604),
        (-7.02, 110.01, 2.216)]


def test_segments_that_do_not_meet_fail():
    lines = {**LINES, 'B>C': [(-7.5, 110.0, 0.0), (-7.6, 110.0, 11.1)]}
    with pytest.raises(ValueError):
        assemble_shape(['A>B', 'B>C'], lines)


def test_an_untimed_row_is_estimated_by_its_km_and_carries_it():
    run = Run('9', 'Test', 'A', 'C', (
        Row('A', 'A', 100, None, 36000, 'origin', ''),
        Row('B', 'B', 100, None, None, 'untimed_stop', ''),
        Row('C', 'C', None, 36600, None, 'destination', '')))
    rows = stop_times_for(run, [0.0, 2.5, 10.0])
    assert [(r['stop_sequence'], r['arrival_time'], r['departure_time'], r['timepoint'],
             r['shape_dist_traveled']) for r in rows] == [
        ('1', '10:00:00', '10:00:00', '1', '0.000'),
        ('2', '10:02:30', '10:02:30', '0', '2.500'),
        ('3', '10:10:00', '10:10:00', '1', '10.000')]
    assert {r['trip_id'] for r in rows} == {'9'}


def island_bbox():
    path = ROOT / 'data' / 'regions.json'
    if not path.exists():
        committed(path, 'git checkout data/regions.json')
    regions = json.loads(path.read_text(encoding='utf-8'))
    return next(r['bbox'] for r in regions if r['id'] == 'java')


def test_validate_accepts_coordinates_across_the_island():
    assert validate_coords([('MER', -5.93, 106.0), ('KTG', -8.14, 114.40)],
                           island_bbox()) == []


def test_validate_rejects_a_stop_off_the_island():
    # Padang, on Sumatra: a coordinate from the wrong island entirely.
    assert len(validate_coords([('PD', -0.95, 100.35)], island_bbox())) == 1


def tiny_feed():
    """A feed of one trip, A to C past B, that check_feed() passes."""
    return {
        'agency.txt': [{'agency_id': 'KAI', 'agency_name': 'KAI', 'agency_url': 'https://x',
                        'agency_timezone': 'Asia/Jakarta'}],
        'stops.txt': [{'stop_id': c, 'stop_name': c, 'stop_lat': '-7.0', 'stop_lon': lon}
                      for c, lon in (('A', '110.0'), ('B', '110.01'), ('C', '110.02'))],
        'routes.txt': [{'route_id': 'R', 'agency_id': 'KAI', 'route_type': '2',
                        'route_long_name': 'Test'}],
        'trips.txt': [{'route_id': 'R', 'service_id': DAILY, 'trip_id': '9', 'shape_id': 's'}],
        'stop_times.txt': [
            {'trip_id': '9', 'arrival_time': a, 'departure_time': d, 'stop_id': c,
             'stop_sequence': str(i), 'pickup_type': p, 'drop_off_type': p,
             'shape_dist_traveled': km, 'timepoint': tp}
            for i, (a, d, c, p, km, tp) in enumerate((
                ('23:50:00', '23:50:00', 'A', '0', '0.000', '1'),
                ('23:55:00', '23:55:00', 'B', '1', '1.104', '1'),
                ('24:02:00', '24:02:00', 'C', '0', '2.208', '1')), 1)],
        'calendar.txt': [{'service_id': DAILY, **{d: '1' for d in (
            'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')},
            'start_date': START, 'end_date': END}],
        'shapes.txt': [{'shape_id': 's', 'shape_pt_lat': '-7.0', 'shape_pt_lon': lon,
                        'shape_pt_sequence': str(i), 'shape_dist_traveled': km}
                       for i, (lon, km) in enumerate((('110.0', '0.000'), ('110.01', '1.104'),
                                                      ('110.02', '2.208')), 1)],
        'feed_info.txt': [{'feed_publisher_name': 'x', 'feed_publisher_url': 'https://x',
                           'feed_lang': 'id', 'feed_start_date': START,
                           'feed_end_date': END}],
    }


def test_a_sound_feed_has_no_errors():
    assert check_feed(tiny_feed(), island_bbox()) == []


def broken(change):
    feed = copy.deepcopy(tiny_feed())
    change(feed)
    return check_feed(feed, island_bbox())


def test_a_stop_sequence_out_of_order_fails():
    def swap(feed):
        st = feed['stop_times.txt']
        st[1]['stop_sequence'], st[2]['stop_sequence'] = '3', '2'
    assert any('out of order' in e for e in broken(swap))


def test_a_time_going_backwards_fails():
    def back(feed):
        feed['stop_times.txt'][2]['arrival_time'] = '00:02:00'   # not rolled past 24:00
    assert any('backwards' in e for e in broken(back))


def test_a_departure_before_its_arrival_fails():
    def early(feed):
        feed['stop_times.txt'][1]['departure_time'] = '23:54:00'
    assert any('departs before it arrives' in e for e in broken(early))


def test_an_unknown_stop_fails():
    def unknown(feed):
        feed['stop_times.txt'][1]['stop_id'] = 'ZZ'
    assert any('unknown stop ZZ' in e for e in broken(unknown))


def test_a_trip_with_no_stop_times_fails():
    def empty(feed):
        feed['trips.txt'].append({**feed['trips.txt'][0], 'trip_id': '10'})
    assert broken(empty) == ['trip 10: no stop times']


def test_a_feed_with_no_trips_and_no_stop_times_fails():
    def empty(feed):
        feed['trips.txt'], feed['stop_times.txt'] = [], []
    headers = {name: list(rows[0]) for name, rows in tiny_feed().items()}
    feed = copy.deepcopy(tiny_feed())
    empty(feed)
    assert check_feed(feed, island_bbox(), headers) == [
        'trips.txt: no rows', 'stop_times.txt: no rows']


def test_a_header_only_file_is_held_to_its_columns():
    feed = {**copy.deepcopy(tiny_feed()), 'stop_times.txt': []}
    errors = check_feed(feed, island_bbox(), {'stop_times.txt': ['trip_id', 'stop_id']})
    assert errors == ['stop_times.txt: missing columns arrival_time, departure_time, '
                      'stop_sequence, pickup_type, drop_off_type, shape_dist_traveled, timepoint']


def test_a_file_with_neither_rows_nor_header_has_no_columns():
    feed = {**copy.deepcopy(tiny_feed()), 'calendar.txt': []}
    assert check_feed(feed, island_bbox())[0].startswith('calendar.txt: missing columns')


@pytest.mark.parametrize('name, col', [('stops.txt', 'stop_name'),
                                       ('agency.txt', 'agency_timezone'),
                                       ('feed_info.txt', 'feed_publisher_name')])
def test_an_empty_required_field_fails(name, col):
    def blank(feed):
        feed[name][0][col] = ''
    assert broken(blank) == [f'{name} line 2: empty {col}']


def test_a_calendar_day_other_than_0_or_1_fails():
    def two(feed):
        feed['calendar.txt'][0]['monday'] = '2'
    assert broken(two) == [f'service {DAILY}: monday not 0 or 1']


def test_feed_info_must_be_there_and_one_row():
    def gone(feed):
        del feed['feed_info.txt']
    assert broken(gone) == ['missing file feed_info.txt']

    def twice(feed):
        feed['feed_info.txt'].append(feed['feed_info.txt'][0])
    assert broken(twice) == ['feed_info.txt: 2 rows, not one']

    def bad_date(feed):
        feed['feed_info.txt'][0]['feed_end_date'] = '2027-11-30'
    assert broken(bad_date) == ['feed_info.txt: bad feed_end_date 2027-11-30']


def test_a_route_with_no_trips_fails():
    def idle(feed):
        feed['routes.txt'].append({'route_id': 'R2', 'agency_id': 'KAI', 'route_type': '2',
                                   'route_long_name': 'Idle'})
    assert broken(idle) == ['route R2: no trips']


def test_a_route_with_no_name_fails():
    def nameless(feed):
        feed['routes.txt'][0]['route_long_name'] = ''
    assert broken(nameless) == ['route R: neither a short nor a long name']


def test_a_stop_past_its_shape_s_end_fails():
    def far(feed):
        feed['stop_times.txt'][2]['shape_dist_traveled'] = '2.300'
    assert broken(far) == ["trip 9 seq 3: 2.3 km is past its shape's end, 2.208 km"]


def test_a_stop_within_rounding_of_its_shape_s_end_passes():
    def near(feed):
        feed['stop_times.txt'][2]['shape_dist_traveled'] = '2.210'
    assert broken(near) == []


def test_an_unknown_trip_in_stop_times_fails():
    def stray(feed):
        feed['stop_times.txt'].append({**feed['stop_times.txt'][0], 'trip_id': '99'})
    assert broken(stray) == ['stop_times: unknown trip 99']


@pytest.mark.parametrize('col', ['route_id', 'service_id', 'shape_id'])
def test_a_trip_with_an_unknown_route_service_or_shape_fails(col):
    def unknown(feed):
        feed['trips.txt'][0][col] = 'ZZ'
    assert f'trip 9: unknown {col} ZZ' in broken(unknown)


# This feed's own form, stricter than GTFS (see validate.py's docstring).
def test_an_estimated_time_left_blank_fails_though_gtfs_allows_it():
    def blank(feed):
        st = feed['stop_times.txt'][1]
        st['timepoint'], st['arrival_time'], st['departure_time'] = '0', '', ''
    assert broken(blank) == ['stop_times.txt line 3: empty arrival_time, departure_time']


def test_a_trip_s_rows_out_of_file_order_fail_though_gtfs_allows_it():
    def shuffled(feed):
        st = feed['stop_times.txt']
        st[1], st[2] = st[2], st[1]
    assert any('out of order' in e for e in broken(shuffled))


def test_a_distance_going_backwards_fails():
    def back(feed):
        feed['stop_times.txt'][2]['shape_dist_traveled'] = '1.000'
    assert any('distance goes backwards' in e for e in broken(back))


def test_a_stretch_s_time_runs_from_the_last_departure_not_arrival():
    # B is a stop: in at 23:55, out at 23:58. B to C is 4 minutes, not 7.
    st = tiny_feed()['stop_times.txt']
    st[1]['departure_time'] = '23:58:00'
    ab, bc = stretches(st)
    assert (ab.seconds, bc.a, bc.b, bc.seconds) == (300, 'B', 'C', 240)
    assert bc.kmh == pytest.approx(1.104 / 240 * 3600)


def test_speeds_are_taken_between_printed_times_only():
    st = tiny_feed()['stop_times.txt']
    st[1]['timepoint'] = '0'
    [s] = stretches(st, {('9', 1): 100, ('9', 2): 120})
    assert (s.trip, s.a, s.b, s.seconds, s.limit, s.table_km) == ('9', 'A', 'C', 720, 120, None)
    assert s.kmh == s.routed_kmh == pytest.approx(2.208 / 720 * 3600)


def test_a_stretch_s_speed_is_by_the_tables_km_where_they_print_every_pair():
    # KOS > KLI is over its 115 limit even at the tables' 3.910 km in 2 minutes:
    # the minutes are rounded, whatever track the feed draws.
    st = tiny_feed()['stop_times.txt']
    st[1]['timepoint'] = '0'
    tables = {('A', 'B'): [1.0], ('B', 'C'): [0.9, 1.3]}     # B - C nearest 1.104: 1.3
    [s] = stretches(st, {}, tables)
    assert s.table_km == pytest.approx(2.3) and s.km == pytest.approx(2.208)
    assert s.kmh == pytest.approx(2.3 / 720 * 3600)
    assert s.routed_kmh == pytest.approx(2.208 / 720 * 3600)


def test_a_stretch_with_a_pair_the_tables_skip_is_timed_by_the_routed_km():
    st = tiny_feed()['stop_times.txt']
    st[1]['timepoint'] = '0'
    [s] = stretches(st, {}, {('A', 'B'): [1.0]})
    assert s.table_km is None and s.kmh == s.routed_kmh


# The committed feed.

def read(name):
    path = ROOT / 'gtfs' / name
    if not path.exists():
        committed(path, 'scripts/build_gtfs.py')
    with open(path, encoding='utf-8') as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope='module')
def feed():
    return {name: read(name) for name in FEED}


@pytest.fixture(scope='module')
def runs():
    path = ROOT / 'data' / 'gapeka' / 'timetables.json'
    if not path.exists():
        committed(path, 'scripts/parse_gapeka.py')
    return [run_from_record(r) for r in json.loads(path.read_text(encoding='utf-8'))['runs']]


@pytest.fixture(scope='module')
def by_trip(feed):
    out = {}
    for r in feed['stop_times.txt']:
        out.setdefault(r['trip_id'], []).append(r)
    return out


def test_every_run_is_a_trip_and_every_row_a_stop_time(feed, runs, by_trip):
    assert len(feed['trips.txt']) == len(runs) == 2089
    assert len(feed['stop_times.txt']) == sum(len(run.rows) for run in runs) == 48685
    for run in runs:
        assert [r['stop_id'] for r in by_trip[run.no]] == [row.code for row in run.rows], run.no


def test_every_printed_time_reaches_the_feed_unchanged(runs, by_trip):
    for run in runs:
        for row, st in zip(run.rows, by_trip[run.no]):
            if row.kind.startswith('untimed'):
                assert st['timepoint'] == '0', (run.no, row.code)
                continue
            assert st['timepoint'] == '1', (run.no, row.code)
            if row.arr is not None:
                assert seconds(st['arrival_time']) == row.arr, (run.no, row.code)
            if row.dep is not None:
                assert seconds(st['departure_time']) == row.dep, (run.no, row.code)


def test_only_passes_are_shut_to_passengers(runs, by_trip):
    for run in runs:
        for row, st in zip(run.rows, by_trip[run.no]):
            shut = '1' if row.kind in ('pass', 'untimed_pass') else '0'
            assert (st['pickup_type'], st['drop_off_type']) == (shut, shut), (run.no, row.code)


def test_fakultatif_runs_are_on_a_calendar_active_on_no_day(feed):
    path = ROOT / 'data' / 'gapeka' / 'trains.json'
    if not path.exists():
        committed(path, 'scripts/parse_gapeka.py')
    register = json.loads(path.read_text(encoding='utf-8'))['trains']
    fakultatif = {no for t in register if t['jenis'] == 'FAKULTATIF' for no in t['runs']}
    services = {t['trip_id']: t['service_id'] for t in feed['trips.txt']}
    assert {no for no, s in services.items() if s == FAKULTATIF} == fakultatif
    days = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
    calendar = {c['service_id']: c for c in feed['calendar.txt']}
    assert [calendar[FAKULTATIF][d] for d in days] == ['0'] * 7
    assert [calendar[DAILY][d] for d in days] == ['1'] * 7
    assert calendar[DAILY]['start_date'] == '20261201'


def test_each_stop_sits_on_a_point_of_its_trip_s_shape(feed, by_trip):
    points = {}
    for p in feed['shapes.txt']:
        points.setdefault(p['shape_id'], {})[p['shape_dist_traveled']] = \
            (p['shape_pt_lat'], p['shape_pt_lon'])
    for t in feed['trips.txt']:
        shape = points[t['shape_id']]
        for st in by_trip[t['trip_id']]:
            assert st['shape_dist_traveled'] in shape, (t['trip_id'], st['stop_id'])


def test_the_committed_feed_passes_validation(feed):
    assert check_feed(feed, island_bbox()) == []


def test_the_published_zip_is_the_committed_feed():
    path = ROOT / 'data' / 'gtfs_java.zip'
    if not path.exists():
        committed(path, 'scripts/package.py')
    with zipfile.ZipFile(path) as z:
        assert z.namelist() == list(FEED)
        for name in FEED:
            # A checkout may give gtfs/ CRLF line ends; the zip always has LF.
            assert z.read(name) == (ROOT / 'gtfs' / name).read_bytes().replace(
                b'\r\n', b'\n'), name


def tiny_gtfs(tmp_path, newline=b'\n'):
    src = tmp_path / ('crlf' if newline == b'\r\n' else 'lf')
    src.mkdir()
    for name in FEED:
        (src / name).write_bytes(newline.join([b'a,b', b'1,2', b'']))
    return src


def test_the_zip_s_bytes_do_not_depend_on_the_platform_or_line_ends(tmp_path, monkeypatch):
    # ZipInfo marks an entry made on MS-DOS on Windows and on Unix elsewhere.
    # One Python, so one zlib: a build linking zlib-ng may deflate the same
    # bytes differently, which no setting here can change (see zip_feed).
    src = tiny_gtfs(tmp_path)
    made = []
    for platform in ('win32', 'linux'):
        monkeypatch.setattr(zipfile.sys, 'platform', platform)
        zip_feed(src, tmp_path / f'{platform}.zip')
        made.append((tmp_path / f'{platform}.zip').read_bytes())
    zip_feed(tiny_gtfs(tmp_path, b'\r\n'), tmp_path / 'crlf.zip')
    assert made[0] == made[1] == (tmp_path / 'crlf.zip').read_bytes()


def test_every_entry_is_stamped_and_marked_a_unix_file(tmp_path):
    assert STAMP == (2026, 12, 1, 0, 0, 0) and UNIX == 3 and FILE_644 == 0o100644 << 16
    zip_feed(tiny_gtfs(tmp_path), tmp_path / 'feed.zip')
    path = ROOT / 'data' / 'gtfs_java.zip'
    if not path.exists():
        committed(path, 'scripts/package.py')
    for zipped in (tmp_path / 'feed.zip', path):
        with zipfile.ZipFile(zipped) as z:
            for info in z.infolist():
                assert (info.date_time, info.create_system, info.external_attr,
                        info.compress_type) == (STAMP, UNIX, FILE_644, zipfile.ZIP_DEFLATED), \
                    (zipped.name, info.filename)
