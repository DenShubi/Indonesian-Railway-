/**
 * Track geometry: the bundle's segment library, one feature per segment. The
 * segments come from scripts/build_shapes.py, which routes each pair of
 * consecutive timetable stations over the real OpenStreetMap rail network, so
 * these are actual alignments, not straight hops.
 *
 * A segment is drawn while any visible run uses it, in one of two colourings:
 *
 * - On the island, by category: the colour of the highest-priority category
 *   among the visible runs on it (CATEGORY_PRIORITY), so the main line reads
 *   as the commuter or intercity line it mostly is, and freight-only track is
 *   the neutral rail grey.
 * - With a single region or line selected, by line: each segment in its own
 *   line's colour, which keeps the regional views as they were.
 *
 * The features are rebuilt when the visible routes change, never per frame.
 */
import type { GeoJSONSource, Map as MapLibreMap } from 'maplibre-gl';
import type { FeatureCollection, LineString } from 'geojson';
import type { Bundle, RouteId, SegmentKey } from '../data/bundle';
import { isVisible, type Visibility } from '../sim/trains';
import { BUILDING_LAYER, GROUND } from './basemap';
import { brighten, contrast, darkenTo } from './color';

export const TRACK_SOURCE = 'jtv-tracks';
export const TRACK_CASING_LAYER = 'jtv-track-casing';
export const TRACK_LINE_LAYER = 'jtv-track-line';

/**
 * Which category's colour a shared segment takes, first to last: commuter,
 * intercity, local, airport, as the spec orders them, and freight last, so it
 * shows only where nothing else runs. Within a family, the busier and more
 * premium first.
 */
export const CATEGORY_PRIORITY: readonly string[] = [
  'Commuter Line Daop 1 Jak',
  'Commuter Line Daop 6 YK',
  'Argo',
  'Eksekutif',
  'Eksekutif Campuran',
  'Ekonomi Jarak Jauh',
  'Ekonomi Lokal',
  'Ekonomi Lokal (Feeder)',
  'Commuter Line Bandara Soetta',
  'Bandara YIA',
  'Bandara SMO',
  'Barang',
];

/**
 * WCAG 2.1 non-text contrast (1.4.11): track should stand 3:1 against the
 * land. Four published lines do not, and keep their colours; they are drawn
 * over a casing in a darker shade of themselves that does, at CASING_CONTRAST
 * so the rim reads as a rim.
 */
const MIN_CONTRAST = 3;
const CASING_CONTRAST = 3.5;

/** What one segment carries in the current view. */
export interface SegmentUse {
  key: SegmentKey;
  /** Categories of the visible runs on this piece of track. */
  categories: Set<string>;
  /** Routes of the visible runs on this piece of track. */
  routes: Set<RouteId>;
}

/** A segment key's reverse, `A>B` to `B>A`: the same piece of track. */
function reverse(key: SegmentKey): SegmentKey {
  const [from, to] = key.split('>');
  return `${to}>${from}`;
}

/**
 * The segments any visible run uses, in bundle order, each with the categories
 * and routes of the visible runs on it. A segment and its reverse are drawn
 * over the same track, so each carries both directions' runs and the two take
 * one colour; a segment no visible run uses in its own direction is left out.
 */
export function visibleSegments(bundle: Bundle, visible: Set<RouteId>, options: Visibility = {}): SegmentUse[] {
  const used = new Map<SegmentKey, SegmentUse>();
  for (const trip of bundle.trips) {
    if (!isVisible(trip, visible, options)) continue;
    for (const key of trip.g) {
      let use = used.get(key);
      if (!use) {
        use = { key, categories: new Set(), routes: new Set() };
        used.set(key, use);
      }
      use.categories.add(trip.c);
      use.routes.add(trip.r);
    }
  }
  const out: SegmentUse[] = [];
  for (const key of Object.keys(bundle.segments)) {
    const use = used.get(key);
    if (!use) continue;
    const back = used.get(reverse(key));
    out.push(
      back
        ? {
            key,
            categories: new Set([...use.categories, ...back.categories]),
            routes: new Set([...use.routes, ...back.routes]),
          }
        : use,
    );
  }
  return out;
}

/**
 * The colour of track carrying these categories: that of the first of them in
 * CATEGORY_PRIORITY, from `colors`, the bundle's colour per category. A
 * category the list lacks comes after those it has, by name.
 */
export function segmentColor(categories: ReadonlySet<string>, colors: Record<string, string>): string {
  for (const category of CATEGORY_PRIORITY) if (categories.has(category)) return colors[category];
  const [other] = [...categories].sort();
  return colors[other] ?? '#888888';
}

/**
 * True when the visible routes are one line, or lines of one published region:
 * then track is drawn in its lines' own colours rather than by category.
 */
export function isLineView(bundle: Bundle, visible: Set<RouteId>): boolean {
  if (visible.size === 1) return true;
  const regions = new Set([...visible].map((id) => bundle.routes[id]?.g ?? ''));
  return visible.size > 0 && regions.size === 1 && !regions.has('');
}

/**
 * Routes ranked by how many runs they have, busiest first, then in bundle
 * order: where a region's lines share track, the busier one's colour shows, the
 * same one in both directions.
 */
const ranks = new WeakMap<Bundle, Map<RouteId, number>>();

function routeRank(bundle: Bundle): Map<RouteId, number> {
  let rank = ranks.get(bundle);
  if (!rank) {
    const runs = new Map<RouteId, number>();
    for (const trip of bundle.trips) runs.set(trip.r, (runs.get(trip.r) ?? 0) + 1);
    const ids = Object.keys(bundle.routes);
    const order = ids
      .map((id, i) => ({ id, i, n: runs.get(id) ?? 0 }))
      .sort((a, b) => b.n - a.n || a.i - b.i);
    rank = new Map(order.map(({ id }, i) => [id, i]));
    ranks.set(bundle, rank);
  }
  return rank;
}

