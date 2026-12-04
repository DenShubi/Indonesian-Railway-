/**
 * Turns the timetable into positions: for a given time of day, which trains are
 * running and where each one is along its shape.
 *
 * A train eases only at its stops. It pulls away from a platform and brakes into
 * the next one over `EASE_KM`, and runs at constant speed through the stations it
 * passes, while still hitting every keyframe's time exactly. Easing at every
 * keyframe would stop an Argo at each of the dozens of stations it runs through.
 */
import {
  assembleShape,
  isStop,
  type Bundle,
  type BundleShape,
  type BundleTrip,
  type Keyframe,
  type Network,
  type StopCode,
} from '../data/bundle';
import { pointAtDist, segmentBearing } from './geo';

/** Distance over which a train accelerates away from a stop, or brakes into one. */
export const EASE_KM = 2;

const DAY = 86400;

export interface TrainState {
  trip: BundleTrip;
  lon: number;
  lat: number;
  /** Geographic bearing in radians, clockwise from north. */
  bearing: number;
  /** Distance travelled along the shape, in km. */
  distance: number;
  /** True while standing at a stop. Never true at a pass. */
  dwelling: boolean;
  /** Stop the train last called at (or is standing at). Passes are skipped. */
  fromStop: StopCode;
  /** Stop it is heading for (equals fromStop while dwelling). Passes are skipped. */
  toStop: StopCode;
  /** Scheduled arrival at toStop, seconds from midnight. */
  toArrival: number;
  /** Index into trip.k of fromStop. */
  fromIndex: number;
  /** Index into trip.k of toStop. */
  nextIndex: number;
}

/**
 * Km covered `tau` seconds into a leg of `length` km that takes `span` seconds.
 *
 * Where the leg starts at a stop the train accelerates uniformly over
 * min(EASE_KM, length / 2); where it ends at one it brakes uniformly over the
 * same; in between it holds one speed. With accelerating and braking each taking
 * twice as long per km as cruising, that speed is (length + easeIn + easeOut) /
 * span, which puts the train at the leg's end exactly at `span`.
 */
export function legDistance(
  length: number,
  span: number,
  fromStop: boolean,
  toStop: boolean,
  tau: number,
): number {
  if (span <= 0) return length;
  if (tau <= 0) return 0;
  if (tau >= span) return length;
  const ease = Math.min(EASE_KM, length / 2);
  const easeIn = fromStop ? ease : 0;
  const easeOut = toStop ? ease : 0;
  const v = (length + easeIn + easeOut) / span;
  const tIn = (2 * easeIn) / v;
  const tOut = (2 * easeOut) / v;
  if (tau < tIn) return (0.5 * v * tau * tau) / tIn;
  if (tau > span - tOut) {
    const left = span - tau;
    return length - (0.5 * v * left * left) / tOut;
  }
  return easeIn + v * (tau - tIn);
}

function stopAtOrBefore(k: Keyframe[], i: number): number {
  for (let j = Math.min(i, k.length - 1); j >= 0; j--) if (isStop(k[j])) return j;
  return 0;
}

function stopAtOrAfter(k: Keyframe[], i: number): number {
  for (let j = Math.max(i, 0); j < k.length; j++) if (isStop(k[j])) return j;
  return k.length - 1;
}

/** Index of the first stop after keyframe `i`, or -1 at the end of the run. */
export function nextStopAfter(trip: BundleTrip, i: number): number {
  for (let j = i + 1; j < trip.k.length; j++) if (isStop(trip.k[j])) return j;
  return -1;
}

/**
 * Position of one trip at time `t` (seconds from midnight), or null when the trip
 * is not running. `t` may exceed 86400 for a trip that runs past midnight, which
 * is how the feed records those times.
 */
export function trainAt(trip: BundleTrip, shape: BundleShape, t: number): TrainState | null {
  const k = trip.k;
  const n = k.length;
  if (t < k[0][0] || t > k[n - 1][1]) return null;

  // The first keyframe the train has not yet left: departures never go backwards.
  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (k[mid][1] < t) lo = mid + 1;
    else hi = mid;
  }
  const i = lo;

  let distance: number;
  let dwelling: boolean;
  if (t >= k[i][0] || i === 0) {
    // At keyframe i: standing at a stop, or the instant of running through a pass.
    distance = k[i][2];
    dwelling = isStop(k[i]);
  } else {
    const prev = k[i - 1];
    distance =
      prev[2] + legDistance(k[i][2] - prev[2], k[i][0] - prev[1], isStop(prev), isStop(k[i]), t - prev[1]);
    dwelling = false;
  }

  const fromIndex = dwelling ? i : stopAtOrBefore(k, i - 1);
  const nextIndex = dwelling ? i : stopAtOrAfter(k, i);

  // Keyframe km never decrease, so a trip always runs forward along its own shape.
  const at = pointAtDist(shape, distance);
  return {
    trip,
    lon: at.lon,
    lat: at.lat,
    bearing: segmentBearing(shape, at.seg),
    distance,
    dwelling,
    fromStop: k[fromIndex][3],
    toStop: k[nextIndex][3],
    toArrival: k[nextIndex][0],
    fromIndex,
    nextIndex,
  };
}

