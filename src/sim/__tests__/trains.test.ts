import { describe, expect, it } from 'vitest';
import { assembleShape, buildNetwork, isStop, type Bundle, type BundleTrip } from '../../data/bundle';
import {
  DAY,
  EST,
  EXPRESS,
  LOCAL,
  PASS,
  REAL,
  STOP,
  bundleOf,
  realTrip,
  trip,
} from '../../data/__tests__/fixtures';
import {
  EASE_KM,
  activeTrains,
  buildTimeIndex,
  legDistance,
  secondsToNextDeparture,
  trainAt,
  tripsAround,
} from '../trains';

const NET = buildNetwork(REAL);
const ALL_ROUTES = new Set(NET.routeIds);

function distanceAt(bundle: Bundle, t: BundleTrip, time: number): number {
  const state = trainAt(t, assembleShape(bundle, t), time);
  if (!state) throw new Error(`trip ${t.n} is not running at ${time}`);
  return state.distance;
}

/** Speed in km/h over the second up to `time`. */
function speedAt(bundle: Bundle, t: BundleTrip, time: number): number {
  return (distanceAt(bundle, t, time) - distanceAt(bundle, t, time - 1)) * 3600;
}

function frameAt(t: BundleTrip, code: string) {
  const frame = t.k.find((k) => k[3] === code);
  if (!frame) throw new Error(`trip ${t.n} has no row for ${code}`);
  return frame;
}

describe('legDistance', () => {
  it('starts at 0 and ends at the leg length, whatever the ends', () => {
    for (const [from, to] of [[true, true], [true, false], [false, true], [false, false]]) {
      expect(legDistance(7, 300, from, to, 0)).toBe(0);
      expect(legDistance(7, 300, from, to, 300)).toBe(7);
      expect(legDistance(7, 300, from, to, 300 - 1e-6)).toBeCloseTo(7, 6);
      expect(legDistance(7, 300, from, to, 1e-6)).toBeCloseTo(0, 6);
    }
  });

  it('runs at constant speed between two passes', () => {
    expect(legDistance(10, 600, false, false, 150)).toBeCloseTo(2.5, 9);
    expect(legDistance(10, 600, false, false, 450)).toBeCloseTo(7.5, 9);
  });

  it('eases over EASE_KM at a stop, or half the leg when it is shorter', () => {
    // Leaving a stop: the first EASE_KM take twice as long per km as cruising.
    const v = (10 + EASE_KM) / 600;
    const tIn = (2 * EASE_KM) / v;
    expect(legDistance(10, 600, true, false, tIn)).toBeCloseTo(EASE_KM, 9);
    expect(legDistance(10, 600, true, false, tIn / 2)).toBeCloseTo(EASE_KM / 4, 9);
    // A 3 km hop between stops accelerates for half its length and brakes for the rest.
    expect(legDistance(3, 300, true, true, 150)).toBeCloseTo(1.5, 9);
  });

  it('never goes backwards', () => {
    for (const [from, to] of [[true, true], [true, false], [false, true], [false, false]]) {
      let last = 0;
      for (let tau = 0; tau <= 120; tau += 0.5) {
        const x = legDistance(1.3, 120, from, to, tau);
        expect(x).toBeGreaterThanOrEqual(last);
        last = x;
      }
    }
  });
});

