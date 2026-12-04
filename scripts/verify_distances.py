"""The national distance check: GAPEKA 2026 against itself, and the bundle against it.

GAPEKA 2026 states each train's distance three ways that nothing in the build
ties together: the register prints a km for every train, the distance tables
print the km between stations, and the timetables print the stations each run
calls at or passes. This measures every register row along its runs' printed
stations through the tables, and compares the result with the km the row
prints. It also holds the bundle to the timetables and the segment library to
the tables. Everything below fails the build when it fails:

  * every register row with a timetable within GATE (10%) of its own km, with
    every row over REPORT (3%) reported. There is no exceptions list: a row out
    by more is a finding to look into, not to wave through.
  * every register row's routed km, its runs' lengths along the bundle's
    track, within ROUTED_GATE (5%) of its own km. This is the check on the
    geometry as a whole, independent of the tables: a segment routed the long
    way round where the tables print no km for it fails here, as does one
    within the segment bounds below but well over them on a run.
  * every register row's departure and arrival the first and last time its
    runs print, to the minute.
  * the register and the timetables covering each other: exactly the four
    empty-stock moves (UNTIMETABLED) with no run, and every run in a row.
  * every printed time in data/bundle.json equal to timetables.json's, and
    every row's pass and estimated flags those its kind implies.
  * no run printing a station twice. None in 2026 does, and measuring a run,
    like the bundle's keyframe km, finds a station by its code.
  * every segment's routed length agreeing with the tables' km between its
    ends, where the tables print one, by build_shapes.py's own guards: the
    detour bound above, the short bound below, and the km each allowed-short
    pair (SHORT) and routing point (POINTS) pins. Beyond those, a segment
    neither pins nor allows must be within TABLE_SLACK (25%) of its table km,
    which build_shapes.py only reports: its detour bound, 1.5 times the km
    plus one, lets a segment routed 1.4 times its length through, and on a
    long run so does the routed gate.

How a run is measured (measure_run()). Its stations the tables know are taken
in printed order and routed with topology.route_relasi(), every interior one a
via, so a split junction (Brumbung, Cirebon Prujakan, Kasugihan) takes the km
of the line the run is on. A station the tables do not print -- 76 timetable
codes are absent from them -- is passed over. Three things the tables do that a
plain route through every via would get wrong:

  * **A run's own end the tables do not know.** Pangrango ends at Bogor
    Paledang, BOP, which no table prints. The run is measured from the nearest
    station that is in the tables, and the stretch beyond is unmeasured.
  * **A link the tables do not print.** Page 1877's matrix is titled
    KPB-DU-THB-MRI but stops at THB, as it did in 2025, so the tables have no
    Tanah Abang - Manggarai figure. Routing through both would go round by
    Kampung Bandan and Gambir, back through stations the run has already
    called at. So a leg whose route passes a station the run prints elsewhere
    is not measured by it: no 2026 run calls at a station twice, so that route
    is the tables doubling back, not the train. The stretch is unmeasured.
  * **A chord across a station.** The tables' inline pair JAKK-TPK 8,115 is
    measured from Jakarta Kota to Tanjung Priuk through Kampungbandan, which
    the pair does not name. A run printing JAKK, KPB, TPK would double back
    through JAKK on the way out of KPB. Where the tables print one direct
    reading across a station that the run would otherwise double back at, the
    station is passed over and the chord measured instead.

An unmeasured stretch is compared, not dropped: its length along the run's
routed track, the bundle's keyframe km between its ends, is added to the
tables' km before the comparison, and the report names the stretch and how
much of the row's km came from track rather than from the tables. The routed
km is an independent figure -- OSM's track, not the register -- so the row
still has to agree with the register on the measure the tables cannot give.

Those rules hold anywhere, so they could hide a fault as easily as a gap in
the tables: two stations swapped in a run make the tables double back, and
the rules would measure round the swap as one more unmeasured stretch or
chord, with the row still inside the gate. So the holes the tables really
have are named, with their evidence, and anything else fails:

  * HOLES: the stretches no table measures, Tanah Abang - Manggarai and
    Batutulis - Bogor Paledang, either way round. Each is pinned to the km
    the register implies for it, and every run's routed km over it must be
    within HOLE_SLACK (5%) of that, so a stretch routed the wrong way fails
    even where the row's total would hide it.
  * CHORDS: the readings measured across a station, JAKK - TPK across
    Kampungbandan. A chord between other stations, or across another, fails.

Usage:  python scripts/verify_distances.py
"""
import functools
import json
import pathlib
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass

