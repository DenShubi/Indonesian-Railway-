/**
 * Stations: a dot where trains stop plus a label that appears once the view is
 * zoomed in enough for the names not to collide.
 *
 * A dot goes at every routing point a station's trains stop at, all under the
 * station's one name, so every dwelling train stands on a dot: Brumbung's two
 * lines are 618 m apart, Solo Balapan's platforms 50 m and 686 m from its main
 * point, Cirebon Prujakan's 67 m. Only the main point is labelled.
 *
 * On the island, below zoom 9, only termini and junctions show: a dot per stop
 * at that scale turns every line into a dashed chain and hides its colour.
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
 */
export interface Corridors {
  neighbours: Map<StopCode, Set<StopCode>>;
  ends: Set<StopCode>;
}

export function corridorsOf(bundle: Bundle): Corridors {
  const neighbours = new Map<StopCode, Set<StopCode>>();
  const link = (a: StopCode, b: StopCode) => {
    let set = neighbours.get(a);
    if (!set) neighbours.set(a, (set = new Set()));
    set.add(b);
  };
  for (const key of Object.keys(bundle.segments)) {
    const [from, to] = key.split('>').map(segmentStation);
    if (from === to) continue;
    link(from, to);
    link(to, from);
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
        properties: { code, name: stop.n, region: stop.g, rank, label: i === 0 },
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

export function addStationLayers(map: MapLibreMap, net: Network): void {
  map.addSource(STATION_SOURCE, { type: 'geojson', data: stationFeatures(net, corridorsOf(net.bundle)) });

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
      'text-field': ['get', 'name'],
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
