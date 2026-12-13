"""Build the segment library: every consecutive printed station pair, routed once.

GAPEKA 2026 prints every run station by station, passes included, and a pass
is still a point the train runs through. So each pair of consecutive printed
stations is a segment, keyed "A>B" and direction-sensitive, routed once over
the island's OSM rail graph and shared by every run that prints the pair:

  gtfs/segments.txt              segment_id,pt_lat,pt_lon,pt_sequence,dist_traveled
                                 (dist_traveled in km from the segment's start)
  data/gapeka/run_segments.json  {"<run no>": ["A>B", "B>C", ...]}, in printed order

The graph is one for the whole island, from data/osm/java/rail.geojson and the
few yard and siding ways sidings.geojson adds where a gap needs them: way
geometry less every railway GAPEKA prints no train on (excluded_ways(): the
high-speed line, light rail and narrow gauge), any two nodes closer than STITCH
joined, and each piece of track the rest cannot reach bridged to it at their
closest approach, up to BRIDGE. Each routing end -- a station's marker, or one
of the named routing points in POINTS -- is snapped to its nearest node, and
route_between() takes the shortest track between two of them. The reverse of a pair is the same track reversed, so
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
names. A station whose trains take different track by line, or whose OSM point
would make them double back, has named routing points in POINTS, each taking
the calls its rule names. A segment's key names the point at each end that has
one, "KDO>SLO@platforms", and the station's marker stays where OSM has it.

Usage:  python scripts/build_shapes.py
"""
import csv, json, math, pathlib, sys, time
from collections import Counter, defaultdict
from typing import NamedTuple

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
# Ways left out of the graph: every railway GAPEKA prints no train on, which
# STITCH would otherwise join to KAI's wherever they come within 25 m. By tag,
# light rail (LRT Jabodebek, LRT Jakarta, Kalayang, the Soekarno-Hatta airport
# skytrain) and narrow gauge (sugar-mill lori lines, Kereta Wisata Ancol). By
# a part of the name, whatever the tag: the Jakarta-Bandung high-speed line is
# standard gauge, but OSM tags it railway=rail like KAI's metre-gauge track and
# the cache keeps no gauge, so near Padalarang STITCH joined the two, 59 m
# apart, and a route from Padalarang to Sukatani could run 9.6 km down it. The
# light-rail names are there too, should OSM ever retag one rail. And a way
# sharing two or more nodes with ways left out is a piece of their track, not a
# crossing of it: the cache has three, unnamed, two at Halim and one near
# Karawang, which alone was the high-speed line's last piece in the graph.
EXCLUDED_RAILWAY = ('light_rail', 'narrow_gauge')
EXCLUDED = ('Kereta Cepat', 'LRT', 'Kalayang')


def excluded_ways(features) -> dict:
    """{way id: why it is left out} for each LineString feature build_graph() skips."""
    lines = [f for f in features if f['geometry']['type'] == 'LineString']
    out, nodes = {}, set()
    for i, f in enumerate(lines):
        tags = f.get('properties') or {}
        name = tags.get('name') or ''
        if tags.get('railway') in EXCLUDED_RAILWAY:
            out[tags.get('id', i)] = f"railway={tags['railway']}"
        elif any(part in name for part in EXCLUDED):
            out[tags.get('id', i)] = f'named {name}'
        else:
            continue
        nodes |= {(round(la, 6), round(lo, 6)) for lo, la in f['geometry']['coordinates']}
    for i, f in enumerate(lines):
        tags = f.get('properties') or {}
        if tags.get('id', i) in out:
            continue
        shared = {(round(la, 6), round(lo, 6)) for lo, la in f['geometry']['coordinates']} & nodes
        if len(shared) >= 2:
            out[tags.get('id', i)] = 'on track left out'
    return out