import networkx as nx

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_gtfs import run_from_record                                  # noqa: E402
from build_shapes import (SHORT, SHORT_GUARD, SHORT_GUARD_KM,           # noqa: E402
                          SHORT_PIN_KM, TABLE_GUARD, TABLE_GUARD_KM, TABLE_SLACK,
                          nearest_table_km, point_pins, table_kms)
from build_shapes import station as end_station                         # noqa: E402
from gapeka.tables import Corridor                                      # noqa: E402
from gapeka.timetables import Run                                       # noqa: E402
from gapeka.topology import JUNCTIONS, build_topology, route_relasi, station  # noqa: E402

D = ROOT / 'data'

# A register row more than GATE from its own km fails the build; one more than
# REPORT is reported. Both are fractions of the register's km.
GATE = 0.10
REPORT = 0.03
# A register row whose runs' routed km is more than ROUTED_GATE from its own km
# fails. Measured before choosing it: 1,809 of the 1,811 rows are within 3%,
# 5502 is +3.1%, and 5505-5506, whose km the register itself prints 3.097 short
# (see test_verify), is +4.2%.
ROUTED_GATE = 0.05
# The register rows with no timetable: the four empty-stock moves round
# Sidotopo, Barang Dinas, which no passenger rides and nobody draws.
UNTIMETABLED = ('R951', 'R952', 'R953', 'R954')
DAY = 86400
# The register prints km to the metre, so a row within half a metre agrees.
EXACT = 0.0005
# The bundle rounds a segment's km to the metre; allow that and a little more.
ROUNDING_KM = 0.002
# The rows with printed times; the others' times are estimated.
PRINTED = ('origin', 'destination', 'stop', 'pass')
# The bundle's keyframe flags (make_bundle.PASS, make_bundle.ESTIMATED): the
# train runs through, and the time is not printed.
PASS = 1
ESTIMATED = 2
PASSES = ('pass', 'untimed_pass')
UNTIMED = ('untimed_pass', 'untimed_stop')
# A run's routed km over a hole in the tables may be this far, as a fraction,
# from the km its HOLES entry pins.
HOLE_SLACK = 0.05


@dataclass(frozen=True)
class Stretch:
    """Part of a run the tables do not measure: from `a` to `b`, both printed
    stations of the run, with the stations it prints between them."""
    a: str
    b: str
    between: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return ' - '.join((self.a, *self.between, self.b))


@dataclass(frozen=True)
class Hole:
    """A stretch no distance table measures, from `a` to `b` either way round,
    whatever the run prints between. `km` is what the register implies for it:
    a row's km less the tables' km over the rest of its runs, which every row
    running only this hole agrees on (test_verify pins that)."""
    a: str
    b: str
    km: float
    why: str

    def joins(self, a: str, b: str) -> bool:
        return {a, b} == {self.a, self.b}


HOLES = (
    Hole('THB', 'MRI', 6.026,
         "page 1877's matrix is titled KPB-DU-THB-MRI but stops at THB, as it "
         "did in 2025, so no table measures Tanah Abang - Manggarai; 351 rows "
         "imply 6.026 km for it (5505-5506, the register's own inconsistency, "
         "2.929)"),
    Hole('BTT', 'BOP', 3.928,
         "Pangrango (KA 265-272) ends at Bogor Paledang, BOP, which no table "
         "prints; all eight of its rows imply 3.928 km from Batutulis"),
)