/** Options for which trips count as visible, beyond the route set. */
export interface Visibility {
  /** Show FAKULTATIF runs: scheduled paths that may not run. Off by default. */
  fakultatif?: boolean;
}

/**
 * Whether a trip is drawn. FAKULTATIF is a property of the run, not the route:
 * freight such as Ketandan shares its route with REGULER runs.
 */
export function isVisible(trip: BundleTrip, visibleRoutes: Set<string>, options: Visibility = {}): boolean {
  return visibleRoutes.has(trip.r) && (options.fakultatif === true || !trip.f);
}

/** Width of a time bucket in the index, in seconds. */
const BUCKET = 900;

/**
 * Trips bucketed by the quarter-hours their `[firstArrival, lastDeparture]`
 * window touches, so a frame looks only at trips plausibly running: about 2,089
 * trips, of which at most a few hundred are out at once. A trip running at `t`
 * is in `t`'s bucket by construction, since its window starts at or before `t`
 * and ends at or after it.
 */
export interface TimeIndex {
  buckets: BundleTrip[][];
}

export function buildTimeIndex(trips: BundleTrip[]): TimeIndex {
  const buckets: BundleTrip[][] = [];
  for (const trip of trips) {
    const first = Math.floor(trip.k[0][0] / BUCKET);
    const last = Math.floor(trip.k[trip.k.length - 1][1] / BUCKET);
    for (let b = Math.max(0, first); b <= last; b++) (buckets[b] ??= []).push(trip);
  }
  return { buckets };
}

/** Trips whose window could contain `t`: a superset of those running at `t`. */
export function tripsAround(index: TimeIndex, t: number): readonly BundleTrip[] {
  return index.buckets[Math.floor(t / BUCKET)] ?? [];
}

const indexes = new WeakMap<Bundle, TimeIndex>();

function timeIndex(net: Network): TimeIndex {
  let index = indexes.get(net.bundle);
  if (!index) {
    index = buildTimeIndex(net.bundle.trips);
    indexes.set(net.bundle, index);
  }
  return index;
}

/**
 * Every visible train running at time of day `t`.
 *
 * Each trip is tried twice: at `t`, and at `t + 24 h` for yesterday's late runners.
 * A service that leaves at 22:35 and arrives at "24:01" is still out there at 00:10
 * today, and the clock - a time of day in [0, 86400) - can only meet it in the
 * second day. No run lasts 24 hours, so no trip is out on both days at once; if
 * one did, today's would be the one drawn.
 */
export function activeTrains(
  net: Network,
  t: number,
  visibleRoutes: Set<string>,
  options: Visibility = {},
): TrainState[] {
  const index = timeIndex(net);
  const out: TrainState[] = [];
  const today = new Set<BundleTrip>();
  for (const trip of tripsAround(index, t)) {
    if (!isVisible(trip, visibleRoutes, options)) continue;
    const state = trainAt(trip, assembleShape(net.bundle, trip), t);
    if (state) {
      out.push(state);
      today.add(trip);
    }
  }
  for (const trip of tripsAround(index, t + DAY)) {
    if (today.has(trip) || !isVisible(trip, visibleRoutes, options)) continue;
    const overnight = trainAt(trip, assembleShape(net.bundle, trip), t + DAY);
    if (overnight) {
      // Report the arrival as a time of day, so "next stop in 5 min" does not
      // come out as "in 24 h 5 min" once the trip's own clock has passed 24:00.
      out.push({ ...overnight, toArrival: overnight.toArrival - DAY });
    }
  }
  return out;
}

/**
 * Seconds until the next departure at or after `t`, across the visible trips, for
 * telling the viewer when service resumes. Returns null if nothing runs at all.
 */
export function secondsToNextDeparture(
  net: Network,
  t: number,
  visibleRoutes: Set<string>,
  options: Visibility = {},
): { at: number; wait: number } | null {
  let best: number | null = null;
  for (const trip of net.bundle.trips) {
    if (!isVisible(trip, visibleRoutes, options)) continue;
    const departure = trip.k[0][1];
    // Wrap into "time from now", so late evening rolls around to the small hours.
    const wait = (((departure - t) % DAY) + DAY) % DAY;
    if (best === null || wait < best) best = wait;
  }
  return best === null ? null : { at: (t + best) % DAY, wait: best };
}
