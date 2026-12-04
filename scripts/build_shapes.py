"""Build the segment library: every consecutive printed station pair, routed once.

GAPEKA 2026 prints every run station by station, passes included, and a pass
is still a point the train runs through. So each pair of consecutive printed
stations is a segment, keyed "A>B" and direction-sensitive, routed once over
the island's OSM rail graph and shared by every run that prints the pair:

  gtfs/segments.txt              segment_id,pt_lat,pt_lon,pt_sequence,dist_traveled
                                 (dist_traveled in km from the segment's start)
  data/gapeka/run_segments.json  {"<run no>": ["A>B", "B>C", ...]}, in printed order

The graph is one for the whole island, from data/osm/java/rail.geojson: way
geometry less the high-speed line, any two nodes closer than STITCH joined, and
each piece of track the rest cannot reach bridged to it at their closest
approach, up to BRIDGE. A
station is snapped to its nearest node, and route_between() takes the shortest
track between two of them. The reverse of a pair is the same track reversed, so
the two directions never disagree. Each segment is simplified with
Ramer-Douglas-Peucker at a tolerance that grows with its length, and its two
station ends always survive, so consecutive segments of a run meet exactly.

Nothing is straightened silently. A pair no track joins, or whose route fails
the detour guard, is drawn straight and named with its gap, and the build then
fails, writing nothing: a straight line is a hole in OSM or a station in the
wrong place, and which one is for a person to decide. The build also prints,
without failing, what needs a look before a segment is trusted: every station
farther than FAR_M from any track, every segment that crosses a bridged hole,
and every segment more than TABLE_SLACK from the distance tables' km.

A train turning round fails the build too: any turn over TURN_LIMIT degrees
inside a segment, or where a run's segments meet, bar the reversals REVERSALS
names. A station whose OSM point would make its trains double back is routed
from the point SNAP gives it instead, its marker left where OSM has it.

Usage:  python scripts/build_shapes.py
"""
import csv, json, math, pathlib, sys, time
from collections import Counter, defaultdict

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

ROOT = pathlib.Path(__file__).resolve().parents[1]
D = ROOT / 'data'
G = ROOT / 'gtfs'

STITCH = 25.0       # metres: join any two nodes this close, on whatever ways
# metres: split a way where two consecutive nodes are farther apart than this,
# taking it for a broken way rather than track. OSM maps long straights with few
# nodes: the island cache has real edges up to 3,631 m (Kandangan-Indro) and
# 3,582 m (Cirebon-Prupuk). At 2,000 m this cut both tracks of five main lines,
# between Cipunegara and Pegadenbaru, Prupuk and Songgom, Telawa and Padas,
# Gubug and Karangjati, and Wadu and Randublatung; the lines stayed connected
# the long way round, so no bridge closed the cut, and a 7 km hop routed 653 km.
MAXJUMP = 5000.0
BRIDGE = 6000.0     # metres: span a hole in the OSM data between components
# Ways left out of the graph, by a part of their name. The Jakarta-Bandung
# high-speed line is standard gauge and carries no train GAPEKA prints, but OSM
# tags it railway=rail like KAI's metre-gauge track and the cache keeps no gauge,
# so near Padalarang STITCH joined the two, 59 m apart, and a route from
# Padalarang to Sukatani could run 9.6 km down the high-speed line.
EXCLUDED = ('Kereta Cepat',)