@dataclass(frozen=True)
class Chord:
    """A reading the tables print straight across `across`, stations it runs
    through without naming, from `a` to `b` either way round."""
    a: str
    b: str
    across: tuple[str, ...]
    why: str

    def joins(self, a: str, b: str) -> bool:
        return {a, b} == {self.a, self.b}


CHORDS = (
    Chord('JAKK', 'TPK', ('KPB',),
          "the inline pair JAKK-TPK 8,115 is measured from Jakarta Kota to "
          "Tanjung Priuk through Kampungbandan, which the pair does not name"),
)


@dataclass(frozen=True)
class Measure:
    """A run measured through the tables.

    `km` is the tables' km over the parts they measure. `pieces` are those
    parts, each the printed stations routed as one relasi. `unmeasured` are the
    stretches the tables do not measure, at either end or between two pieces;
    `passed_over` the stations the tables know that the run was measured across
    by a chord, rather than through, and `chords` the chords themselves, each
    as the stretch of the run it spans.
    """
    km: float
    pieces: tuple[tuple[str, ...], ...]
    unmeasured: tuple[Stretch, ...]
    passed_over: tuple[str, ...]
    chords: tuple[Stretch, ...] = ()


def graph_from(network: dict) -> nx.Graph:
    """The tables' national graph, from network.json as parse_gapeka.py wrote it."""
    corridors = [Corridor(c['name'], tuple((code, km) for code, km in c['stations']),
                          c.get('source', ''))
                 for c in network['corridors']]
    return build_topology(corridors, [tuple(p) for p in network['pairs']], JUNCTIONS)


def _codes(run) -> list[str]:
    """A run's printed codes: from a Run's rows, or a timetables.json record's."""
    if isinstance(run, dict):
        return [row[0] for row in run['rows']]
    return [row.code for row in run.rows]


@functools.lru_cache(maxsize=None)
def _known(graph: nx.Graph) -> frozenset[str]:
    return frozenset(station(node) for node in graph)


@functools.lru_cache(maxsize=None)
def _adjacent(graph: nx.Graph) -> frozenset[tuple[str, str]]:
    """Every two stations one reading of the tables joins, both ways round."""
    out = set()
    for u, v in graph.edges:
        a, b = station(u), station(v)
        if a != b:
            out |= {(a, b), (b, a)}
    return frozenset(out)


@functools.lru_cache(maxsize=None)
def _through(graph: nx.Graph, a: str, b: str) -> tuple[str, ...]:
    """The stations the tables' shortest route from a to b runs through, in
    order, a and b and a split junction's second node left out."""
    out = []
    for node, _ in route_relasi(graph, a, b)[1:-1]:
        code = station(node)
        if code not in (a, b) and (not out or out[-1] != code):
            out.append(code)
    return tuple(out)


def _step(graph: nx.Graph, a: str, b: str, printed: set[str]) -> bool:
    """Whether the tables measure a to b without passing back through a station
    the run prints: one passed through but not printed (Cakung, which some runs
    leave out) is fine."""
    return not set(_through(graph, a, b)) & printed