describe('easing only at stops', () => {
  it('does not brake at a pass', () => {
    const b = bundleOf([EXPRESS()]);
    const express = b.trips[0];
    const before = speedAt(b, express, 600 - 120);
    const at = speedAt(b, express, 600);
    expect(Math.abs(before - at) / before).toBeLessThan(0.02);
    // Each leg holds its own speed, so leaving B the train runs at B>C's, which
    // here is slower: A>B spent part of its ten minutes getting up to speed.
    // A change of speed at a pass, never a stop.
    expect(speedAt(b, express, 600 + 120)).toBeCloseTo(60, 6);
  });

  // Review Focus 4, on the real timetable: KA 1 Anggrek runs through Tandes.
  it('does not brake at a pass: KA 1 through Tandes', () => {
    const anggrek = realTrip('1');
    const tes = frameAt(anggrek, 'TES');
    expect(tes[4] & PASS).toBe(PASS);
    const before = speedAt(REAL, anggrek, tes[0] - 60);
    const at = speedAt(REAL, anggrek, tes[0]);
    expect(Math.abs(before - at) / before).toBeLessThan(0.02);
    expect(trainAt(anggrek, assembleShape(REAL, anggrek), tes[0])!.dwelling).toBe(false);
  });

  it('still brakes into a stop', () => {
    const b = bundleOf([LOCAL()]);
    const local = b.trips[0];
    expect(speedAt(b, local, 600)).toBeLessThan(0.05 * speedAt(b, local, 300));
  });

  it('still brakes into a stop: KA 2107 arriving at Batuceper', () => {
    const t = realTrip('2107');
    const bpr = frameAt(t, 'BPR');
    expect(isStop(bpr)).toBe(true);
    const thi = t.k[t.k.indexOf(bpr) - 1];
    const between = speedAt(REAL, t, (thi[1] + bpr[0]) / 2);
    expect(speedAt(REAL, t, bpr[0])).toBeLessThan(0.1 * between);
  });

  it('accelerates away from a stop', () => {
    const b = bundleOf([LOCAL()]);
    expect(speedAt(b, b.trips[0], 661)).toBeLessThan(0.05 * speedAt(b, b.trips[0], 960));
  });

  it('hits every keyframe time exactly, on every real run', () => {
    for (const t of REAL.trips) {
      const shape = assembleShape(REAL, t);
      for (const [arr, dep, km] of t.k) {
        expect(trainAt(t, shape, arr)!.distance).toBeCloseTo(km, 6);
        expect(trainAt(t, shape, dep)!.distance).toBeCloseTo(km, 6);
        // And arrives there continuously, not with a jump at the keyframe.
        if (arr > t.k[0][1]) expect(Math.abs(trainAt(t, shape, arr - 1e-3)!.distance - km)).toBeLessThan(1e-3);
      }
    }
  });

  it('stands at each keyframe on the point where its segments join', () => {
    const t = realTrip('1');
    const shape = assembleShape(REAL, t);
    t.k.forEach(([arr], i) => {
      const seg = REAL.segments[t.g[Math.min(i, t.g.length - 1)]];
      const joint = i < t.g.length ? seg.c[0] : seg.c[seg.c.length - 1];
      const state = trainAt(t, shape, arr)!;
      expect(state.lon).toBeCloseTo(joint[0], 9);
      expect(state.lat).toBeCloseTo(joint[1], 9);
    });
  });
});

