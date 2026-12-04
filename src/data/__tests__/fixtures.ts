/**
 * Small hand-built bundles for the runtime's rules, and the committed bundle for
 * checking them against the real timetable.
 */
import raw from '../../../data/bundle.json?raw';
import type { Bundle, BundleShape, BundleTrip, Keyframe } from '../bundle';

export const DAY = 86400;
export const STOP = 0;
export const PASS = 1;
export const EST = 2;

/** The committed bundle, parsed once per test file. */
export const REAL: Bundle = JSON.parse(raw) as Bundle;

export function realTrip(n: string): BundleTrip {
  const trip = REAL.trips.find((t) => t.n === n);
  if (!trip) throw new Error(`no trip ${n} in the committed bundle`);
  return trip;
}

/** A straight segment of `km` along the equator, starting at `lon`, in three points. */
function straight(lon: number, km: number): BundleShape {
  const deg = km / 111.32;
  return {
    c: [
      [lon, 0],
      [lon + deg / 2, 0],
      [lon + deg, 0],
    ],
    d: [0, km / 2, km],
  };
}

/**
 * Four stations ten km apart on one straight line, A-B-C-D, with a second
 * stopping point for C (C@east) half a kilometre on, and E off a branch from B.
 */
export function line(): Bundle['segments'] {
  const step = 10 / 111.32;
  return {
    'A>B': straight(0, 10),
    'B>C': straight(step, 10),
    'C>D': straight(2 * step, 10),
    'B>C@east': straight(step, 10.5),
    'C@east>D': straight(2 * step + 0.5 / 111.32, 9.5),
  };
}

export function trip(
  n: string,
  g: string[],
  k: Keyframe[],
  extra: Partial<BundleTrip> = {},
): BundleTrip {
  return { n, r: 'R', h: 'D', c: 'Argo', o: 'KAI', f: false, g, k, ...extra };
}

export function bundleOf(trips: BundleTrip[]): Bundle {
  return {
    regions: [{ id: 'surabaya', name: 'Surabaya', subtitle: '', bbox: [-1, -1, 1, 1] }],
    routes: {
      R: { name: 'Route', color: '#123456', c: 'Argo', g: '' },
      L: { name: 'Line', color: '#654321', c: 'Commuter Line', g: 'surabaya' },
    },
    categories: { Argo: '#c04442', 'Commuter Line': '#2378c2', Barang: '#73787f' },
    stops: {
      A: { n: 'Alpha', y: 0.001, x: 0, g: '' },
      B: { n: 'Bravo', y: 0.001, x: 0.0898, g: '' },
      C: { n: 'Charlie', y: 0.003, x: 0.1797, g: '' },
      D: { n: 'Delta', y: 0, x: 0.2695, g: '' },
      Z: { n: 'Zulu', y: 5, x: 5, g: '' },
    },
    segments: line(),
    trips,
  };
}

/** An express: stops at A and D, runs through B and C, ten minutes a leg. */
export const EXPRESS = (): BundleTrip =>
  trip('1', ['A>B', 'B>C', 'C>D'], [
    [0, 0, 0, 'A', STOP],
    [600, 600, 10, 'B', PASS],
    [1200, 1200, 20, 'C', PASS],
    [1800, 1800, 30, 'D', STOP],
  ]);

/** A local: stops everywhere, with a minute at each intermediate stop. */
export const LOCAL = (): BundleTrip =>
  trip('2', ['A>B', 'B>C', 'C>D'], [
    [0, 0, 0, 'A', STOP],
    [600, 660, 10, 'B', STOP],
    [1260, 1320, 20, 'C', EST],
    [1920, 1920, 30, 'D', STOP],
  ]);