def measure_run(graph: nx.Graph, codes: list[str]) -> Measure:
    """The tables' distance along a run's printed stations; see the docstring.

    The run's known stations k[0..n] are walked as a shortest path over steps:
    from k[i] to k[i+1] when the tables route between them without doubling
    back (free); to k[j], j > i + 1, when the tables print one direct reading
    from k[i] to k[j] that does not double back either (passing over the
    stations between, one cost each); or, failing both, to k[i+1] as an
    unmeasured stretch (costing more than any passing over). So a station is
    passed over only where that is the only measured way past it, and a
    stretch left unmeasured only where nothing the tables print measures it.
    """
    printed = set(codes)
    known = [c for c in codes if c in _known(graph)]
    if len(known) < 2:
        whole = Stretch(codes[0], codes[-1], tuple(codes[1:-1]))
        return Measure(0.0, (), (whole,), (), ())
    n = len(known)
    gap_cost = n + 1
    # best[j] = (cost, previous i, kind), kind 'step', 'chord' or 'gap'.
    best: list[tuple[int, int, str] | None] = [None] * n
    best[0] = (0, -1, 'start')
    for i in range(n - 1):
        if best[i] is None:
            continue
        cost = best[i][0]
        options = []
        if _step(graph, known[i], known[i + 1], printed):
            options.append((i + 1, cost, 'step'))
        else:
            options.append((i + 1, cost + gap_cost, 'gap'))
        for j in range(i + 2, n):
            if (known[i], known[j]) in _adjacent(graph) and \
                    _through(graph, known[i], known[j]) == ():
                options.append((j, cost + (j - i - 1), 'chord'))
        for j, c, kind in options:
            if best[j] is None or c < best[j][0]:
                best[j] = (c, i, kind)

    steps = []
    j = n - 1
    while j:
        _, i, kind = best[j]
        steps.append((i, j, kind))
        j = i
    steps.reverse()

    pieces, unmeasured, passed_over, chords = [[known[0]]], [], [], []
    for i, j, kind in steps:
        if kind == 'gap':
            unmeasured.append(_stretch(codes, known[i], known[j]))
            pieces.append([known[j]])
            continue
        if kind == 'chord':
            passed_over.extend(known[i + 1:j])
            chords.append(_stretch(codes, known[i], known[j]))
        pieces[-1].append(known[j])
    if codes[0] != known[0]:
        unmeasured.insert(0, _stretch(codes, codes[0], known[0]))
    if codes[-1] != known[-1]:
        unmeasured.append(_stretch(codes, known[-1], codes[-1]))

    km = 0.0
    for piece in pieces:
        if len(piece) > 1:
            km += route_relasi(graph, piece[0], piece[-1], tuple(piece[1:-1]))[-1][1]
    return Measure(round(km, 3), tuple(tuple(p) for p in pieces if len(p) > 1),
                   tuple(unmeasured), tuple(passed_over), tuple(chords))


def _stretch(codes: list[str], a: str, b: str) -> Stretch:
    i, j = codes.index(a), codes.index(b)
    return Stretch(a, b, tuple(codes[i + 1:j]))


def run_distance(graph: nx.Graph, run) -> float:
    """The tables' km along a run's printed stations (a Run, or a
    timetables.json record), over the parts the tables measure."""
    return measure_run(graph, _codes(run)).km


def gate(fractions) -> bool:
    """True when no row is more than GATE from its register km. There is no
    list of rows let off: a row over the gate fails it."""
    return all(abs(f) <= GATE for f in fractions)


@dataclass(frozen=True)
class RowCheck:
    """One register row against its runs. `tables` is the tables' km over
    what they measure, `routed` the track's km over what they do not, and
    `off` the signed disagreement of their sum with the register, as a
    fraction of the register's km: positive when the runs come out longer."""
    no: str
    service: str
    register: float
    tables: float
    routed: float
    unmeasured: tuple[tuple[str, Stretch, float], ...]     # (run, stretch, routed km)
    passed_over: tuple[tuple[str, str], ...]                # (run, station)
    chords: tuple[tuple[str, Stretch, tuple[str, ...]], ...] = ()  # (run, chord, across)

    @property
    def km(self) -> float:
        return round(self.tables + self.routed, 3)

    @property
    def off(self) -> float:
        return (self.km - self.register) / self.register


def check_row(graph: nx.Graph, train: dict, runs: dict, trips: dict) -> RowCheck:
    """A register row's runs measured one after another, and summed.

    `runs` maps run number to Run, `trips` to the bundle's trip, whose
    keyframe km give an unmeasured stretch's length along the routed track.
    """
    tables = routed = 0.0
    unmeasured, passed_over, chords = [], [], []
    known = _known(graph)
    for no in train['runs']:
        codes = _codes(runs[no])
        m = measure_run(graph, codes)
        tables += m.km
        at = {k[3]: k[2] for k in trips[no]['k']}
        for s in m.unmeasured:
            km = round(at[s.b] - at[s.a], 3)
            routed += km
            unmeasured.append((no, s, km))
        passed_over += [(no, code) for code in m.passed_over]
        chords += [(no, s, tuple(c for c in s.between if c in known)) for s in m.chords]
    return RowCheck(train['no'], train['service'], train['km'], round(tables, 3),
                    round(routed, 3), tuple(unmeasured), tuple(passed_over),
                    tuple(chords))


