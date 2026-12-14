/**
 * Types and loader for data/bundle.json — the compact animation bundle produced by
 * scripts/make_bundle.py out of the GTFS feed in gtfs/.
 *
 * The on-disk field names are short on purpose (the bundle is shipped to the browser):
 *   stops    { n: name, y: lat, x: lon, g: region id or "", e: true if the position is estimated }
 *   segments { "A>B": { c: [[lon, lat], ...], d: [km from A, ...] } }   (c and d are parallel)
 *   trips    { n: run number (unique), r: route_id, h: headsign, c: category,
 *              o: operator, f: FAKULTATIF, g: segment keys, k: keyframes }
 *   routes   { name, color, c: category, g: region id or "" }
 *   categories { category: color }: the island view's track colour per category
 *   keyframe [arrival_s, departure_s, distance_km, stop_code, flags]
 *
 * Each piece of track is stored once, as a segment between two consecutive
 * timetable stations, and a trip is its segments laid end to end: one segment
 * between each two keyframes, so `k.length === g.length + 1`. A segment key may
 * name a routing point after the station code (`KDO>SLO@platforms`), where a
 * station's trains stand somewhere other than its marker.
 *
 * Times are seconds from midnight, and run past 86,400 for a trip that crosses
 * midnight. Keyframe km are the cumulative km where the trip's segments join.
 */

import { haversine } from '../sim/geo';

export type RouteId = string;
export type StopCode = string;
export type SegmentKey = string;
export type RegionId = string;

export interface BundleRoute {
  name: string;
  color: string;
  /** Category, as the register prints it ("Argo", "Commuter Line Daop 1 Jak", "Barang"...). */
  c: string;
  /** Region id for the twelve published commuter lines; "" for every other route. */
  g: RegionId;
}

export interface BundleRegion {
  id: RegionId;
  name: string;
  subtitle: string;
  /** [south, west, north, east], as the pipeline's Overpass queries use. */
  bbox: [number, number, number, number];
}

export interface BundleStop {
  n: string;
  y: number;
  x: number;
  g: RegionId;
  /** True where the station's position is estimated rather than sourced. */
  e?: boolean;
}

/** A distance-indexed polyline: a segment, or a trip's segments laid end to end. */
export interface BundleShape {
  c: [number, number][];
  d: number[];
}

/** Flag bit: the train runs through without stopping (the timetable's `Ls`). */
export const PASS = 1;
/** Flag bit: no time was printed for this row; the time is interpolated by distance. */
export const ESTIMATED = 2;

/** [arrival_s, departure_s, distance_km, stop_code, flags] */
export type Keyframe = [number, number, number, StopCode, number];

/**
 * A row the train runs through. Reading `Ls` as a pass is an inference from the
 * timetable's structure (one time where a stop has two); the document has no legend.
 */
export function isPass(k: Keyframe): boolean {
  return (k[4] & PASS) !== 0;
}

/**
 * Origin, destination, timed stop or untimed stop (`Berh Sb`, read as *berhenti*,
 * "stops" — an inference, like `Ls`).
 */
export function isStop(k: Keyframe): boolean {
  return (k[4] & PASS) === 0;
}

/** A time the timetable does not print, interpolated by distance. */
export function isEstimated(k: Keyframe): boolean {
  return (k[4] & ESTIMATED) !== 0;
}

export interface BundleTrip {
  /** Run number, unique across the bundle: the trip's id. */
  n: string;
  r: RouteId;
  h: string;
  /** Category, as on the route. */
  c: string;
  /** Operator: "KAI" or "KCI". */
  o: string;
  /** True for a FAKULTATIF run: a scheduled path that may not run. */
  f: boolean;
  /** Segment keys, one between each two keyframes. */
  g: SegmentKey[];
  k: Keyframe[];
}

export interface Bundle {
  regions: BundleRegion[];
  routes: Record<RouteId, BundleRoute>;
  /** Category -> #rrggbb: the colour the island view draws its track in. */
  categories: Record<string, string>;
  stops: Record<StopCode, BundleStop>;
  segments: Record<SegmentKey, BundleShape>;
  trips: BundleTrip[];
}