function lineColor(bundle: Bundle, routes: Set<RouteId>): string {
  const rank = routeRank(bundle);
  let best: RouteId | null = null;
  for (const id of routes) if (best === null || rank.get(id)! < rank.get(best)!) best = id;
  return best === null ? '#888888' : bundle.routes[best].color;
}

/**
 * The casing a track colour needs: null for the white one, where the colour
 * holds 3:1 on the land by itself, else a darker shade of it that does.
 */
export function casingColor(color: string): string | null {
  return contrast(color, GROUND.land) >= MIN_CONTRAST ? null : darkenTo(color, GROUND.land, CASING_CONTRAST);
}

interface TrackProps {
  segment: SegmentKey;
  color: string;
  /** The colour as the dark map draws it: lifted to a bright tone of its hue. */
  night: string;
  /** A darker casing for a colour under 3:1 on the land; '' for the white one. */
  casing: string;
}

/** The track source's data for the given visible routes. */
export function trackFeatures(
  bundle: Bundle,
  visible: Set<RouteId>,
  options: Visibility = {},
): FeatureCollection<LineString, TrackProps> {
  const byLine = isLineView(bundle, visible);
  const casings = new Map<string, string>();
  return {
    type: 'FeatureCollection',
    features: visibleSegments(bundle, visible, options).map((use) => {
      const color = byLine ? lineColor(bundle, use.routes) : segmentColor(use.categories, bundle.categories);
      let casing = casings.get(color);
      if (casing === undefined) {
        casing = casingColor(color) ?? '';
        casings.set(color, casing);
      }
      return {
        type: 'Feature' as const,
        // The segment's own coordinate array, shared rather than copied.
        geometry: { type: 'LineString' as const, coordinates: bundle.segments[use.key].c },
        properties: { segment: use.key, color, night: brighten(color), casing },
      };
    }),
  };
}

export function addTrackLayers(
  map: MapLibreMap,
  bundle: Bundle,
  visible: Set<RouteId>,
  options: Visibility = {},
): void {
  map.addSource(TRACK_SOURCE, { type: 'geojson', data: trackFeatures(bundle, visible, options) });

  // Beneath the building extrusions, so the city sits on top of the ground plane.
  const before = map.getLayer(BUILDING_LAYER) ? BUILDING_LAYER : undefined;

  map.addLayer(
    {
      id: TRACK_CASING_LAYER,
      type: 'line',
      source: TRACK_SOURCE,
      layout: { 'line-join': 'round', 'line-cap': 'round' },
      paint: {
        ...casingPaint(false),
        // Wide enough that the lines read as a transit map's ribbons from the
        // island down to a single station.
        'line-width': ['interpolate', ['linear'], ['zoom'], 5, 4, 7, 5.4, 9, 6.6, 11, 8.4, 15, 13],
      } as never,
    },
    before,
  );

  map.addLayer(
    {
      id: TRACK_LINE_LAYER,
      type: 'line',
      source: TRACK_SOURCE,
      layout: { 'line-join': 'round', 'line-cap': 'round' },
      paint: {
        'line-color': ['get', 'color'],
        'line-width': ['interpolate', ['linear'], ['zoom'], 5, 2.4, 7, 3.2, 9, 4, 11, 5, 15, 8],
      },
    },
    before,
  );
}

/** The ground colour the dark map's casing takes: a halo of the night itself. */
const NIGHT_HALO = '#0f1115';

/**
 * The casing's colour and opacity. On the light map, a white casing rather than
 * a dark one: over the flattened basemap the lines read as a transit map's
 * ribbons, which is how Mini Tokyo 3D draws its railways, where a dark halo only
 * muddies the colour. The exception is a line too light to hold 3:1 on the land,
 * which a darker rim of its own hue outlines at every zoom. On the dark map every
 * line is bright enough by itself, and the casing is a dark halo.
 *
 * Either halo fades out at region scale: there the casing is wider than the line
 * it wraps, and a whole network of them washes the colours out.
 */
function casingPaint(dark: boolean): Record<string, unknown> {
  const cased = ['!=', ['get', 'casing'], ''];
  return dark
    ? {
        'line-color': NIGHT_HALO,
        'line-opacity': ['interpolate', ['linear'], ['zoom'], 8, 0, 11, 0.9],
      }
    : {
        'line-color': ['case', cased, ['get', 'casing'], '#ffffff'],
        'line-opacity': [
          'interpolate', ['linear'], ['zoom'],
          8, ['case', cased, 1, 0],
          11, ['case', cased, 1, 0.9],
        ],
      };
}

/** Draw the track for the light map or the dark one. */
export function setTrackTheme(map: MapLibreMap, dark: boolean): void {
  if (!map.getLayer(TRACK_LINE_LAYER)) return;
  map.setPaintProperty(TRACK_LINE_LAYER, 'line-color', ['get', dark ? 'night' : 'color']);
  for (const [prop, value] of Object.entries(casingPaint(dark))) {
    map.setPaintProperty(TRACK_CASING_LAYER, prop as never, value as never);
  }
}

/** Redraw the track for the routes now visible. */
export function setVisibleRoutes(
  map: MapLibreMap,
  bundle: Bundle,
  visible: Set<RouteId>,
  options: Visibility = {},
): void {
  const source = map.getSource(TRACK_SOURCE) as GeoJSONSource | undefined;
  source?.setData(trackFeatures(bundle, visible, options));
}