def hole_problems(checks) -> list[str]:
    """Every unmeasured stretch that is not one of HOLES, or whose routed km is
    more than HOLE_SLACK from the km its hole pins, and every chord that is not
    one of CHORDS, across the stations it names."""
    problems = []
    for c in checks:
        for no, s, km in c.unmeasured:
            hole = next((h for h in HOLES if h.joins(s.a, s.b)), None)
            if hole is None:
                problems.append(f'KA {no}: {s.name} is not measured by the tables, and '
                                f'is not a hole they are known to have')
            elif abs(km / hole.km - 1) > HOLE_SLACK:
                problems.append(f'KA {no}: {s.name} routed {km:.3f} km, '
                                f'{km / hole.km - 1:+.1%} from the {hole.km:.3f} its '
                                f'hole pins')
        for no, s, across in c.chords:
            chord = next((ch for ch in CHORDS if ch.joins(s.a, s.b)), None)
            if chord is None or chord.across != across:
                problems.append(f'KA {no}: measured {s.a} - {s.b} straight across '
                                f'{", ".join(across)}, which is not a chord the tables '
                                f'are known to print')
    return problems


def band(off: float, km: float, register: float) -> str:
    """Which of the report's bands a row's disagreement falls in."""
    if abs(km - register) <= EXACT:
        return 'exact'
    a = abs(off)
    return ('under 1%' if a < 0.01 else '1-3%' if a <= REPORT
            else '3-10%' if a <= GATE else 'over 10%')


def printed_time_problems(runs: list[Run], trips: dict) -> list[str]:
    """Every printed time the bundle does not carry exactly, every row whose
    flags are not its kind's, and every run or row it does not carry at all.
    An origin arrives as it departs and a destination departs as it arrives,
    so a missing time is the other one.

    A row's flags are checked on every row, printed or not: a pass flagged a
    stop would brake the train there and put it on the departures board, and
    an untimed row not flagged estimated would show its time as printed."""
    problems = []
    for run in runs:
        trip = trips.get(run.no)
        if trip is None:
            problems.append(f'KA {run.no}: not in the bundle')
            continue
        frames = trip['k']
        if len(frames) != len(run.rows):
            problems.append(f'KA {run.no}: {len(frames)} keyframes for '
                            f'{len(run.rows)} printed rows')
            continue
        for row, frame in zip(run.rows, frames):
            if frame[3] != row.code:
                problems.append(f'KA {run.no}: keyframe {frame[3]} where the '
                                f'timetable prints {row.code}')
                break
            flags = (PASS if row.kind in PASSES else 0) | (ESTIMATED if row.kind in UNTIMED else 0)
            if frame[4] != flags:
                problems.append(f'KA {run.no} at {row.code}: flags {frame[4]}, but a '
                                f'{row.kind} row is flagged {flags}')
            if row.kind not in PRINTED:
                continue
            arr = row.arr if row.arr is not None else row.dep
            dep = row.dep if row.dep is not None else row.arr
            if (frame[0], frame[1]) != (arr, dep):
                problems.append(f'KA {run.no} at {row.code}: bundle '
                                f'{frame[0]}-{frame[1]}, printed {arr}-{dep}')
    extra = set(trips) - {run.no for run in runs}
    problems += [f'KA {no}: in the bundle, not in the timetables' for no in sorted(extra)]
    return problems