/** One scheduled call at a station, used by the station departures board. */
export interface StopCall {
  trip: BundleTrip;
  /** Index into trip.k */
  idx: number;
  arrival: number;
  departure: number;
}

export interface Bbox {
  west: number;
  south: number;
  east: number;
  north: number;
}

/** The bundle plus the indexes the app needs at runtime. */
export interface Network {
  bundle: Bundle;
  routeIds: RouteId[];
  bbox: Bbox;
  tripsByRoute: Map<RouteId, BundleTrip[]>;
  /** Calls at each station, sorted by departure time. Stops only: a pass is never a call. */
  callsByStop: Map<StopCode, StopCall[]>;
  /** Where each station is drawn: on the track, where trains actually stop. */
  stationPositions: Map<StopCode, StationPosition>;
  regions: BundleRegion[];
  /** Routes per region id; routes outside the published regions are under "". */
  routeIdsByRegion: Map<RegionId, RouteId[]>;
}

/**
 * Stations are drawn at the point on the track where their trains stop, not at
 * the station's marker in the bundle. A marker can sit some way off the line its
 * trains take: on a terminal road, across a junction, or (Karangtalun) beside
 * track OpenStreetMap lacks. `offsetM` is how far the marker is from the drawn point.
 */
export interface StationPosition {
  lon: number;
  lat: number;
  rawLon: number;
  rawLat: number;
  offsetM: number;
  /**
   * Every track point the station's trains stop at, most-used first, so the
   * first is (lon, lat). One for most stations; one per routing point where a
   * station's stops are split (Solo Balapan, Brumbung, Cirebon Prujakan). A
   * station no train stops at has only its drawn point.
   */
  points: [number, number][];
}

/** The station code at one end of a segment key, without any routing point. */
export function segmentStation(end: string): StopCode {
  const at = end.indexOf('@');
  return at < 0 ? end : end.slice(0, at);
}

/**
 * Fetch and check the bundle. `progress`, where given, hears the bytes read so
 * far and the size to expect: the response's Content-Length where it is the
 * size of what is read, or null where it is not (a compressed response
 * declares its compressed size).
 */
export async function loadBundle(
  url: string,
  progress?: (received: number, total: number | null) => void,
): Promise<Bundle> {
  const res = await fetch(url, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`could not load ${url}: HTTP ${res.status}`);
  let text: string;
  if (progress && res.body) {
    const declared = Number(res.headers.get('content-length'));
    const encoded = Boolean(res.headers.get('content-encoding'));
    const total = declared > 0 && !encoded ? declared : null;
    const reader = res.body.getReader();
    const chunks: Uint8Array[] = [];
    let received = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      received += value.length;
      progress(received, total);
    }
    const bytes = new Uint8Array(received);
    let at = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, at);
      at += chunk.length;
    }
    text = new TextDecoder().decode(bytes);
  } else {
    text = await res.text();
  }
  const bundle = JSON.parse(text) as Bundle;
  validate(bundle);
  return bundle;
}

export function validate(b: Bundle): void {
  for (const key of ['regions', 'routes', 'categories', 'stops', 'segments', 'trips'] as const) {
    if (!b[key]) throw new Error(`bundle is missing "${key}"`);
  }
  if (!Array.isArray(b.trips) || b.trips.length === 0) throw new Error('bundle has no trips');
  for (const [id, route] of Object.entries(b.routes)) {
    if (!b.categories[route.c]) throw new Error(`route ${id}: category ${route.c} has no colour`);
  }
  for (const [key, seg] of Object.entries(b.segments)) {
    if (seg.c.length < 2 || seg.c.length !== seg.d.length) {
      throw new Error(`segment ${key}: ${seg.c.length} points against ${seg.d.length} distances`);
    }
  }
  for (const trip of b.trips) {
    if (!b.routes[trip.r]) throw new Error(`trip ${trip.n} references unknown route ${trip.r}`);
    if (trip.k.length < 2) throw new Error(`trip ${trip.n} has fewer than 2 keyframes`);
    if (trip.k.length !== trip.g.length + 1) {
      throw new Error(`trip ${trip.n}: ${trip.k.length} keyframes against ${trip.g.length} segments`);
    }
    trip.g.forEach((key, i) => {
      if (!b.segments[key]) throw new Error(`trip ${trip.n} references unknown segment ${key}`);
      const [from, to] = key.split('>');
      if (segmentStation(from) !== trip.k[i][3] || segmentStation(to ?? '') !== trip.k[i + 1][3]) {
        throw new Error(`trip ${trip.n}: segment ${key} does not join ${trip.k[i][3]} to ${trip.k[i + 1][3]}`);
      }
    });
  }
}

