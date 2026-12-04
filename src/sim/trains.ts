/**
 * Turns the timetable into positions: for a given time of day, which trains are
 * running and where each one is along its shape.
 *
 * Between two stops a train's km is a smooth curve through every keyframe on the
 * way (see `buildMotion`): it stands still at the stops, pulls away from one and
 * brakes into the next over about `EASE_KM`, and runs through the stations it
 * passes without braking, its speed changing smoothly from one timed pass to the
 * next rather than stepping at each. Every keyframe's time is still hit exactly.
 * Easing at every keyframe would stop an Argo at each of the dozens of stations
 * it runs through.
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
 * A trip's motion: km as a function of time, as knots (time `t` in seconds, km
 * `x`, speed `v` in km/s) joined by cubic Hermite pieces. Knot times never
 * decrease; between two knots at the same time a train would jump, which the
 * timetable never asks for.
 */
export interface Motion {
  t: number[];
  x: number[];
  v: number[];
}

/**
 * The trip's motion, a monotone cubic (Fritsch-Carlson, the PCHIP of numerical
 * libraries) through every keyframe from one stop to the next, standing still
 * at each stop:
 *
 * - Each keyframe is a knot, so every printed and estimated time is kept exactly.
 * - At a stop the speed is zero, on both sides and through the dwell.
 * - At a pass the speed is the weighted harmonic mean of the average speeds
 *   over the pieces either side. It is never zero where both are not, so a
 *   train never brakes to a standstill at a pass, and it is shared by the
 *   pieces either side, so speed is continuous everywhere: a train changes
 *   speed across a pass gradually instead of in a step.
 * - The harmonic mean is never over three times either side's average, which is
 *   Fritsch and Carlson's condition for each piece to be monotone, so a train
 *   never goes backwards.
 *
 * With no knot between two stops, a cubic standing still at both ends is a
 * smoothstep over the whole leg: on a 40 km leg a train would crawl for
 * kilometres, run at one and a half times its average in the middle, and
 * crawl again. So each stop gets an ease knot `EASE_KM` along its first or last
 * piece (half the piece where that is shorter), at the time and speed uniform
 * acceleration from the stop would reach it with: the speed `c` that piece is
 * then run at, `(length + ease) / span`, as the previous model's trapezoid had
 * it, reached after `2 ease / c` seconds. Between the stop and its ease knot the
 * cubic, with speeds 0 and `c` at its ends and `c / 2` on average, is exactly
 * that uniform acceleration, so a train pulls away and brakes over `EASE_KM`
 * and no further. The piece on the other side of the ease knot averages `c`
 * too, so it stays monotone. A stretch with no pass, stop to stop, is thus
 * exactly the trapezoid it always was; only through passes does the motion
 * change, from a step in speed at each to a smooth change between them.
 */