def routed_problems(trains: list[dict], trips: dict) -> tuple[list[str], list[tuple]]:
    """(failures, rows): each register row's routed km, its runs' last keyframe
    km summed, against its own km. `rows` is every row's (off, no, service,
    register km, routed km), worst first; a failure, any more than ROUTED_GATE
    off."""
    rows, failures = [], []
    for t in trains:
        missing = [no for no in t['runs'] if no not in trips]
        if missing:
            failures.append(f"{t['no']}: runs {', '.join(missing)} are not in the bundle")
        if not t['runs'] or missing:
            continue
        km = round(sum(trips[no]['k'][-1][2] for no in t['runs']), 3)
        rows.append(((km - t['km']) / t['km'], t['no'], t['service'], t['km'], km))
    rows.sort(key=lambda r: -abs(r[0]))
    failures += [f'{no} {service}: routed {km:.3f} km, register {register:.3f} ({off:+.1%})'
                 for off, no, service, register, km in rows if abs(off) > ROUTED_GATE]
    return failures, rows


def _clock(seconds: int) -> str:
    """A time as the register prints it: hours and minutes of the day."""
    return f'{seconds % DAY // 3600:02d}:{seconds % 3600 // 60:02d}'


def register_time_problems(trains: list[dict], runs: dict) -> list[str]:
    """Every register row whose departure is not its first run's first printed
    time, or whose arrival is not its last run's last, to the minute. The
    register drops the timetables' seconds, and prints times of day."""
    problems = []
    for t in trains:
        if not t['runs']:
            continue
        first, last = runs[t['runs'][0]].rows[0], runs[t['runs'][-1]].rows[-1]
        dep = _clock(first.dep if first.dep is not None else first.arr)
        arr = _clock(last.arr if last.arr is not None else last.dep)
        if (dep, arr) != (t['dep'], t['arr']):
            problems.append(f"{t['no']}: register {t['dep']}-{t['arr']}, its runs "
                            f"{', '.join(t['runs'])} {dep}-{arr}")
    return problems


def coverage_problems(trains: list[dict], runs) -> list[str]:
    """The register and the timetables not covering each other: a row other
    than the four UNTIMETABLED with no run, one of those four with a run, a
    run no row claims, or one two rows claim."""
    problems = []
    empty = tuple(sorted(t['no'] for t in trains if not t['runs']))
    if empty != tuple(sorted(UNTIMETABLED)):
        problems.append(f'register rows with no run: {", ".join(empty) or "none"}; '
                        f'expected {", ".join(UNTIMETABLED)}')
    claims = Counter(no for t in trains for no in t['runs'])
    problems += [f'KA {no}: in {n} register rows' for no, n in sorted(claims.items()) if n > 1]
    problems += [f'KA {no}: in no register row' for no in sorted(set(runs) - set(claims))]
    problems += [f'KA {no}: in the register, not in the timetables'
                 for no in sorted(set(claims) - set(runs))]
    return problems


def repeated_stations(runs: list[Run]) -> list[str]:
    """Every run that prints a station more than once. Review Focus 3: no 2026
    run does, and a run is measured, and its unmeasured stretches found in the
    bundle, by station code, which a repeat would make ambiguous."""
    problems = []
    for run in runs:
        twice = sorted(code for code, n in Counter(row.code for row in run.rows).items()
                       if n > 1)
        if twice:
            problems.append(f'KA {run.no} prints {", ".join(twice)} more than once')
    return problems