/**
 * Assembled shapes, cached per trip. Trips whose segment lists are identical (a
 * commuter line's every run) share one assembled shape, built once per bundle.
 *
 * The shape is offset by the keyframe km of the first trip to use it, and
 * shared by segment list alone. That is safe because a keyframe's km is not
 * data of its own: make_bundle.py writes it as the trip's segment lengths
 * summed joint by joint (rounded to the metre at each), so two trips with the
 * same segments have the same keyframe km, and verify:geometry fails a bundle
 * where they are not where the segments join. A trip that shares a cached
 * shape is still checked against the km it was built with, and a mismatch
 * throws rather than drawing one trip on another's distances.
 */
const shapeOfTrip = new WeakMap<BundleTrip, BundleShape>();
const shapesByKey = new WeakMap<Bundle, Map<string, { shape: BundleShape; km: number[] }>>();

/**
 * A trip's distance-indexed polyline: its segments laid end to end, each offset
 * by the km of the keyframe it starts at. The coordinate pairs are the segments'
 * own arrays, shared by reference rather than copied, so the island's 2,089 runs
 * cost one array of references each rather than a copy of their track. Where one
 * segment ends on the point the next begins, the point is kept once.
 */
export function assembleShape(bundle: Bundle, trip: BundleTrip): BundleShape {
  const cached = shapeOfTrip.get(trip);
  if (cached) return cached;

  let byKey = shapesByKey.get(bundle);
  if (!byKey) {
    byKey = new Map();
    shapesByKey.set(bundle, byKey);
  }
  const key = trip.g.join(' ');
  let built = byKey.get(key);
  if (!built) {
    const c: [number, number][] = [];
    const d: number[] = [];
    trip.g.forEach((segKey, i) => {
      const seg = bundle.segments[segKey];
      const offset = trip.k[i][2];
      for (let j = 0; j < seg.c.length; j++) {
        const point = seg.c[j];
        const prev = c[c.length - 1];
        if (j === 0 && prev && prev[0] === point[0] && prev[1] === point[1]) continue;
        c.push(point);
        d.push(offset + seg.d[j]);
      }
    });
    built = { shape: { c, d }, km: trip.k.map((frame) => frame[2]) };
    byKey.set(key, built);
  } else {
    const km = built.km;
    const at = trip.k.findIndex((frame, i) => frame[2] !== km[i]);
    if (at >= 0) {
      throw new Error(
        `trip ${trip.n}: keyframe ${trip.k[at][3]} at ${trip.k[at][2]} km, where another trip on ` +
          `the same segments has ${km[at]}; keyframe km must be the segments' lengths summed`,
      );
    }
  }
  shapeOfTrip.set(trip, built.shape);
  return built.shape;
}

/** The track point keyframe `i` of a trip sits on: where its segments join. */
function jointPoint(bundle: Bundle, trip: BundleTrip, i: number): [number, number] {
  if (i < trip.g.length) return bundle.segments[trip.g[i]].c[0];
  const seg = bundle.segments[trip.g[i - 1]];
  return seg.c[seg.c.length - 1];
}

