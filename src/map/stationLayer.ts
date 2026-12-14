/**
 * Stations: a dot where trains stop plus a label that appears once the view is
 * zoomed in enough for the names not to collide.
 *
 * A dot goes at every routing point a station's trains stop at, all under the
 * station's one name, so every dwelling train stands on a dot: Brumbung's two
 * lines are 618 m apart, Solo Balapan's platforms 61 m from its main point,
 * Cirebon Prujakan's 67 m. Only the main point is labelled.
 *
 * On the island, below zoom 9, only termini and junctions show: a dot per stop
 * at that scale turns every line into a dashed chain and hides its colour.
 *
 * The 11 halts no source places (Karet among them) sit on the track between
 * their timetable neighbours; their labels read "≈ Karet", the mark an
 * estimated time carries.
 */
import type { Map as MapLibreMap } from 'maplibre-gl';
import type { Feature, FeatureCollection, Point } from 'geojson';
import type { Bundle, Network, RegionId, StopCode } from '../data/bundle';
import { segmentStation } from '../data/bundle';

export const STATION_SOURCE = 'jtv-stations';
export const STATION_CIRCLE_LAYER = 'jtv-station-circle';
export const STATION_LABEL_LAYER = 'jtv-station-label';

/** Every station shows from this zoom; below it, on the island, only the major ones. */
const ALL_STATIONS_ZOOM = 9;

export type StationRank = 'terminus' | 'junction' | 'other';

/**
 * The corridors at each station: the stations its track leads to directly,
 * one per line out of it, from the segment library (a routing point counts as
 * its station), and whether runs begin or end there.
 *
 * A run whose timetable leaves out a station has a segment straight past it,
 * over the same track as the segments either side of that station: Andir to
 * Bandung past Ciroyom, Cakung to Kranji past Rawabebek. Such a segment is not
 * a line of its own, so it is dropped (see skipsAStation).
 */
export interface Corridors {
  neighbours: Map<StopCode, Set<StopCode>>;
  ends: Set<StopCode>;
}

/**
 * How far, in km, the way through other stations may differ from a direct
 * segment and still be the same track. On the committed bundle the five
 * direct segments that skip a station match the way through it to within 4 m
 * (both are routed over the same OpenStreetMap rails); the nearest way that
 * does not match is 1.47 km off (Sidotopo-Surabaya Gubeng against the way by
 * Surabaya Kota). 250 m sits well inside that gap, and is wider than the
 * 50-70 m between a station's routing points at Solo Balapan and Cirebon
 * Prujakan, so a path through such a station still matches.
 */
export const SKIP_TOLERANCE_KM = 0.25;

const pairKey = (a: StopCode, b: StopCode) => (a < b ? `${a}|${b}` : `${b}|${a}`);

/**
 * Whether the way from `a` to `b` through other stations, not using the
 * direct a-b link, is `km` long within SKIP_TOLERANCE_KM: a shortest-path
 * search that stops past `km` and the tolerance.
 */
function skipsAStation(
  a: StopCode,
  b: StopCode,
  km: number,
  neighbours: Map<StopCode, Set<StopCode>>,
  length: Map<string, number>,
): boolean {
  const limit = km + SKIP_TOLERANCE_KM;
  const dist = new Map<StopCode, number>([[a, 0]]);
  const done = new Set<StopCode>();
  for (;;) {
    let here: StopCode | null = null;
    let best = Infinity;
    for (const [code, d] of dist) {
      if (!done.has(code) && d < best) {
        here = code;
        best = d;
      }
    }
    if (here === null || best > limit) return false;
    if (here === b) return Math.abs(best - km) <= SKIP_TOLERANCE_KM;
    done.add(here);
    for (const next of neighbours.get(here) ?? []) {
      if (here === a && next === b) continue;
      const d = best + length.get(pairKey(here, next))!;
      if (d < (dist.get(next) ?? Infinity)) dist.set(next, d);
    }
  }
}

export function corridorsOf(bundle: Bundle): Corridors {
  const neighbours = new Map<StopCode, Set<StopCode>>();
  // The track's length between two stations: the shortest segment either way.
  const length = new Map<string, number>();
  const link = (a: StopCode, b: StopCode) => {
    let set = neighbours.get(a);
    if (!set) neighbours.set(a, (set = new Set()));
    set.add(b);
  };
  for (const [key, shape] of Object.entries(bundle.segments)) {
    const [from, to] = key.split('>').map(segmentStation);
    if (from === to) continue;
    link(from, to);
    link(to, from);
    const pair = pairKey(from, to);
    length.set(pair, Math.min(length.get(pair) ?? Infinity, shape.d[shape.d.length - 1]));
  }
  // A transitive reduction by distance, longest link first: a link skipping
  // several stations goes while the shorter ones it skips, which carry the way
  // round, are still there.
  const links = [...length].sort((x, y) => y[1] - x[1] || (x[0] < y[0] ? -1 : 1));
  for (const [pair, km] of links) {
    const [a, b] = pair.split('|');
    if (skipsAStation(a, b, km, neighbours, length)) {
      neighbours.get(a)!.delete(b);
      neighbours.get(b)!.delete(a);
    }
  }
  const ends = new Set<StopCode>();
  for (const trip of bundle.trips) {
    ends.add(trip.k[0][3]);
    ends.add(trip.k[trip.k.length - 1][3]);
  }
  return { neighbours, ends };
}