def segment_problems(segments: dict, tables: dict, points=None
                     ) -> tuple[list[str], list[str], int]:
    """(failures, reports, tabled): each segment held to the tables' km.

    `segments` is the bundle's {key: {c, d}}, `tables` table_kms()'s. A segment
    whose ends the tables print a km between is held as build_shapes.py held it
    when it routed it: within SHORT_PIN_KM of the km its routing point pins, or
    of the km SHORT allows a known-short pair; otherwise under the detour bound
    and over the short bound, and, more tightly than build_shapes.py, within
    TABLE_SLACK of its table km. One more than TABLE_SLACK off is reported
    whether pinned, allowed or not.
    """
    failures, reports, tabled = [], [], 0
    for key in sorted(segments):
        a, b = key.split('>')
        pair = (end_station(a), end_station(b))
        kms = tables.get(pair)
        if not kms:
            continue
        tabled += 1
        km = segments[key]['d'][-1]
        table = nearest_table_km(km, kms)
        if abs(km / table - 1) > TABLE_SLACK:
            reports.append(f'{key}: {km:.3f} km, tables {table:.3f} ({km / table - 1:+.0%})')
        if km > max(kms) * (1 + TABLE_GUARD) + TABLE_GUARD_KM:
            failures.append(f'{key}: {km:.3f} km, over the detour bound for the '
                            f"tables' {max(kms):.3f}")
            continue
        pins = point_pins(a, b, points)
        if pins:
            for end, pin in pins:
                if pin is None or abs(km - pin) > SHORT_PIN_KM + ROUNDING_KM:
                    failures.append(f'{key}: {km:.3f} km, {end} pins {pin}')
            continue
        allowed = SHORT.get(frozenset(pair))
        if allowed:
            if abs(km - allowed[0]) > SHORT_PIN_KM + ROUNDING_KM:
                failures.append(f'{key}: {km:.3f} km, allowed short at {allowed[0]:.3f}')
            continue
        if km < min(kms) * SHORT_GUARD - SHORT_GUARD_KM:
            failures.append(f'{key}: {km:.3f} km, under the short bound for the '
                            f"tables' {min(kms):.3f}")
        elif abs(km / table - 1) > TABLE_SLACK:
            failures.append(f'{key}: {km:.3f} km, more than {TABLE_SLACK:.0%} from the '
                            f"tables' {table:.3f}, and no pin or allowance says why")
    return failures, reports, tabled


def _load(path: pathlib.Path, rebuild: str):
    if not path.exists():
        raise SystemExit(f'{path} is missing; it is committed - rebuild it with {rebuild}')
    return json.loads(path.read_text(encoding='utf-8'))