export function buildNetwork(bundle: Bundle): Network {
  const tripsByRoute = new Map<RouteId, BundleTrip[]>();
  const callsByStop = new Map<StopCode, StopCall[]>();

  for (const trip of bundle.trips) {
    const list = tripsByRoute.get(trip.r);
    if (list) list.push(trip);
    else tripsByRoute.set(trip.r, [trip]);

    trip.k.forEach((frame, idx) => {
      // A pass is never a call: an Argo running through Tandes is not on its board.
      if (!isStop(frame)) return;
      const call: StopCall = { trip, idx, arrival: frame[0], departure: frame[1] };
      const calls = callsByStop.get(frame[3]);
      if (calls) calls.push(call);
      else callsByStop.set(frame[3], [call]);
    });
  }

  for (const calls of callsByStop.values()) {
    calls.sort((a, b) => a.departure - b.departure);
  }

  let west = Infinity;
  let south = Infinity;
  let east = -Infinity;
  let north = -Infinity;
  for (const seg of Object.values(bundle.segments)) {
    for (const [lon, lat] of seg.c) {
      if (lon < west) west = lon;
      if (lon > east) east = lon;
      if (lat < south) south = lat;
      if (lat > north) north = lat;
    }
  }

  const routeIdsByRegion = new Map<RegionId, RouteId[]>([['', []]]);
  for (const region of bundle.regions) routeIdsByRegion.set(region.id, []);
  for (const [id, route] of Object.entries(bundle.routes)) {
    const list = routeIdsByRegion.get(route.g);
    if (list) list.push(id);
    else routeIdsByRegion.set(route.g, [id]);
  }

  return {
    bundle,
    regions: bundle.regions,
    routeIdsByRegion,
    stationPositions: snapStations(bundle),
    routeIds: Object.keys(bundle.routes),
    bbox: { west, south, east, north },
    tripsByRoute,
    callsByStop,
  };
}

/**
 * Draws each station at the track point where most of its trains stop.
 *
 * A keyframe sits exactly where its trip's segments join, so every call at a
 * station lands on one of a few joint points: one, for most stations, and one
 * per routing point where a station has several (Solo Balapan's platforms,
 * Brumbung's two lines, Cirebon Prujakan). The point with the most stopping
 * trains is on the track by construction, and is where those trains stand.
 *
 * Averaging is what this must not do. Over passes and routing points, an
 * average lands between the points trains use, where none of them stands:
 * 250 m from where Surabaya Kota's trains stop, since its expresses run through
 * further along, and at Brumbung 184 m and 434 m from its two. Nor is the marker
 * safe to draw: Karangtalun's sits 1.36 km from where its trains stop, beside
 * track OpenStreetMap lacks, and Brumbung's 607 m.
 *
 * A station only passed through is drawn where most trains pass it; one no trip
 * reaches keeps its marker. Where a station's stops are split across routing
 * points, `points` lists every one, so a dot can be drawn under each.
 */
function snapStations(bundle: Bundle): Map<StopCode, StationPosition> {
  const stops = new Map<StopCode, Map<string, { at: [number, number]; n: number }>>();
  const passes = new Map<StopCode, Map<string, { at: [number, number]; n: number }>>();

  for (const trip of bundle.trips) {
    trip.k.forEach((frame, i) => {
      const at = jointPoint(bundle, trip, i);
      const byCode = isStop(frame) ? stops : passes;
      let points = byCode.get(frame[3]);
      if (!points) {
        points = new Map();
        byCode.set(frame[3], points);
      }
      const key = `${at[0]},${at[1]}`;
      const point = points.get(key);
      if (point) point.n += 1;
      else points.set(key, { at, n: 1 });
    });
  }

  const out = new Map<StopCode, StationPosition>();
  for (const [code, stop] of Object.entries(bundle.stops)) {
    const points = stops.get(code) ?? passes.get(code);
    // Most-used first; ties go to the point seen first, in bundle order, so the
    // choice is stable (the sort is).
    const ranked = [...(points?.values() ?? [])].sort((a, b) => b.n - a.n);
    const [lon, lat] = ranked.length ? ranked[0].at : [stop.x, stop.y];
    const stopping = stops.has(code) ? ranked.map((point) => point.at) : [];
    out.set(code, {
      lon,
      lat,
      rawLon: stop.x,
      rawLat: stop.y,
      offsetM: haversine(stop.x, stop.y, lon, lat),
      points: stopping.length ? stopping : [[lon, lat]],
    });
  }
  return out;
}

export function stopName(bundle: Bundle, code: StopCode): string {
  return bundle.stops[code]?.n ?? code;
}

/** Region bbox in the west/south/east/north form MapLibre and the app use. */
export function regionBounds(region: BundleRegion): Bbox {
  const [south, west, north, east] = region.bbox;
  return { west, south, east, north };
}