describe('previous and next stop', () => {
  it('skips passes', () => {
    const b = bundleOf([EXPRESS()]);
    const express = b.trips[0];
    const shape = assembleShape(b, express);
    for (const time of [300, 600, 900, 1200, 1500]) {
      const state = trainAt(express, shape, time)!;
      expect([state.fromStop, state.toStop, state.toArrival, state.dwelling]).toEqual(['A', 'D', 1800, false]);
    }
  });

  it('stands at a stop while dwelling, estimated or not', () => {
    const b = bundleOf([LOCAL()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 1290)!;
    expect(state).toMatchObject({ dwelling: true, fromStop: 'C', toStop: 'C', nextIndex: 2 });
    expect(b.trips[0].k[2][4]).toBe(EST);
  });
});

describe('the time index', () => {
  it('never drops a running trip, today or after midnight', () => {
    const index = buildTimeIndex(REAL.trips);
    for (let t = 0; t < 2 * DAY; t += 97) {
      const running = REAL.trips.filter((tr) => t >= tr.k[0][0] && t <= tr.k[tr.k.length - 1][1]);
      const offered = new Set(tripsAround(index, t));
      for (const tr of running) expect(offered.has(tr), `trip ${tr.n} at ${t}`).toBe(true);
    }
  });

  it('finds the same trains as trying every trip', () => {
    for (let t = 0; t < DAY; t += 599) {
      const brute: string[] = [];
      for (const tr of REAL.trips) {
        const shape = assembleShape(REAL, tr);
        if (trainAt(tr, shape, t) || trainAt(tr, shape, t + DAY)) brute.push(tr.n);
      }
      const indexed = activeTrains(NET, t, ALL_ROUTES, { fakultatif: true }).map((s) => s.trip.n);
      expect(indexed.sort()).toEqual(brute.sort());
    }
  });

  it('keeps a run that crosses midnight on the map after midnight', () => {
    const late = REAL.trips.filter((tr) => tr.k[0][0] < DAY && tr.k[tr.k.length - 1][0] > DAY + 1800);
    expect(late.length).toBeGreaterThan(0);
    for (const tr of late) {
      // Half an hour into the new day, on the clock, which never passes 86400.
      const states = activeTrains(NET, 1800, ALL_ROUTES, { fakultatif: true });
      const state = states.find((s) => s.trip === tr);
      expect(state, `trip ${tr.n}`).toBeDefined();
      expect(state!.toArrival).toBeLessThan(DAY);
    }
  });

  it('keeps a hand-built overnight run, reporting its arrival as a time of day', () => {
    const night = trip('9', ['A>B'], [[DAY - 300, DAY - 300, 0, 'A', STOP], [DAY + 300, DAY + 300, 10, 'B', STOP]]);
    const net = buildNetwork(bundleOf([night]));
    expect(activeTrains(net, DAY - 100, new Set(['R']))).toHaveLength(1);
    const after = activeTrains(net, 100, new Set(['R']));
    expect(after.map((s) => [s.trip.n, s.toArrival])).toEqual([['9', 300]]);
    expect(activeTrains(net, 400, new Set(['R']))).toHaveLength(0);
  });

  it('keeps the busiest moment inside the train layer\'s 512 instances', () => {
    let peak = 0;
    for (let t = 0; t < DAY; t += 300) peak = Math.max(peak, activeTrains(NET, t, ALL_ROUTES, { fakultatif: true }).length);
    expect(peak).toBeGreaterThan(150);
    expect(peak).toBeLessThan(512);
  });
});

describe('FAKULTATIF', () => {
  const regular = EXPRESS();
  const fakultatif = trip('F1', regular.g, regular.k, { f: true });
  const net = buildNetwork(bundleOf([regular, fakultatif]));
  const routes = new Set(['R']);

  it('is hidden by default, by the run and not its route', () => {
    expect(activeTrains(net, 300, routes).map((s) => s.trip.n)).toEqual(['1']);
  });

  it('can be shown', () => {
    expect(activeTrains(net, 300, routes, { fakultatif: true }).map((s) => s.trip.n)).toEqual(['1', 'F1']);
  });

  it('does not count towards when service resumes while hidden', () => {
    const only = buildNetwork(bundleOf([fakultatif]));
    expect(secondsToNextDeparture(only, 3000, routes)).toBeNull();
    expect(secondsToNextDeparture(only, 3000, routes, { fakultatif: true })?.at).toBe(0);
  });

  it('hides the committed bundle\'s FAKULTATIF runs, freight among them', () => {
    const shown = new Set<string>();
    for (let t = 0; t < DAY; t += 600) for (const s of activeTrains(NET, t, ALL_ROUTES)) shown.add(s.trip.n);
    const fak = REAL.trips.filter((tr) => tr.f);
    expect(fak.length).toBe(135);
    for (const tr of fak) expect(shown.has(tr.n)).toBe(false);
    // A route carrying both kinds keeps its REGULER runs.
    const mixed = REAL.trips.find((tr) => tr.f && REAL.trips.some((o) => o.r === tr.r && !o.f));
    expect(mixed).toBeDefined();
  });
});
