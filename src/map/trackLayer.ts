/**
 * Track geometry: the bundle's segment library, drawn once per route that runs
 * over each segment, in that route's colour. The segments come from
 * scripts/build_shapes.py, which routes each pair of consecutive timetable
 * stations over the real OpenStreetMap rail network, so these are actual
 * alignments, not straight hops.
 *
 * A stopgap until the track layer is rebuilt around categories: a segment shared
 * by several routes is drawn once for each, so hiding a route hides only its own
 * copy, as when each trip had its own shape.
 */
import type { Map as MapLibreMap } from 'maplibre-gl';
import type { FeatureCollection, LineString } from 'geojson';
import type { Bundle, RouteId } from '../data/bundle';
import { BUILDING_LAYER } from './basemap';

export const TRACK_SOURCE = 'jtv-tracks';
export const TRACK_CASING_LAYER = 'jtv-track-casing';
export const TRACK_LINE_LAYER = 'jtv-track-line';

interface TrackProps {
  segment: string;
  route: RouteId;
  color: string;
}

function toGeoJSON(bundle: Bundle): FeatureCollection<LineString, TrackProps> {
  const routesOfSegment = new Map<string, Set<RouteId>>();
  for (const trip of bundle.trips) {
    for (const key of trip.g) {
      let routes = routesOfSegment.get(key);
      if (!routes) {
        routes = new Set();
        routesOfSegment.set(key, routes);
      }
      routes.add(trip.r);
    }
  }

  const features = [];
  for (const [key, routes] of routesOfSegment) {
    const seg = bundle.segments[key];
    for (const route of routes) {
      features.push({
        type: 'Feature' as const,
        geometry: { type: 'LineString' as const, coordinates: seg.c },
        properties: { segment: key, route, color: bundle.routes[route]?.color ?? '#888888' },
      });
    }
  }
  // The published commuter lines last, so they draw over the long-distance
  // routes that share their track, as they did when they were all there was.
  const published = (f: { properties: TrackProps }) => (bundle.routes[f.properties.route]?.g ? 1 : 0);
  features.sort((a, b) => published(a) - published(b));
  return { type: 'FeatureCollection', features };
}

export function addTrackLayers(map: MapLibreMap, bundle: Bundle): void {
  map.addSource(TRACK_SOURCE, { type: 'geojson', data: toGeoJSON(bundle) });

  // Beneath the building extrusions, so the city sits on top of the ground plane.
  const before = map.getLayer(BUILDING_LAYER) ? BUILDING_LAYER : undefined;

  map.addLayer(
    {
      id: TRACK_CASING_LAYER,
      type: 'line',
      source: TRACK_SOURCE,
      layout: { 'line-join': 'round', 'line-cap': 'round' },
      paint: {
        // A white casing rather than a dark one: over the flattened basemap the
        // lines read as a transit map's ribbons, which is how Mini Tokyo 3D draws
        // its railways. A dark halo only muddies the colour.
        'line-color': '#ffffff',
        // Faded out at region scale: there the casing is wider than the line it
        // wraps, and a whole network of them washes the colours out.
        'line-opacity': ['interpolate', ['linear'], ['zoom'], 8, 0, 11, 0.9],
        'line-width': ['interpolate', ['linear'], ['zoom'], 7, 3.2, 11, 6, 15, 11],
      },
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
        'line-width': ['interpolate', ['linear'], ['zoom'], 7, 1.6, 11, 3.2, 15, 6],
      },
    },
    before,
  );
}

export function setVisibleRoutes(map: MapLibreMap, visible: Set<RouteId>): void {
  const filter = ['in', ['get', 'route'], ['literal', [...visible]]];
  for (const id of [TRACK_CASING_LAYER, TRACK_LINE_LAYER]) {
    if (map.getLayer(id)) map.setFilter(id, filter as never);
  }
}