export function buildMotion(trip: BundleTrip): Motion {
  const k = trip.k;
  const t: number[] = [];
  const x: number[] = [];
  // A knot's speed where it is set (0 at a stop, the cruise at an ease knot),
  // or null where Fritsch-Carlson chooses it (a pass).
  const given: (number | null)[] = [];
  const knot = (time: number, km: number, speed: number | null) => {
    t.push(time);
    x.push(km);
    given.push(speed);
  };

  let s = 0; // the stop the current stretch leaves from
  while (s < k.length - 1) {
    let e = s + 1;
    while (e < k.length - 1 && !isStop(k[e])) e++;
    // The stop: arrival and departure, standing.
    if (s === 0 || k[s][1] > k[s][0]) knot(s === 0 ? k[s][0] : k[s][1], k[s][2], 0);
    if (s === 0 && k[s][1] > k[s][0]) knot(k[s][1], k[s][2], 0);

    const first = s + 1; // the keyframe the first piece runs to
    const last = e - 1; // the keyframe the last piece runs from
    if (first === e) {
      // Stop to stop, nothing between: ease out and in on the one piece.
      const length = k[e][2] - k[s][2];
      const span = k[e][0] - k[s][1];
      const ease = Math.min(EASE_KM, length / 2);
      if (ease > 0 && span > 0) {
        const cruise = (length + 2 * ease) / span;
        const tEase = (2 * ease) / cruise;
        if (2 * ease < length) {
          knot(k[s][1] + tEase, k[s][2] + ease, cruise);
          knot(k[e][0] - tEase, k[e][2] - ease, cruise);
        } else {
          knot(k[s][1] + span / 2, k[s][2] + length / 2, cruise);
        }
      }
    } else {
      const lengthOut = k[first][2] - k[s][2];
      const spanOut = k[first][0] - k[s][1];
      const easeOut = Math.min(EASE_KM, lengthOut / 2);
      if (easeOut > 0 && spanOut > 0) {
        const cruise = (lengthOut + easeOut) / spanOut;
        knot(k[s][1] + (2 * easeOut) / cruise, k[s][2] + easeOut, cruise);
      }
      for (let i = first; i <= last; i++) {
        knot(k[i][0], k[i][2], null);
        if (k[i][1] > k[i][0]) knot(k[i][1], k[i][2], null);
      }
      const lengthIn = k[e][2] - k[last][2];
      const spanIn = k[e][0] - k[last][1];
      const easeIn = Math.min(EASE_KM, lengthIn / 2);
      if (easeIn > 0 && spanIn > 0) {
        const cruise = (lengthIn + easeIn) / spanIn;
        knot(k[e][0] - (2 * easeIn) / cruise, k[e][2] - easeIn, cruise);
      }
    }
    // The next stop's arrival; its departure starts the next stretch.
    knot(k[e][0], k[e][2], 0);
    if (e === k.length - 1 && k[e][1] > k[e][0]) knot(k[e][1], k[e][2], 0);
    s = e;
  }

  const v = t.map((_, i) => {
    const speed = given[i];
    if (speed !== null) return speed;
    if (i === 0 || i === t.length - 1) return 0;
    const h0 = t[i] - t[i - 1];
    const h1 = t[i + 1] - t[i];
    if (h0 <= 0 || h1 <= 0) return 0;
    const d0 = (x[i] - x[i - 1]) / h0;
    const d1 = (x[i + 1] - x[i]) / h1;
    if (d0 <= 0 || d1 <= 0) return 0;
    const w0 = 2 * h1 + h0;
    const w1 = h1 + 2 * h0;
    return (w0 + w1) / (w0 / d0 + w1 / d1);
  });
  return { t, x, v };
}

const motions = new WeakMap<BundleTrip, Motion>();

/** The trip's motion, built once per trip. */
export function motionOf(trip: BundleTrip): Motion {
  let motion = motions.get(trip);
  if (!motion) {
    motion = buildMotion(trip);
    motions.set(trip, motion);
  }
  return motion;
}

/** Km along the trip at time `t`, on its motion; held at the ends outside it. */
export function motionDistance({ t, x, v }: Motion, time: number): number {
  const n = t.length;
  if (time <= t[0]) return x[0];
  if (time >= t[n - 1]) return x[n - 1];
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (t[mid] <= time) lo = mid;
    else hi = mid;
  }
  const h = t[hi] - t[lo];
  if (h <= 0) return x[hi];
  const s = (time - t[lo]) / h;
  const s2 = s * s;
  const s3 = s2 * s;
  const km =
    (2 * s3 - 3 * s2 + 1) * x[lo] + (s3 - 2 * s2 + s) * h * v[lo] + (-2 * s3 + 3 * s2) * x[hi] + (s3 - s2) * h * v[hi];
  // Monotone by construction; the clamp only keeps rounding inside the piece.
  return Math.min(Math.max(km, x[lo]), x[hi]);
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
    distance = motionDistance(motionOf(trip), t);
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
 * Whether a run is shown at all: a FAKULTATIF run only when asked for.
 * FAKULTATIF is a property of the run, not the route: freight such as Ketandan
 * shares its route with REGULER runs. The map and the departures board both ask
 * this, so a board never lists a train the map does not draw.
 */
export function isShown(trip: BundleTrip, options: Visibility = {}): boolean {
  return options.fakultatif === true || !trip.f;
}

/** Whether a trip is drawn: its route is visible and the run is shown. */
export function isVisible(trip: BundleTrip, visibleRoutes: Set<string>, options: Visibility = {}): boolean {
  return visibleRoutes.has(trip.r) && isShown(trip, options);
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