def main() -> None:
    network = _load(D / 'gapeka' / 'network.json', 'scripts/parse_gapeka.py')
    records = _load(D / 'gapeka' / 'timetables.json', 'scripts/parse_gapeka.py')['runs']
    trains = _load(D / 'gapeka' / 'trains.json', 'scripts/parse_gapeka.py')['trains']
    bundle = _load(D / 'bundle.json', 'scripts/make_bundle.py')
    graph = graph_from(network)
    runs = [run_from_record(r) for r in records]
    by_no = {run.no: run for run in runs}
    trips = {t['n']: t for t in bundle['trips']}
    failed = []

    # --- printed times ---
    problems = printed_time_problems(runs, trips)
    printed = sum(1 for run in runs for row in run.rows if row.kind in PRINTED)
    print(f'printed times: {printed} rows of {len(runs)} runs against the bundle')
    for p in problems[:30]:
        print(f'  !! {p}')
    if problems:
        failed.append(f'{len(problems)} printed times or flags differ from the bundle')
    else:
        print('  every printed time is in the bundle unchanged, every row flagged as its kind')
    repeats = repeated_stations(runs)
    for p in repeats[:30]:
        print(f'  !! {p}')
    if repeats:
        failed.append(f'{len(repeats)} runs print a station twice')

    # --- the register against the timetables ---
    measured = [t for t in trains if t['runs']]
    untimed = sorted(t['no'] for t in trains if not t['runs'])
    covered = {no for t in measured for no in t['runs']}
    print(f'\nregister: {len(measured)} of {len(trains)} rows measured over '
          f'{len(covered)} runs; no timetable for {", ".join(untimed) or "none"}')
    coverage = coverage_problems(trains, by_no)
    for p in coverage[:30]:
        print(f'  !! {p}')
    if coverage:
        failed.append(f'{len(coverage)} gaps between the register and the timetables')
        raise SystemExit('\nFAILED: ' + '; '.join(failed))
    times = register_time_problems(trains, by_no)
    for p in times[:30]:
        print(f'  !! {p}')
    if times:
        failed.append(f'{len(times)} register rows whose times are not their runs\'')
    else:
        print('  every row departs and arrives when its runs do')

    # --- the register against the routed track ---
    routed_failures, routed_rows = routed_problems(trains, trips)
    print(f'\nregister rows against their runs\' routed km (within {ROUTED_GATE:.0%}), '
          f'the worst:')
    for off, no, service, register, km in routed_rows[:5]:
        flag = '!!' if abs(off) > ROUTED_GATE else '  '
        print(f'  {flag} {no:<16} {service:<28} register {register:9.3f}  '
              f'routed {km:9.3f}  {off:+.1%}')
    for f in routed_failures:
        if 'not in the bundle' in f:
            print(f'  !! {f}')
    if routed_failures:
        failed.append(f'{len(routed_failures)} register rows more than {ROUTED_GATE:.0%} '
                      f'from their routed km')

    # --- the register against the tables ---
    print('\nregister rows against the tables:')
    checks = [check_row(graph, t, by_no, trips) for t in measured]
    bands = Counter(band(c.off, c.km, c.register) for c in checks)
    for name in ('exact', 'under 1%', '1-3%', '3-10%', 'over 10%'):
        print(f'  {name:<10} {bands[name]:>5}')

    print(f'\nrows more than {REPORT:.0%} from their register km '
          f'(tables + routed track over what the tables do not measure):')
    over = sorted((c for c in checks if abs(c.off) > REPORT), key=lambda c: -abs(c.off))
    for c in over:
        flag = '!!' if abs(c.off) > GATE else '  '
        extra = f' + {c.routed:.3f} routed' if c.routed else ''
        print(f'  {flag} {c.no:<16} {c.service:<28} register {c.register:9.3f}  '
              f'tables {c.tables:9.3f}{extra}  {c.off:+.1%}')
    if not over:
        print('  none')
    if not gate(c.off for c in checks):
        failed.append(f'{sum(abs(c.off) > GATE for c in checks)} register rows more '
                      f'than {GATE:.0%} from their km')

    print(f'\nstretches the tables do not measure, by the routed track, against the '
          f'km each hole pins (within {HOLE_SLACK:.0%}):')
    names = {row.code: row.name for run in runs for row in run.rows}
    stretches = defaultdict(list)
    for c in checks:
        for no, s, km in c.unmeasured:
            stretches[(s.name, names[s.a], names[s.b], s.a, s.b)].append(km)
    for (name, a, b, ca, cb), kms in sorted(stretches.items()):
        hole = next((h for h in HOLES if h.joins(ca, cb)), None)
        pin = f'pinned {hole.km:.3f}' if hole else 'NOT A KNOWN HOLE'
        print(f'  {name} ({a} - {b}): {len(kms)} runs, '
              f'{min(kms):.3f}-{max(kms):.3f} km routed, {pin}')
    if not stretches:
        print('  none')

    print('\nstations measured across by a chord the tables print:')
    chords = Counter((s.a, s.b, across) for c in checks for _, s, across in c.chords)
    for (a, b, across), n in sorted(chords.items()):
        print(f'  {a} - {b} across {", ".join(across)}: {n} runs')
    if not chords:
        print('  none')

    holes = hole_problems(checks)
    for p in holes[:30]:
        print(f'  !! {p}')
    if holes:
        failed.append(f'{len(holes)} stretches or chords the tables are not known to '
                      f'leave out')

    # --- the segment library against the tables ---
    tables = table_kms(network['corridors'], network['pairs'])
    seg_failures, seg_reports, tabled = segment_problems(bundle['segments'], tables)
    print(f'\nsegments: {tabled} of {len(bundle["segments"])} have a table km; '
          f'more than {TABLE_SLACK:.0%} off:')
    for r in seg_reports:
        print(f'  {r}')
    if not seg_reports:
        print('  none')
    for f in seg_failures:
        print(f'  !! {f}')
    if seg_failures:
        failed.append(f'{len(seg_failures)} segments disagree with the tables')

    if failed:
        raise SystemExit('\nFAILED: ' + '; '.join(failed))
    print(f'\nall {len(checks)} register rows within {GATE:.0%} through the tables and '
          f'{ROUTED_GATE:.0%} along the track, departing and arriving with their runs; '
          f'every unmeasured stretch a known hole, every printed time in the bundle, '
          f'every tabled segment within its bounds')


if __name__ == '__main__':
    main()