/**
 * A junction where three or more corridors meet; a terminus where runs begin
 * or end, or the track does; any other station is passed through on one line.
 * A junction that is also a terminus (Kroya, Manggarai) is ranked a junction.
 */
export function stationRank(code: StopCode, corridors: Corridors): StationRank {
  const lines = corridors.neighbours.get(code)?.size ?? 0;
  if (lines >= 3) return 'junction';
  if (lines <= 1 || corridors.ends.has(code)) return 'terminus';
  return 'other';
}

interface StationProps {
  code: StopCode;
  name: string;
  region: RegionId;
  rank: StationRank;
  /** True on one dot per station, the one most of its trains stop at. */
  label: boolean;
  /** True where no source places the station: its position is estimated. */
  estimated: boolean;
}

export function stationFeatures(net: Network, corridors: Corridors): FeatureCollection<Point, StationProps> {
  const features: Feature<Point, StationProps>[] = [];
  for (const [code, stop] of Object.entries(net.bundle.stops)) {
    // Drawn where trains stop, not at the raw coordinate - see snapStations().
    const at = net.stationPositions.get(code);
    const points = at?.points ?? [[stop.x, stop.y] as [number, number]];
    const rank = stationRank(code, corridors);
    points.forEach((point, i) => {
      features.push({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: point },
        properties: { code, name: stop.n, region: stop.g, rank, label: i === 0, estimated: stop.e === true },
      });
    });
  }
  return { type: 'FeatureCollection', features };
}

/**
 * The stations to draw: in a region, its own from zoom 9, as ever; on the island
 * (no region), termini and junctions at any zoom and the rest from zoom 9. With
 * `labels`, one dot per station.
 */
export function stationFilter(regions: Set<RegionId>, labels: boolean): unknown[] {
  const close = ['>=', ['zoom'], ALL_STATIONS_ZOOM];
  const shown = regions.size
    ? ['all', ['in', ['get', 'region'], ['literal', [...regions]]], close]
    : ['any', close, ['in', ['get', 'rank'], ['literal', ['terminus', 'junction']]]];
  return labels ? ['all', shown, ['==', ['get', 'label'], true]] : shown;
}

export function addStationLayers(map: MapLibreMap, net: Network, corridors: Corridors = corridorsOf(net.bundle)): void {
  map.addSource(STATION_SOURCE, { type: 'geojson', data: stationFeatures(net, corridors) });

  map.addLayer({
    id: STATION_CIRCLE_LAYER,
    type: 'circle',
    source: STATION_SOURCE,
    // The filter holds the rest back to zoom 9, its labels' zoom.
    minzoom: 5,
    filter: stationFilter(new Set(), false) as never,
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 5, 1.6, 7, 2.4, 11, 4.2, 15, 6.5],
      'circle-color': '#ffffff',
      'circle-stroke-color': '#2b3238',
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 7, 1, 13, 1.8],
      'circle-pitch-alignment': 'map',
    },
  });

  map.addLayer({
    id: STATION_LABEL_LAYER,
    type: 'symbol',
    source: STATION_SOURCE,
    minzoom: 7,
    filter: stationFilter(new Set(), true) as never,
    layout: {
      // An estimated position carries the mark an estimated time does.
      'text-field': ['case', ['get', 'estimated'], ['concat', '≈ ', ['get', 'name']], ['get', 'name']],
      'text-font': ['Noto Sans Bold'],
      'text-size': ['interpolate', ['linear'], ['zoom'], 9, 10, 14, 13],
      'text-offset': [0, 1.1],
      'text-anchor': 'top',
      'text-padding': 4,
      // Where labels collide, termini and junctions keep theirs.
      'symbol-sort-key': ['case', ['==', ['get', 'rank'], 'other'], 1, 0],
    },
    paint: {
      'text-color': '#23282e',
      'text-halo-color': '#ffffff',
      'text-halo-width': 1.4,
    },
  });
}

/** Station dots and labels for the light map or the dark one. */
export function setStationTheme(map: MapLibreMap, dark: boolean): void {
  if (!map.getLayer(STATION_CIRCLE_LAYER)) return;
  map.setPaintProperty(STATION_CIRCLE_LAYER, 'circle-stroke-color', dark ? '#0f1115' : '#2b3238');
  map.setPaintProperty(STATION_LABEL_LAYER, 'text-color', dark ? '#e8ebef' : '#23282e');
  map.setPaintProperty(STATION_LABEL_LAYER, 'text-halo-color', dark ? '#0f1115' : '#ffffff');
}

/** Show only the given regions' stations; an empty set means the island view. */
export function setVisibleStationRegions(map: MapLibreMap, regions: Set<RegionId>): void {
  if (map.getLayer(STATION_CIRCLE_LAYER)) {
    map.setFilter(STATION_CIRCLE_LAYER, stationFilter(regions, false) as never);
  }
  if (map.getLayer(STATION_LABEL_LAYER)) {
    map.setFilter(STATION_LABEL_LAYER, stationFilter(regions, true) as never);
  }
}

export function enableStationHover(map: MapLibreMap): void {
  map.on('mouseenter', STATION_CIRCLE_LAYER, () => {
    map.getCanvas().style.cursor = 'pointer';
  });
  map.on('mouseleave', STATION_CIRCLE_LAYER, () => {
    map.getCanvas().style.cursor = '';
  });
}