def hav(a, b):
    p = math.pi / 180
    x = (math.sin((b[0] - a[0]) * p / 2) ** 2
         + math.cos(a[0] * p) * math.cos(b[0] * p) * math.sin((b[1] - a[1]) * p / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(x))


def island_ways(d: pathlib.Path) -> list[pathlib.Path]:
    """The committed OSM caches the island graph is built from: the rail ways,
    then the yard and siding ways fetch_osm.py takes only where a gap needs them
    (SIDING_AREAS: Solo Balapan's crossovers, the line to Karangtalun). Both
    build_stations.py and this script route over the same track."""
    paths = [d / 'osm' / 'java' / 'rail.geojson', d / 'osm' / 'java' / 'sidings.geojson']
    for path in paths:
        if not path.exists():
            raise SystemExit(f'{path} is missing; it is committed - rebuild it with '
                             'scripts/fetch_osm.py java')
    return paths


def build_graph(rail_path, label):
    """Rail ways -> connected graph of (lat, lon) nodes.

    `rail_path` is one GeoJSON file or a list of them, read as one set of ways.

    Each way's consecutive nodes are joined, bar a jump over MAXJUMP; the ways
    excluded_ways() names are left out. Then any two nodes closer
    than STITCH are joined, wherever they are on their ways, not only at way
    ends: OSM often ends one way beside, rather than on, a node of the next.
    Last, each piece the trunk cannot reach is bridged to it at their closest
    approach, up to BRIDGE. Every edge weighs at least its haversine length.
    """
    paths = rail_path if isinstance(rail_path, (list, tuple)) else [rail_path]
    gj = {'features': [f for path in paths
                       for f in json.load(open(path, encoding='utf-8'))['features']]}
    g = nx.Graph()
    left_out = excluded_ways(gj['features'])
    lines = [f for f in gj['features'] if f['geometry']['type'] == 'LineString']
    for i, f in enumerate(lines):
        if (f.get('properties') or {}).get('id', i) in left_out:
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
    why = Counter(w if w.startswith(('railway=', 'on ')) else 'by name'
                  for w in left_out.values())
    print(f'  {label}: {g.number_of_nodes()} nodes, {g.number_of_edges()} edges '
          f'({added} stitched), {len(comps)} components; {len(left_out)} ways left out: '
          + ', '.join(f'{n} {w}' for w, n in sorted(why.items())), file=sys.stderr)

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
# km (Jakarta Kota - Kampungbandan) and 0.63 km over it (Brumbung's Gundih
# junction - Tanggung);
# where the tables are silent, 1.57 times its straight line and 1.92 km over
# it, on the Padalarang mountain line between Cikadongdong and Cisomang.
TABLE_GUARD, TABLE_GUARD_KM = 0.5, 1.0
STRAIGHT_GUARD, STRAIGHT_GUARD_KM = 2.0, 2.0
# The guard's other side: a route shorter than the smallest km the tables print
# for the pair, times SHORT_GUARD, less SHORT_GUARD_KM, is not the line they
# measure either. The proportional term does the work: at 0.75 and 0.5 km, as
# this once was, the half kilometre left any pair under 0.67 km with no lower
# bound at all (Jakarta Gudang - Kampungbandan prints 0.644). A segment with a
# routing point at either end is held to the km its point pins instead (see
# Point), since several points sit short of their station on purpose. Of the
# trusted routes the guard does hold, the tightest is Angke - Duri, 1.064 km
# against 1.225, 223 m above its bound.
SHORT_GUARD, SHORT_GUARD_KM = 0.85, 0.2
# The pairs known to be short, both ways round: (km, why). Each is held to the
# km it routes now, within SHORT_PIN_KM, so a change to its track or its
# stations fails the build rather than pass under the allowance unseen.
SHORT_PIN_KM = 0.2
SHORT = {
    frozenset(('SDT', 'SBE')): (
        2.366,
        "unexplained: 2.366 km against 5.740. Sidotopo agrees with the tables from "
        "Gubeng to 48 m; Benteng's point is a station node and a station building "
        "within 20 m; and the cache has a continuous 'Jalur Kereta Api Surabaya "
        "Gubeng-Benteng' to within 13 m of it. More track could only shorten the "
        "route, so missing spurs cannot explain it. Trains take 10-11 minutes, "
        "which fits the tables' km better than the route's"),
}
# Reported, not failed: a segment this far, relatively, from its table km.
TABLE_SLACK = 0.25
# Reported, not failed: a station this far from the nearest track.
FAR_M = 300.0

# A heading change over TURN_LIMIT degrees within TURN_SPAN metres either side
# of a point is a train turning round. No curve on a running line is that tight,
# so inside a segment, or where a run's two segments meet at a station, it fails
# the build unless REVERSALS names it.
TURN_SPAN, TURN_LIMIT = 40.0, 100.0

# Routing points. A segment runs from where its first station's trains route
# from to where its second's route to, and for most stations that is the track
# nearest OSM's point, the station's marker in stations.csv. A few stations need
# more: where trains of different lines really take different track through a
# junction, or where the marker's track would make a train double back, the
# station has named routing points, each with the calls it serves. A call is a
# run's row at the station, described as (before, how, after): the stations
# printed either side, None at a run's start or end, and how the run calls -
# 'start', 'end', 'stop' or 'pass', timed or not. '*' matches anything. Every
# call at such a station must match exactly one of its points, or the build
# fails, so a new pattern of service is decided by a person, not by a default.
# A segment's key names the point at each end, "KDO>SLO@platforms", and a run's
# two segments at a station name the same point, so they meet. The marker
# itself never moves: `at` None routes from it, as any other station does.
# Distances are routed km, before -> after this table replaced one point per
# station, with the tables' km in brackets.
#
# Each point's `km` pins its segments: the km each routes to each neighbour,
# held within SHORT_PIN_KM as SHORT holds its pairs, both ways round. A segment
# with a point at either end is held to its pin instead of the short guard.
# Several points sit short of their station on purpose, towards a neighbour,
# where the tables measure to the station itself: Solo Balapan's junction is
# 605 m east, and its segment to Solojebres routes 1.674 km against the tables'
# 2.141, 54 m above the guard's bound; Surabaya Kota's throat routes 1.117 km to
# Segitigamesigit against 1.460, 76 m above. A routine re-noding in OSM could
# cross margins that thin, while a pin fails only on a change worth a look, and
# fails on one in either direction. A segment at a point with no pin for its
# neighbour fails the build.
SNAP_M = 700.0      # metres: no routing point farther than this from its marker


def far_points(where: dict, ends: dict) -> list[str]:
    """Why each routing point farther than SNAP_M from its station's marker
    fails the build: `where` holds the markers, `ends` every routing end."""
    return [f'routing point {end} is {hav(where[station(end)], p):.0f} m from its marker, '
            f'over {SNAP_M:.0f}: has OSM moved the station?'
            for end, p in sorted(ends.items())
            if '@' in end and hav(where[station(end)], p) > SNAP_M]


class Point(NamedTuple):
    at: tuple[float, float] | None      # None: the station's own marker
    calls: tuple[tuple, ...]            # (before, how, after) patterns
    why: str
    km: dict[str, float] | None = None  # neighbour's code -> routed km of the segment


POINTS: dict[str, dict[str, Point]] = {
    # Solo Balapan. The cache maps the station as two pairs of tracks with no
    # crossover between them: the north pair is the Gundih line's, which leaves
    # east only onto the Kadipiro line, and the south pair is the Kertosono
    # line's, which runs east through the junction where the Solojebres line,
    # the Kadipiro line and the chord between them ("Jalur Segitiga Pembalik
    # Solo Balapan", the station's turning triangle) meet. Both pairs reach
    # Purwosari.
    'SLO': {
        'main': Point(
            (-7.55687, 110.820774),
            (('PWS', '*', 'SK'), ('SK', '*', 'PWS')),
            "the Purwosari - Solojebres main line, 83 m from the marker on the south "
            "pair: SLO-PWS 3.498 -> 2.805 (2.836), SLO-SK 1.674 -> 2.366 (2.141), "
            "no turn",
            {'PWS': 2.805, 'SK': 2.366}),
        'platforms': Point(
            # On the north pair, the node the marker snapped to before the yard
            # track came into the graph; the marker's nearest node is now a siding.
            (-7.556461, 110.82096),
            (('*', 'end', None), (None, 'start', '*'),
             ('KDO', 'stop', 'SK'), ('SK', 'stop', 'KDO')),
            "every run that starts or ends here, from either side, runs in to the "
            "platforms on the north pair, whose track reaches both Kadipiro and "
            "Purwosari with no turn: SLO-KDO 3.160 -> 3.535 (3.467), not over the "
            "triangle, and SLO-PWS 3.498 -> 2.832 (2.836). One point serves both "
            "sides because a set often goes on from one to the other within "
            "minutes: Pandawa 280 arrives from Kadipiro at 07:37 and leaves for "
            "Purwosari as 279 at 07:45, running straight through, not turning round. "
            "The Bandara SMO runs that stop 5 minutes between Kadipiro and Solojebres "
            "run in here too and change ends (REVERSALS): the crossovers from the "
            "north pair towards Solojebres are yard track, in sidings.geojson, and "
            "with them SLO-SK runs 2.354 (2.141) with no second turn",
            {'KDO': 3.535, 'PWS': 2.832, 'SK': 2.354}),
        'junction': Point(
            (-7.55638, 110.826969),
            (('KDO', 'pass', 'SK'), ('SK', 'pass', 'KDO')),
            "the junction 605 m east, where the Kadipiro - Solojebres runs that pass "
            "take the triangle's chord: SLO-KDO 3.160 (3.467), 221 m of it on the "
            "triangle, SLO-SK 1.674 (2.141)",
            {'KDO': 3.160, 'SK': 1.674}),
    },
    # Brumbung. The marker is on the Semarang - Gambringan line; the Gundih
    # line leaves it at a junction 607 m north-west, back towards the
    # south-east, so a Gundih train routed to the marker ran past the junction
    # and back, 175 degrees. The tables print Alastua - Brumbung both ways:
    # 6.856 on the Gambringan corridor, 5.976 by the chord on the Gundih one.
    'BBG': {
        'gambringan': Point(
            None,
            (('ATA', '*', 'TGW'), ('TGW', '*', 'ATA'),
             ('ATA', 'end', None), (None, 'start', 'ATA')),
            "the Gambringan corridor, through the station: BBG-ATA 6.251 -> 6.870 "
            "(6.856), BBG-TGW 10.094 -> 9.475 (9.427). Bungpriuk Cargo starts and "
            "ends here from Alastua, at the station",
            {'ATA': 6.870, 'TGW': 9.475}),
        'gundih': Point(
            (-7.021886, 110.517772),
            (('TGG', '*', '*'), ('*', '*', 'TGG')),
            "the junction where the Gundih line comes in: BBG-TGG 12.237 (11.612), "
            "BBG-ATA 6.251 (5.976), unchanged. Tanggung - Brumbung - Alastua routes "
            "18.488 km against 17.588 on the Gundih trains' own corridor (Alastua "
            "156.966, Tanggung 174.554), 0.900 km or 5.1% long. That is the length "
            "of the two segments, not a detour at the joint: the joint is 0 m off "
            "the direct Tanggung - Alastua route and turns 5 degrees. (An earlier "
            "note set 18.468 against it, adding 11.612 from this corridor to 6.856 "
            "from the carried-forward Gambringan one: two corridors' km)",
            {'ATA': 6.251, 'TGG': 12.237}),
    },
    # Cirebon Prujakan. The marker is on the Cirebon - Kroya line; the
    # Semarang - Cirebon line runs beside it, east of it, and parts from it
    # south of the station. One point on the Kroya way made Waruduwur trains
    # cross to the Semarang way by STITCH edges, 90 degrees within 40 m, and
    # WDW>CNP turned 107 degrees over 100 m.
    'CNP': {
        'kroya': Point(
            None,
            (('LWG', '*', '*'), ('*', '*', 'LWG')),
            "the Cirebon - Kroya line: CNP-CN 1.475 -> 1.658 (1.600/1.606), CNP-LWG "
            "7.741 -> 7.558 (7.534), no turn",
            {'CN': 1.658, 'LWG': 7.558}),
        'semarang': Point(
            (-6.718846, 108.558429),
            (('WDW', '*', '*'), ('*', '*', 'WDW')),
            "a node of the Semarang - Cirebon way (826027796), 64 m from the marker: "
            "CNP-CN 1.475 -> 1.591 (1.600/1.606), CNP-WDW 10.759 -> 10.603 (10.615), "
            "a 0-degree joint",
            {'CN': 1.591, 'WDW': 10.603}),
    },
    # Gundih, 226 m south. Goprak - Gundih - Karangsono is 16.115 km against
    # 15.961; doubling back it was 16.567.
    'GD': {
        'main': Point(
            (-7.220651, 110.900431), (('*', '*', '*'),),
            "GD-KSO 10.032 (9.688), GD-GPK 6.083 (6.273), GD-GBN 10.200 (9.915)",
            {'GBN': 10.200, 'GPK': 6.083, 'KSO': 10.032}),
    },
    # Kasugihan. The tables print Maos - Kasugihan both ways: 1.723 on the main
    # line, 1.966 on the Cilacap branch.
    'KH': {
        'main': Point(
            (-7.617846, 109.123784),
            (('LBG', '*', '*'), ('*', '*', 'LBG')),
            "the main line, 236 m east: KH-MA 1.729 (1.723), KH-LBG 5.161 (5.196), "
            "unchanged. From the marker, Lebeng runs doubled back, 180 degrees",
            {'LBG': 5.161, 'MA': 1.729}),
        'cilacap': Point(
            None,
            (('KKD', '*', '*'), ('*', '*', 'KKD')),
            "the Cilacap branch, at the marker: KH-MA 1.729 -> 1.988 (1.966), "
            "KH-KKD 7.845 -> 7.586 (7.384)",
            {'KKD': 7.586, 'MA': 1.988}),
    },
    # Rajawali, 144 m south-south-east. The tables do not print it; 22 runs pass
    # it untimed between Ancol and Kemayoran, which they cannot do turning
    # round, as they did 151 m in and out from the marker.
    'RJW': {
        'main': Point(
            (-6.146325, 106.837196), (('*', '*', '*'),),
            "RJW-AC 2.255, RJW-KMO 1.785, RJW-KPB 1.992; the nearest node with no "
            "turn left",
            {'AC': 2.255, 'KMO': 1.785, 'KPB': 1.992}),
    },
    # Surabaya Kota. Its marker is at the buffer stops of a terminus; the line
    # from Gubeng and Sidotopo to Pasarturi passes its throat, 556 m east.
    'SB': {
        'terminus': Point(
            None,
            (('SGU', 'end', None), (None, 'start', 'SGU')),
            "the 36 runs that start or end here run in to the platforms: SB-SGU "
            "2.852 -> 3.411 (3.176)",
            {'SGU': 3.411}),
        'throat': Point(
            (-7.243411, 112.747191),
            (('*', 'pass', '*'),),
            "the 29 runs that pass - Pandalungan, Jayabaya, Blambangan, at 50 km/h "
            "with arrival equal to departure - stay on the through line, OSM's "
            "'Shortcut Surabaya Gubeng-Surabaya Pasarturi', which bypasses the "
            "terminus, so they do not reverse: SB-STM 1.117 (1.460), SB-SGU 2.852 "
            "(3.176), SB-SDT 2.030 (2.046), unchanged",
            {'SDT': 2.030, 'SGU': 2.852, 'STM': 1.117}),
    },
}

HOW = {'origin': 'start', 'destination': 'end', 'stop': 'stop', 'untimed_stop': 'stop',
       'pass': 'pass', 'untimed_pass': 'pass'}


def row_calls(rows) -> list[tuple]:
    """Each row's call, (before, how, after): its neighbours' codes, None at an end."""
    codes = [r[0] for r in rows]
    return [(codes[i - 1] if i else None, HOW[r[5]], codes[i + 1] if i + 1 < len(rows) else None)
            for i, r in enumerate(rows)]


def routing_point(code: str, call: tuple, points=None) -> str | None:
    """The name of the routing point `code`'s call routes to, or None if the
    station has none. ValueError unless exactly one of its points takes the call."""
    points = POINTS if points is None else points
    if code not in points:
        return None
    hit = [name for name, p in points[code].items()
           if any(all(w == '*' or w == c for w, c in zip(pat, call)) for pat in p.calls)]
    if len(hit) != 1:
        raise ValueError(f'{code}: call {call} matches {"no" if not hit else " and ".join(hit)} '
                         f'routing point{"s" if len(hit) > 1 else ""}')
    return hit[0]


def run_ends(rows, points=None) -> list[str]:
    """Each row's routing end: its code, or "CODE@point" where the station has points."""
    out = []
    for r, call in zip(rows, row_calls(rows)):
        name = routing_point(r[0], call, points)
        out.append(r[0] if name is None else f'{r[0]}@{name}')
    return out


def station(end: str) -> str:
    """The station code of a routing end, "SLO@platforms" -> "SLO"."""
    return end.split('@')[0]


def key_stations(keys: list[str]) -> list[str]:
    """The printed stations a run's segment keys run through, point names dropped."""
    if not keys:
        return []
    ends = [k.split('>')[0] for k in keys] + [keys[-1].split('>')[1]]
    return [station(e) for e in ends]


def point_coords(where: dict, points=None) -> dict:
    """Every routing end's (lat, lon): each station's marker, and each named point."""
    points = POINTS if points is None else points
    out = dict(where)
    for code, named in points.items():
        for name, p in named.items():
            out[f'{code}@{name}'] = p.at if p.at is not None else where[code]
    return out


# A run's segments that meet at a station by turning round, because the run
# really does: (before, station, after) -> (minutes, why). A train turns round
# only where it stops, and only given time to change ends, so a reversal is
# kept only at a timed stop whose printed dwell is at least `minutes`; a run
# that passes, or stops untimed or briefer, turning there fails the build.
# Sidotopo is a yard off the Gubeng - Surabaya Kota line, and the Ketandan
# freight stops there 37 and 77 minutes on its way between them; the tables
# put Gubeng - Sidotopo - Kota at 3.454 + 2.046 = 5.500 km, the route in and
# out is 5.436, and the line past the yard is 2.852. A locomotive running
# round its train takes a good part of half an hour.
REVERSALS = {
    ('SGU', 'SDT', 'SB'): (30, 'the Ketandan freight reverses in Sidotopo yard'),
    ('SB', 'SDT', 'SGU'): (30, 'the Ketandan freight reverses in Sidotopo yard'),
    ('KDO', 'SLO', 'SK'): (5, 'the Bandara SMO sets change ends at Solo Balapan'),
    ('SK', 'SLO', 'KDO'): (5, 'the Bandara SMO sets change ends at Solo Balapan'),
}


def reversal_kept(codes: tuple[str, str, str], row) -> str | None:
    """Why the run turning round at `row`, between codes[0] and codes[2], is
    real, or None: REVERSALS must name the three stations, and the row must be
    a timed stop printed with a dwell of at least the minutes it states."""
    if codes not in REVERSALS:
        return None
    minutes, why = REVERSALS[codes]
    arr, dep, kind = row[3], row[4], row[5]
    if kind != 'stop' or arr is None or dep is None or dep - arr < minutes * 60:
        return None
    return why


def segment_key(a: str, b: str) -> str:
    """A segment's key, "A>B": from A to B, never the same as B to A. Either end
    may be a routing point, "KDO>SLO@platforms"."""
    return f'{a}>{b}'


def run_segments(codes: list[str]) -> list[str]:
    """A run's routing ends (run_ends()) as the keys of its consecutive pairs."""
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


def point_pins(a: str, b: str, points=None) -> list[tuple[str, float | None]]:
    """(end, km) for each end of segment a>b that is a routing point: the km
    the point pins for the other end's station, or None if it pins none."""
    points = POINTS if points is None else points
    out = []
    for end, other in ((a, b), (b, a)):
        if '@' in end:
            code, name = end.split('@')
            out.append((end, (points[code][name].km or {}).get(station(other))))
    return out


def route_segment_reporting(g, where, a, b, kms=None, points=None):
    """(the track from station a to b, None) or, failing, (a straight line, why).

    `where` holds each routing end's (lat, lon), snapped here to its nearest
    node; `a` and `b` are routing ends, "SLO@platforms" or a bare code.
    A pair no track joins, or whose route is longer than the detour guard's
    bound, is printed by key with its gap and given the straight line between
    its snapped ends, so the caller can name it: it is never drawn silently.
    A route far shorter than the tables' km, and not named in SHORT, keeps its
    track but is printed and given a why too, as is a pair SHORT names that
    routes more than SHORT_PIN_KM from the km it allows. A segment with a
    routing point at either end is held instead to the km the point pins
    (point_pins()), within SHORT_PIN_KM, and fails if the point pins none.
    `kms` is what the distance tables print for the pair, if anything;
    `points` is POINTS, or a stand-in for a test.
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
    pins = point_pins(a, b, points)
    for end, km in pins:
        if km is None:
            why = (f'{end} has no km pinned for {station(b if end == a else a)}: route it, '
                   f'and give the point its km')
            print(f'  !! {key}: {why}')
            return path, why
        if abs(length / 1000 - km) > SHORT_PIN_KM:
            why = (f'pinned at {km:.3f} km by {end}, its track now runs '
                   f'{length / 1000:.3f} km: look again')
            print(f'  !! {key}: {why}')
            return path, why
    if pins:
        return path, None
    allowed = SHORT.get(frozenset((station(a), station(b))))
    if allowed:
        if abs(length / 1000 - allowed[0]) > SHORT_PIN_KM:
            why = (f'allowed short at {allowed[0]:.3f} km, its track now runs '
                   f'{length / 1000:.3f} km: look again')
            print(f'  !! {key}: {why}')
            return path, why
        return path, None
    if kms and length < (min(kms) * SHORT_GUARD - SHORT_GUARD_KM) * 1000:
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


def route_library(g, ends, library, tables, points=None):
    """Route and simplify every segment of `library` (key -> (a, b)).

    `ends` holds each routing end's (lat, lon) and `tables` the km the tables
    print between two station codes, and `points` is POINTS, or a stand-in
    for a test. Returns (full, lines, once, failed): each
    key's routed track and its simplified line, the keys actually routed, and
    (keys, why) for each that failed its guard. A pair's reverse is the routed track reversed, never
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
        path, why = route_segment_reporting(g, ends, a, b,
                                            tables.get((station(a), station(b))), points)
        if why:
            failed.append((_both(key, library), why))
        full[key] = path
        lat0 = math.radians(sum(p[0] for p in path) / len(path))
        lines[key] = rdp(path, rdp_tolerance(length_m(path) / 1000), lat0,
                         pinned={path[0], path[-1]})
    return full, lines, once, failed


def check_keys(sequences: dict, keys: dict) -> None:
    """SystemExit unless each run's keys, end to end, give back its printed
    stations, and each two consecutive keys meet at one routing end."""
    for no, codes in sequences.items():
        ks = keys.get(no, [])
        if not ks or key_stations(ks) != codes:
            raise SystemExit(f'run {no}: its segment keys do not give back its stations')
        for k1, k2 in zip(ks, ks[1:]):
            if k1.split('>')[1] != k2.split('>')[0]:
                raise SystemExit(f'run {no}: {k1} and {k2} do not meet')


def main() -> None:
    t0 = time.perf_counter()
    runs = _load(D / 'gapeka' / 'timetables.json', 'scripts/parse_gapeka.py')['runs']
    placed = _load(D / 'stations.csv', 'scripts/build_stations.py')
    network = _load(D / 'gapeka' / 'network.json', 'scripts/parse_gapeka.py')
    rail = island_ways(D)
    where = {r['code']: (float(r['lat']), float(r['lon'])) for r in placed}
    sequences = {run['no']: [row[0] for row in run['rows']] for run in runs}
    unplaced = sorted({c for codes in sequences.values() for c in codes} - set(where))
    if unplaced:
        raise SystemExit(f'{len(unplaced)} printed codes have no coordinate in '
                         f'data/stations.csv: {", ".join(unplaced)}')

    g, _, _ = build_graph(rail, 'java')
    t1 = time.perf_counter()
    ends = point_coords(where)
    far = far_points(where, ends)
    if far:
        raise SystemExit('\n'.join(far))
    print(f'inputs read and island graph built in {t1 - t0:.1f} s')

    routed, unmatched = {}, []
    for run in runs:
        try:
            routed[run['no']] = run_ends(run['rows'])
        except ValueError as e:
            unmatched.append(f'run {run["no"]}: {e}')
    if unmatched:
        raise SystemExit(f'{len(unmatched)} calls have no routing point to take them, and '
                         'nothing was written; give POINTS a rule for each:\n'
                         + '\n'.join(f'  {u}' for u in unmatched))
    keys = {no: run_segments(e) for no, e in routed.items()}
    library = build_segments(routed.values())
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
        pair = tuple(station(e) for e in library[key])
        kms = tables.get(pair)
        if not kms:
            continue
        tabled += 1
        km = length_m(full[key]) / 1000
        table = nearest_table_km(km, kms)
        if abs(km / table - 1) > TABLE_SLACK:
            off += 1
            print(f'  {_both(key, library)}: routed {km:.3f} km, tables {table:.3f} km '
                  f'({km / table - 1:+.0%}); {users[key]} runs')
        if frozenset(pair) in SHORT:
            print(f'      allowed short: {SHORT[frozenset(pair)][1]}')
    if not off:
        print('  none')
    print(f'  ({tabled} of {len(once)} track segments have a table km)')

    print('\nrouting points (POINTS), the runs that use each, and their segments:')
    runs_at = Counter(e for es in routed.values() for e in es if '@' in e)
    for end in sorted(runs_at):
        print(f'  {end}: {hav(where[station(end)], ends[end]):.0f} m from the marker, '
              f'{runs_at[end]} runs')
        for key in sorted(k for k in once if end in k.split('>')):
            kms = tables.get(tuple(station(e) for e in library[key]))
            print(f'      {_both(key, library)}: {length_m(full[key]) / 1000:.3f} km'
                  + (f', tables {"/".join(f"{k:.3f}" for k in kms)}' if kms else ''))

    print(f'\nturns over {TURN_LIMIT:.0f} degrees within {TURN_SPAN:.0f} m:')
    turned = []
    for key in once:
        for deg, m in sharp_turns(full[key])[:1]:
            turned.append(f'{_both(key, library)}: {deg:.0f} degrees, {m:.0f} m in')
    joints = defaultdict(list)
    for run in runs:
        es = routed[run['no']]
        for i in range(1, len(es) - 1):
            joints[tuple(es[i - 1:i + 2])].append((run['no'], run['rows'][i]))
    for (a, s, b), calls in sorted(joints.items()):
        deg = joint_turn(full[segment_key(a, s)], full[segment_key(s, b)])
        if deg <= TURN_LIMIT:
            continue
        codes = (station(a), station(s), station(b))
        kept = [no for no, row in calls if reversal_kept(codes, row)]
        refused = [no for no, row in calls if not reversal_kept(codes, row)]
        if kept:
            print(f'  {a}-{s}-{b}: {deg:.0f} degrees at {s}, {len(kept)} runs; kept: '
                  f'{REVERSALS[codes][1]}')
        if refused:
            turned.append(f'{a}-{s}-{b}: {deg:.0f} degrees at {s}, {len(refused)} runs '
                          f'({", ".join(refused[:5])}' + (', ...)' if len(refused) > 5 else ')')
                          + (' that do not stop long enough to turn round'
                             if codes in REVERSALS else ''))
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
        w = csv.writer(fh, lineterminator='\n')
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