def hav(a, b):
    p = math.pi / 180
    x = (math.sin((b[0] - a[0]) * p / 2) ** 2
         + math.cos(a[0] * p) * math.cos(b[0] * p) * math.sin((b[1] - a[1]) * p / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(x))


def build_graph(rail_path, label):
    """Rail ways -> connected graph of (lat, lon) nodes.

    Each way's consecutive nodes are joined, bar a jump over MAXJUMP; ways
    whose name contains one of EXCLUDED are left out. Then any two nodes closer
    than STITCH are joined, wherever they are on their ways, not only at way
    ends: OSM often ends one way beside, rather than on, a node of the next.
    Last, each piece the trunk cannot reach is bridged to it at their closest
    approach, up to BRIDGE. Every edge weighs at least its haversine length.
    """
    gj = json.load(open(rail_path, encoding='utf-8'))
    g = nx.Graph()
    excluded = 0
    for f in gj['features']:
        if f['geometry']['type'] != 'LineString':
            continue
        name = (f.get('properties') or {}).get('name') or ''
        if any(part in name for part in EXCLUDED):
            excluded += 1
            continue
        pts = [(round(la, 6), round(lo, 6)) for lo, la in f['geometry']['coordinates']]
        if len(pts) < 2:
            continue
        run = [pts[0]]
        for p in pts[1:]:
            if p == run[-1]:
                continue
            if hav(run[-1], p) > MAXJUMP:
                run = [p]
                continue
            run.append(p)
            a, b = run[-2], run[-1]
            d = hav(a, b)
            if g.has_edge(a, b):
                g[a][b]['weight'] = min(g[a][b]['weight'], d)
            else:
                g.add_edge(a, b, weight=d)

    nodes = list(g.nodes())
    arr = np.array(nodes)
    lat0 = math.radians(float(np.mean(arr[:, 0])))
    plane = lambda a: np.c_[a[:, 0] * 111320.0, a[:, 1] * 111320.0 * math.cos(lat0)]

    added = 0
    tree = cKDTree(plane(arr))
    for i, j in tree.query_pairs(r=STITCH):
        a, b = nodes[i], nodes[j]
        if not g.has_edge(a, b):
            g.add_edge(a, b, weight=max(hav(a, b), 0.1))
            added += 1

    comps = sorted(nx.connected_components(g), key=len, reverse=True)
    print(f'  {label}: {g.number_of_nodes()} nodes, {g.number_of_edges()} edges '
          f'({added} stitched), {len(comps)} components; {excluded} ways left out '
          f'by name ({", ".join(EXCLUDED)})', file=sys.stderr)

    # Attach every island to the trunk at its closest approach. OpenStreetMap maps
    # some lines in disconnected pieces, and without this a trip gives up on the
    # whole station-to-station leg instead of only the unmapped metres. (The two
    # this comment once named, Lamongan-Duduk-Cerme and Kandangan-Indro, were not
    # OSM's holes but MAXJUMP's: long straights it cut.)
    trunk = set(comps[0])
    rest = [set(c) for c in comps[1:]]
    bridged = []
    while rest:
        tnodes = np.array(sorted(trunk))
        ttree = cKDTree(plane(tnodes))
        best = None
        for ci, c in enumerate(rest):
            cn = np.array(sorted(c))
            d, idx = ttree.query(plane(cn), k=1)
            i = int(np.argmin(d))
            if best is None or d[i] < best[0]:
                best = (float(d[i]), ci, tuple(cn[i]), tuple(tnodes[idx[i]]))
        gap, ci, a, b = best
        if gap > BRIDGE:
            break
        # Found on the plane, weighed on the sphere like every other edge: the
        # plane is a little short away from lat0, and a bridge lighter than its
        # haversine length would make route_between's heuristic overestimate.
        g.add_edge(a, b, weight=hav(a, b), bridge=True)
        bridged.append(round(gap))
        trunk |= rest.pop(ci)
    if bridged:
        print(f'  {label}: bridged {len(bridged)} holes, largest {max(bridged)} m',
              file=sys.stderr)
    return g, lat0, plane


def nearest_node(g, p):
    """The graph node nearest `p`, from a k-d tree kept on the graph.

    Routing is called thousands of times over one island graph, so the tree is
    built on first use and cached in `g.graph`; a graph changed after that
    would need the cache dropped.
    """
    cache = g.graph.get('_nearest')
    if cache is None:
        arr = np.array(list(g.nodes()))
        k = math.cos(math.radians(float(np.mean(arr[:, 0]))))
        cache = g.graph['_nearest'] = (arr, k, cKDTree(np.c_[arr[:, 0], arr[:, 1] * k]))
    arr, k, tree = cache
    _, idx = tree.query([p[0], p[1] * k], k=1)
    return tuple(float(x) for x in arr[idx])


def route_between(g, a, b):
    """The shortest track from `a` to `b`, as the (lat, lon) nodes it runs through.

    Neither end has to be a node: each is snapped to the nearest one, so a
    station's OSM coordinate can be routed from directly. Every edge weighs at
    least the haversine distance between its ends, so haversine never
    overestimates what is left, and A* with it as the heuristic finds the path
    Dijkstra would, while searching towards the target rather than in a disc
    around the source -- on a graph the length of the island, the difference
    between routing one pair and searching half of Java for it. Raises
    networkx.NetworkXNoPath where the two ends are on pieces of track that
    bridging did not join.
    """
    return nx.astar_path(g, nearest_node(g, a), nearest_node(g, b),
                         heuristic=hav, weight='weight')


def rdp(pts, eps, lat0, pinned):
    """Simplify, but never drop a pinned point (the station nodes)."""
    if len(pts) < 3:
        return pts

    def perp(p, a, b):
        if a == b:
            return hav(p, a)
        k = math.cos(lat0)
        ax, ay = a[1] * k, a[0]
        bx, by = b[1] * k, b[0]
        px, py = p[1] * k, p[0]
        num = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay))
        den = math.hypot(bx - ax, by - ay)
        return (num / den) * 111320.0 if den else hav(p, a)

    keep = [p in pinned for p in pts]
    keep[0] = keep[-1] = True
    anchors = [i for i, k in enumerate(keep) if k]
    stack = [(anchors[i], anchors[i + 1]) for i in range(len(anchors) - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        dm, im = -1, i
        for k in range(i + 1, j):
            d = perp(pts[k], pts[i], pts[j])
            if d > dm:
                dm, im = d, k
        if dm > eps:
            keep[im] = True
            stack += [(i, im), (im, j)]
    return [p for p, k in zip(pts, keep) if k]


# The detour guard: a route is taken to have gone round some other way, through
# a hole in the track, when it is longer than its bound. With table km the
# bound is the largest km the tables print for the pair, times 1 + TABLE_GUARD,
# plus TABLE_GUARD_KM; without, the straight line between the snapped ends,
# times STRAIGHT_GUARD, plus STRAIGHT_GUARD_KM. A* agreeing with Dijkstra cannot
# see a detour, since the detour is the shortest path: it took this guard to
# catch Cipunegara-Pegadenbaru routed 653 km against the tables' 7.29. On the
# committed caches the worst a trusted route comes to is 1.24 times its table
# km (Jakarta Kota - Kampungbandan) and 0.66 km over it (Brumbung - Tegowanu);
# where the tables are silent, 1.57 times its straight line and 1.92 km over
# it, on the Padalarang mountain line between Cikadongdong and Cisomang.
TABLE_GUARD, TABLE_GUARD_KM = 0.5, 1.0
STRAIGHT_GUARD, STRAIGHT_GUARD_KM = 2.0, 2.0
# The guard's other side: a route shorter than the smallest km the tables print
# for the pair, times SHORT_GUARD, less SHORT_GUARD_KM, is not the line they
# measure either. SHORT names the pairs known to be short, with why; the guard
# applies both ways round. The shortest trusted route comes to 0.76 of its table
# km (Surabaya Kota - Segitigamesigit, 1.117 against 1.460).
SHORT_GUARD, SHORT_GUARD_KM = 0.75, 0.5
SHORT = {
    frozenset(('SDT', 'SBE')):
        "unexplained: 2.366 km against 5.740. Sidotopo agrees with the tables from "
        "Gubeng to 48 m; Benteng's point is a station node and a station building "
        "within 20 m; and the cache has a continuous 'Jalur Kereta Api Surabaya "
        "Gubeng-Benteng' to within 13 m of it. More track could only shorten the "
        "route, so missing spurs cannot explain it. Trains take 10-11 minutes, "
        "which fits the tables' km better than the route's",
    frozenset(('GM', 'KRL')):
        "missing track: Karangtalun is 1,358 m from any track in the cache, so the "
        "segment ends at the nearest node on the Cilacap branch, 1.467 km from "
        "Gumilir against the tables' 3.407",
}
# Reported, not failed: a segment this far, relatively, from its table km.
TABLE_SLACK = 0.25
# Reported, not failed: a station this far from the nearest track.
FAR_M = 300.0
PASSES = ('pass', 'untimed_pass')

# A heading change over TURN_LIMIT degrees within TURN_SPAN metres either side
# of a point is a train turning round. No curve on a running line is that tight,
# so inside a segment, or where a run's two segments meet at a station, it fails
# the build unless REVERSALS names it.
TURN_SPAN, TURN_LIMIT = 40.0, 100.0

# Routing points for stations whose OSM point snaps onto a line their trains do
# not take: a terminal road, the far side of a junction, or the inside of a wye.
# Snapped to the nearest track there, segments double back, a 175-degree turn
# inside Brumbung - Tanggung, and a run that only starts at Brumbung is drawn
# 619 m the wrong way first. Each point is the graph node within SNAP_M of the
# station's OSM point whose segments best fit the distance tables with no turn
# over TURN_LIMIT left in them, nor at a station a run passes. The station's own
# marker stays where OSM has it, in stations.csv; only the routing end moves.
# Distances are routed km, before -> after, against the tables' km.
SNAP_M = 700.0
SNAP = {
    # Brumbung, 607 m north-west, to the junction where the Gundih line comes
    # in. The station point is on the Semarang - Gambringan line, so Gundih
    # trains ran past the junction and back: BBG-TGG 12.856 -> 12.237 (11.612).
    # Through the junction, Tanggung - Brumbung - Alastua is 18.488 km against
    # the tables' 11.612 + 6.856 = 18.468; doubling back it was 19.726.
    # BBG-ATA 6.870 -> 6.251 (5.976 by the chord, 6.856 through the station),
    # BBG-TGW 9.475 -> 10.094 (9.427): the station's own trains lose 0.6 km
    # on one side what they gain on the other.
    'BBG': (-7.021886, 110.517772),
    # Cirebon Prujakan, 185 m north-north-west, onto the line Cirebon - Waruduwur
    # trains run: CNP-WDW 10.940 -> 10.759 (10.615), CNP-CN 1.658 -> 1.475
    # (1.600/1.606), CNP-LWG 7.558 -> 7.741 (7.534). Cirebon - Prujakan -
    # Waruduwur is 12.234 km against 12.215; doubling back it was 12.598.
    'CNP': (-6.717859, 108.557884),
    # Gundih, 226 m south: GD-KSO 10.258 -> 10.032 (9.688), GD-GPK 6.309 ->
    # 6.083 (6.273), GD-GBN 9.974 -> 10.200 (9.915). Goprak - Gundih -
    # Karangsono is 16.115 km against 15.961; doubling back it was 16.567.
    'GD': (-7.220651, 110.900431),
    # Kasugihan, 236 m east: KH-LBG 5.421 -> 5.161 (5.196), KH-MA 1.988 ->
    # 1.729 (1.723/1.966), KH-KKD 7.586 -> 7.845 (7.384). Maos - Kasugihan -
    # Lebeng is 6.890 km against 6.919; doubling back it was 7.409.
    'KH': (-7.617846, 109.123784),
    # Rajawali, 144 m south-south-east. The tables do not print it; 22 runs pass
    # it untimed between Ancol and Kemayoran, which they cannot do turning
    # round, as they did 151 m in and out: RJW-AC 2.408 -> 2.255, RJW-KMO
    # 1.936 -> 1.785, RJW-KPB 1.840 -> 1.992. This is the nearest node with no
    # turn left.
    'RJW': (-6.146325, 106.837196),
    # Surabaya Kota, 556 m east, to the throat where its terminal roads meet
    # the line from Gubeng and Sidotopo to Pasarturi. Its point is at the buffer
    # stops, so 29 runs that pass it - Pandalungan, Jayabaya, Blambangan, at
    # 50 km/h with arrival equal to departure - ran 561 m into the terminus and
    # out, and turned again at the throat: SB-STM 1.674 -> 1.117 (1.460),
    # SB-SGU 3.411 -> 2.852 (3.176), SB-SDT 2.590 -> 2.030 (2.046). The tables
    # fit the terminus better, 0.34 km out in all against 0.68, but no train
    # turns round at a pass, and that Gubeng - Segitigamesigit, 4.636, is
    # Gubeng - Kota 3.176 plus Kota - Segitigamesigit 1.460 is no sign of a
    # reversal: it holds at every station of every corridor, since each prints
    # cumulative km. The 36 runs that start or end here are drawn to the
    # throat, short of the platforms.
    'SB': (-7.243411, 112.747191),
    # Solo Balapan, 605 m east, to the junction of the Solojebres line, the
    # Kadipiro line and the chord between them. The point snapped to a track
    # whose only way east is round that triangle, so Solojebres - Solo Balapan,
    # 116 runs, kinked 122 degrees at its apex: SLO-SK 2.502 -> 1.674 (2.141),
    # SLO-PWS 2.832 -> 3.498 (2.836), SLO-KDO 3.535 -> 3.160 (3.467). The cache
    # has no crossover between the station's tracks, so no point nearer the
    # platforms serves both Purwosari - Solojebres and the 20 Kadipiro -
    # Solojebres runs, half of which pass without stopping. Stopping trains
    # are drawn at the junction, 0.6 km short of the platforms.
    'SLO': (-7.55638, 110.826969),
}

# A run's segments that meet at a station by turning round, because the run
# really does: (before, station, after) -> why. Sidotopo is a yard off the
# Gubeng - Surabaya Kota line, and the Ketandan freight stops there 37 and 77
# minutes on its way between them; the tables put Gubeng - Sidotopo - Kota at
# 3.454 + 2.046 = 5.500 km, the route in and out is 5.436, and the line past
# the yard is 2.852.
REVERSALS = {
    ('SGU', 'SDT', 'SB'): 'the Ketandan freight reverses in Sidotopo yard',
    ('SB', 'SDT', 'SGU'): 'the Ketandan freight reverses in Sidotopo yard',
}


def segment_key(a: str, b: str) -> str:
    """A segment's key, "A>B": from A to B, never the same as B to A."""
    return f'{a}>{b}'


def run_segments(codes: list[str]) -> list[str]:
    """A run's printed station sequence as the keys of its consecutive pairs."""
    return [segment_key(a, b) for a, b in zip(codes, codes[1:])]


def build_segments(sequences) -> dict[str, tuple[str, str]]:
    """Every distinct consecutive pair of the sequences: key -> (a, b), each once."""
    out: dict[str, tuple[str, str]] = {}
    for codes in sequences:
        for a, b in zip(codes, codes[1:]):
            out.setdefault(segment_key(a, b), (a, b))
    return out


def rdp_tolerance(length_km: float) -> float:
    """Metres: 8 for a segment under 20 km, 60 over 300, linear between."""
    if length_km <= 20:
        return 8.0
    if length_km >= 300:
        return 60.0
    return 8.0 + (length_km - 20) * (60.0 - 8.0) / (300 - 20)


def length_m(path) -> float:
    return sum(hav(a, b) for a, b in zip(path, path[1:]))


def table_kms(corridors: list[dict], pairs=()) -> dict[tuple[str, str], list[float]]:
    """(a, b) -> every km the distance tables print between a and b, both ways.

    Every two codes on one corridor are |km_b - km_a| apart along it, adjacent or
    not, and the tables' junction pairs add theirs. A pair can have more than
    one: Alastua - Brumbung is 5.976 km by the chord and 6.856 through the
    station.
    """
    out: dict[tuple[str, str], set[float]] = defaultdict(set)
    for corridor in corridors:
        stations = corridor['stations']
        for i, (a, ka) in enumerate(stations):
            for b, kb in stations[i + 1:]:
                km = round(abs(kb - ka), 3)
                out[(a, b)].add(km)
                out[(b, a)].add(km)
    for a, b, km in pairs:
        out[(a, b)].add(km)
        out[(b, a)].add(km)
    return {k: sorted(v) for k, v in out.items()}


def nearest_table_km(km: float, kms: list[float]) -> float:
    """Of the km the tables print for a pair, the one closest to `km`."""
    return min(kms, key=lambda t: abs(t - km))


def route_segment_reporting(g, where, a, b, kms=None):
    """(the track from station a to b, None) or, failing, (a straight line, why).

    `where` holds each station's (lat, lon), snapped here to its nearest node.
    A pair no track joins, or whose route is longer than the detour guard's
    bound, is printed by key with its gap and given the straight line between
    its snapped ends, so the caller can name it: it is never drawn silently.
    A route far shorter than the tables' km, and not named in SHORT, keeps its
    track but is printed and given a why too. `kms` is what the distance
    tables print for the pair, if anything.
    """
    key = segment_key(a, b)
    na, nb = nearest_node(g, where[a]), nearest_node(g, where[b])
    gap = hav(na, nb)
    try:
        path = route_between(g, where[a], where[b])
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        why = f'no track joins them across a {gap / 1000:.2f} km gap'
        print(f'  !! {key}: {why}; drawn straight')
        return [na, nb], why
    if len(path) < 2:
        why = 'both ends snap to one node of track'
        print(f'  !! {key}: {why}')
        return [na, nb], why
    length = length_m(path)
    if kms:
        bound = (max(kms) * (1 + TABLE_GUARD) + TABLE_GUARD_KM) * 1000
        against = f'the tables\' {"/".join(f"{k:.3f}" for k in kms)} km'
    else:
        bound = gap * STRAIGHT_GUARD + STRAIGHT_GUARD_KM * 1000
        against = f'a {gap / 1000:.2f} km straight line'
    if length > bound:
        why = (f'its track runs {length / 1000:.1f} km against {against}, '
               f'across a {gap / 1000:.2f} km gap')
        print(f'  !! {key}: {why}; drawn straight')
        return [na, nb], why
    short = kms and length < (min(kms) * SHORT_GUARD - SHORT_GUARD_KM) * 1000
    if short and frozenset((a, b)) not in SHORT:
        why = f'its track runs only {length / 1000:.3f} km against {against}'
        print(f'  !! {key}: {why}')
        return path, why
    return path, None


def _heading(p, q) -> float:
    """Radians, of the way from p to q on a local plane."""
    return math.atan2(q[0] - p[0], (q[1] - p[1]) * math.cos(math.radians(p[0])))


def sharp_turns(path, span=TURN_SPAN, limit=TURN_LIMIT) -> list[tuple[float, float]]:
    """(degrees, metres from the start) of every point where `path` turns over `limit`.

    The turn at a point is between its heading from the point `span` metres
    back and its heading to the point `span` metres on, or the path's ends where
    it is shorter, so a reversal over a node, or a kink at a wye's apex with no
    node shared, counts the same.
    """
    at = [0.0]
    for a, b in zip(path, path[1:]):
        at.append(at[-1] + hav(a, b))
    out, j, k = [], 0, 1
    for i in range(1, len(path) - 1):
        while j + 1 < i and at[i] - at[j + 1] >= span:
            j += 1
        k = max(k, i + 1)
        while k < len(path) - 1 and at[k] - at[i] < span:
            k += 1
        turn = _heading(path[i], path[k]) - _heading(path[j], path[i])
        deg = math.degrees(abs((turn + math.pi) % (2 * math.pi) - math.pi))
        if deg > limit:
            out.append((deg, at[i]))
    return out


def joint_turn(into, out, span=TURN_SPAN) -> float:
    """Degrees a run turns where segment `into` ends and segment `out` begins."""
    path = into + out[1:]
    near = length_m(into)
    return max((d for d, m in sharp_turns(path, span, 0.0) if abs(m - near) <= span),
               default=0.0)


def _load(path: pathlib.Path, rebuild: str):
    if not path.exists():
        raise SystemExit(f'{path} is missing; it is committed - rebuild it with {rebuild}')
    if path.suffix == '.csv':
        return list(csv.DictReader(open(path, encoding='utf-8')))
    return json.load(open(path, encoding='utf-8'))


def _both(key, library):
    a, b = key.split('>')
    back = segment_key(b, a)
    return f'{key} and {back}' if back in library else key


def route_library(g, ends, library, tables):
    """Route and simplify every segment of `library` (key -> (a, b)).

    Returns (full, lines, once, failed): each key's routed track and its
    simplified line, the keys actually routed, and (keys, why) for each that
    failed its guard. A pair's reverse is the routed track reversed, never
    routed again, so the two directions cannot disagree.
    """
    full, lines, once, failed = {}, {}, [], []
    for key in sorted(library):
        a, b = library[key]
        back = segment_key(b, a)
        if back in full:            # the same track, the other way
            full[key], lines[key] = full[back][::-1], lines[back][::-1]
            continue
        once.append(key)
        path, why = route_segment_reporting(g, ends, a, b, tables.get((a, b)))
        if why:
            failed.append((_both(key, library), why))
        full[key] = path
        lat0 = math.radians(sum(p[0] for p in path) / len(path))
        lines[key] = rdp(path, rdp_tolerance(length_m(path) / 1000), lat0,
                         pinned={path[0], path[-1]})
    return full, lines, once, failed


def check_keys(sequences: dict, keys: dict) -> None:
    """SystemExit unless each run's keys, end to end, give back its printed stations."""
    for no, codes in sequences.items():
        ks = keys.get(no, [])
        if not ks or [k.split('>')[0] for k in ks] + [ks[-1].split('>')[1]] != codes:
            raise SystemExit(f'run {no}: its segment keys do not give back its stations')


def main() -> None:
    t0 = time.perf_counter()
    runs = _load(D / 'gapeka' / 'timetables.json', 'scripts/parse_gapeka.py')['runs']
    placed = _load(D / 'stations.csv', 'scripts/build_stations.py')
    network = _load(D / 'gapeka' / 'network.json', 'scripts/parse_gapeka.py')
    rail = D / 'osm' / 'java' / 'rail.geojson'
    if not rail.exists():
        raise SystemExit(f'{rail} is missing; it is committed - rebuild it with '
                         'scripts/fetch_osm.py java')
    where = {r['code']: (float(r['lat']), float(r['lon'])) for r in placed}
    sequences = {run['no']: [row[0] for row in run['rows']] for run in runs}
    unplaced = sorted({c for codes in sequences.values() for c in codes} - set(where))
    if unplaced:
        raise SystemExit(f'{len(unplaced)} printed codes have no coordinate in '
                         f'data/stations.csv: {", ".join(unplaced)}')

    g, _, _ = build_graph(rail, 'java')
    t1 = time.perf_counter()
    for code, p in sorted(SNAP.items()):
        if code in where and hav(where[code], p) > SNAP_M:
            raise SystemExit(f'SNAP puts {code} {hav(where[code], p):.0f} m from its OSM '
                             f'point, over {SNAP_M:.0f}: has OSM moved it?')
    ends = {**where, **SNAP}
    print(f'inputs read and island graph built in {t1 - t0:.1f} s')

    keys = {no: run_segments(codes) for no, codes in sequences.items()}
    library = build_segments(sequences.values())
    tables = table_kms(network['corridors'], network.get('pairs', ()))
    users = Counter(k for ks in keys.values() for k in ks)

    full, lines, once, failed = route_library(g, ends, library, tables)
    check_keys(sequences, keys)
    t2 = time.perf_counter()

    print('\nstations farther than {:.0f} m from any track:'.format(FAR_M))
    far = sorted((hav(where[c], nearest_node(g, where[c])), c)
                 for c in {c for codes in sequences.values() for c in codes})
    far = [(m, c) for m, c in far if m > FAR_M]
    for m, c in reversed(far):
        print(f'  {c}: {m:.0f} m; its segments start and end at the track nearest it')
    if not far:
        print('  none')

    print('\nsegments crossing a bridged hole in the track:')
    crossing = 0
    for key in once:
        path = full[key]
        holes = [g[u][v]['weight'] for u, v in zip(path, path[1:])
                 if g.has_edge(u, v) and g[u][v].get('bridge')]
        if holes:
            crossing += 1
            print(f'  {_both(key, library)}: {len(holes)} bridged, '
                  f'{" + ".join(f"{m:.0f}" for m in holes)} m of {length_m(path) / 1000:.2f} km')
    if not crossing:
        print('  none')

    print(f'\nsegments more than {TABLE_SLACK:.0%} from the distance tables:')
    tabled = off = 0
    for key in once:
        kms = tables.get(library[key])
        if not kms:
            continue
        tabled += 1
        km = length_m(full[key]) / 1000
        table = nearest_table_km(km, kms)
        if abs(km / table - 1) > TABLE_SLACK:
            off += 1
            print(f'  {_both(key, library)}: routed {km:.3f} km, tables {table:.3f} km '
                  f'({km / table - 1:+.0%}); {users[key]} runs')
        if frozenset(library[key]) in SHORT:
            print(f'      allowed short: {SHORT[frozenset(library[key])]}')
    if not off:
        print('  none')
    print(f'  ({tabled} of {len(once)} track segments have a table km)')

    print(f'\nrouting points moved off their OSM station point (SNAP):')
    for code, p in sorted(SNAP.items()):
        print(f'  {code}: {hav(where[code], p):.0f} m')

    print(f'\nturns over {TURN_LIMIT:.0f} degrees within {TURN_SPAN:.0f} m:')
    turned = []
    for key in once:
        for deg, m in sharp_turns(full[key])[:1]:
            turned.append(f'{_both(key, library)}: {deg:.0f} degrees, {m:.0f} m in')
    joints = Counter()
    for run in runs:
        codes = sequences[run['no']]
        for i in range(1, len(codes) - 1):
            joints[tuple(codes[i - 1:i + 2])] += 1
    for (a, s, b), n in sorted(joints.items()):
        deg = joint_turn(full[segment_key(a, s)], full[segment_key(s, b)])
        if deg > TURN_LIMIT:
            if (a, s, b) in REVERSALS:
                print(f'  {a}-{s}-{b}: {deg:.0f} degrees at {s}, {n} runs; kept: '
                      f'{REVERSALS[(a, s, b)]}')
            else:
                turned.append(f'{a}-{s}-{b}: {deg:.0f} degrees at {s}, {n} runs')
    for t in turned:
        print(f'  !! {t}')
    if not turned:
        print('  none but the reversals named in REVERSALS')

    if failed or turned:
        raise SystemExit(f'\n{len(failed) + len(turned)} segments or joints have no route '
                         'to trust, and nothing was written:\n'
                         + '\n'.join([f'  {k}: {why}' for k, why in failed]
                                      + [f'  {t}' for t in turned]))

    points = 0
    with open(G / 'segments.txt', 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(['segment_id', 'pt_lat', 'pt_lon', 'pt_sequence', 'dist_traveled'])
        for key in sorted(lines):
            line, dist = lines[key], 0.0
            for i, p in enumerate(line):
                if i:
                    dist += hav(line[i - 1], p)
                w.writerow([key, f'{p[0]:.6f}', f'{p[1]:.6f}', i + 1, f'{dist / 1000:.3f}'])
            points += len(line)
    with open(D / 'gapeka' / 'run_segments.json', 'w', newline='\n', encoding='utf-8') as fh:
        fh.write('{\n' + ',\n'.join(f'{json.dumps(no)}:{json.dumps(ks, separators=(",", ":"))}'
                                    for no, ks in keys.items()) + '\n}\n')

    total = sum(length_m(lines[k]) for k in lines) / 1000
    track = sum(length_m(lines[k]) for k in once) / 1000
    size = (G / 'segments.txt').stat().st_size
    print(f'\n{len(lines)} segments ({len(once)} stretches of track, the rest their reverse), '
          f'{points} points, {total:.1f} km ({track:.1f} km one way)')
    print(f'routed in {t2 - t1:.1f} s, {time.perf_counter() - t0:.1f} s in all')
    print(f'gtfs/segments.txt {size / 1e6:.2f} MB; data/gapeka/run_segments.json, '
          f'{len(keys)} runs')
    print('every segment routed along real track')


if __name__ == '__main__':
    main()
