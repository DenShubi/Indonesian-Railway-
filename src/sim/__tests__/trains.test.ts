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
  buildMotion,
  buildTimeIndex,
  motionDistance,
  motionOf,
  nextStopAfter,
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

/** Speed in km/h over the second after `time`. */
function speedAfter(bundle: Bundle, t: BundleTrip, time: number): number {
  return (distanceAt(bundle, t, time + 1) - distanceAt(bundle, t, time)) * 3600;
}

/** A trip of stops and passes, ten minutes and `kms[i]` km a leg, on the fixture line. */
function stretch(kinds: number[], legs: [number, number][]): BundleTrip {
  let time = 0;
  let km = 0;
  const k: [number, number, number, string, number][] = [[0, 0, 0, 'A', kinds[0]]];
  legs.forEach(([length, span], i) => {
    time += span;
    km += length;
    k.push([time, time, km, 'ABCD'[i + 1], kinds[i + 1]]);
  });
  return trip('S', ['A>B', 'B>C', 'C>D'].slice(0, legs.length), k);
}

describe('the motion between two stops', () => {
  it('stands still at each stop, and is at every keyframe at its time', () => {
    const m = buildMotion(EXPRESS());
    for (const [arr, , km] of EXPRESS().k) expect(motionDistance(m, arr)).toBeCloseTo(km, 9);
    expect(motionDistance(m, -10)).toBe(0);
    expect(motionDistance(m, 1e6)).toBe(30);
    expect(m.v[0]).toBe(0);
    expect(m.v[m.v.length - 1]).toBe(0);
  });

  it('is the trapezoid it always was between two stops with no pass between', () => {
    // Ten km in ten minutes, stop to stop: uniform acceleration over EASE_KM to
    // (10 + 2 EASE_KM) / 600 km/s, held, and uniform braking over EASE_KM.
    const m = buildMotion(stretch([STOP, STOP], [[10, 600]]));
    const cruise = (10 + 2 * EASE_KM) / 600;
    const tEase = (2 * EASE_KM) / cruise;
    expect(EASE_KM).toBe(2);
    expect(motionDistance(m, tEase)).toBeCloseTo(EASE_KM, 9);
    expect(motionDistance(m, tEase / 2)).toBeCloseTo(EASE_KM / 4, 9);
    expect(motionDistance(m, 300)).toBeCloseTo(5, 9);
    expect(motionDistance(m, 600 - tEase / 2)).toBeCloseTo(10 - EASE_KM / 4, 9);
    // A 3 km hop accelerates for half its length and brakes for the rest.
    const hop = buildMotion(stretch([STOP, STOP], [[3, 300]]));
    expect(motionDistance(hop, 150)).toBeCloseTo(1.5, 9);
    expect(motionDistance(hop, 75)).toBeCloseTo(0.375, 9);
  });

  it('eases away from a stop over EASE_KM even when a pass comes next', () => {
    // A to B, 10 km in 600 s, B a pass: c = (10 + EASE_KM) / 600 km/s, reached
    // EASE_KM out after 2 EASE_KM / c seconds of uniform acceleration.
    const express = EXPRESS();
    const m = buildMotion(express);
    const cruise = (10 + EASE_KM) / 600;
    const tEase = (2 * EASE_KM) / cruise;
    expect(motionDistance(m, tEase)).toBeCloseTo(EASE_KM, 9);
    expect(motionDistance(m, tEase / 2)).toBeCloseTo(EASE_KM / 4, 9);
    expect(motionDistance(m, tEase / 4)).toBeCloseTo(EASE_KM / 16, 9);
    expect(m.v[1]).toBeCloseTo(cruise, 12);
    // In numbers: 72 km/h, 2 km out, 200 s after leaving.
    expect(motionDistance(m, 200)).toBeCloseTo(2, 9);
    expect(motionDistance(m, 100)).toBeCloseTo(0.5, 9);
  });

  it('brakes into a stop over EASE_KM even when a pass comes before it', () => {
    // C to D, 10 km in 600 s, C a pass: uniform braking from 72 km/h over the
    // last 2 km, which take 200 s.
    const m = buildMotion(EXPRESS());
    expect(motionDistance(m, 1600)).toBeCloseTo(28, 9);
    expect(motionDistance(m, 1700)).toBeCloseTo(29.5, 9);
    expect(motionDistance(m, 1750)).toBeCloseTo(30 - 0.125, 9);
  });

  it('gives a pass the harmonic mean of the speeds either side, weighted by their times', () => {
    // The express at B: 8 km in the 400 s from its ease knot, then 10 km in 600 s.
    const m = buildMotion(EXPRESS());
    const at = m.t.indexOf(600);
    const [h0, h1, d0, d1] = [400, 600, 8 / 400, 10 / 600];
    const w0 = 2 * h1 + h0;
    const w1 = h1 + 2 * h0;
    expect(m.v[at]).toBeCloseTo((w0 + w1) / (w0 / d0 + w1 / d1), 12);
  });

  it('stands still at a stop it does not dwell at', () => {
    const t = stretch([STOP, STOP, STOP], [[10, 600], [10, 600]]);
    const m = buildMotion(t);
    expect(m.v[m.t.indexOf(600)]).toBe(0);
    expect((motionDistance(m, 600) - motionDistance(m, 599)) * 3600).toBeLessThan(1);
    expect((motionDistance(m, 601) - motionDistance(m, 600)) * 3600).toBeLessThan(1);
  });

  it('never goes backwards, on any real run', () => {
    const bad: string[] = [];
    for (const t of REAL.trips) {
      const m = motionOf(t);
      for (let i = 1; i < m.t.length; i++) {
        // Fritsch and Carlson's condition for the piece to be monotone: time
        // rising, km not falling, and the speed at either end at most three
        // times the piece's average (so zero through a dwell).
        const d = (m.x[i] - m.x[i - 1]) / (m.t[i] - m.t[i - 1]);
        if (!(m.t[i] > m.t[i - 1] && d >= 0 && m.v[i] >= 0 && m.v[i - 1] <= 3 * d + 1e-12 && m.v[i] <= 3 * d + 1e-12)) {
          bad.push(`KA ${t.n} knot ${i}`);
        }
      }
    }
    expect(bad).toEqual([]);
  });

  it('never goes backwards between samples, through a pass far slower than its neighbours', () => {
    const t = stretch([STOP, PASS, PASS, STOP], [[10, 300], [1, 600], [10, 300]]);
    const m = buildMotion(t);
    let last = 0;
    for (let s = 0; s <= 1200; s += 0.5) {
      const x = motionDistance(m, s);
      expect(x).toBeGreaterThanOrEqual(last);
      last = x;
    }
  });
});

describe('easing only at stops', () => {
  it('does not brake at a pass', () => {
    const b = bundleOf([EXPRESS()]);
    const express = b.trips[0];
    const before = speedAt(b, express, 600);
    const after = speedAfter(b, express, 600);
    // No step, and no slowing below the slower of the two legs' averages.
    expect(Math.abs(before - after) / before).toBeLessThan(0.01);
    expect(before).toBeGreaterThan(60);
    expect(trainAt(express, assembleShape(b, express), 600)!.dwelling).toBe(false);
  });

  it('changes speed across a pass gradually, not in a step', () => {
    // Twenty km in ten minutes, then ten in ten: 120 km/h, then 60. A pass
    // used to step from one to the other; now the speed at the pass lies
    // between them and is the same either side.
    const b = bundleOf([stretch([STOP, PASS, STOP], [[20, 600], [10, 600]])]);
    const t = b.trips[0];
    const before = speedAt(b, t, 600);
    const after = speedAfter(b, t, 600);
    expect(Math.abs(before - after) / before).toBeLessThan(0.01);
    expect(before).toBeGreaterThan(60);
    expect(before).toBeLessThan(120);
  });

  // Review Focus 4, on the real timetable: KA 1 Anggrek runs through Tandes.
  it('does not brake at a pass: KA 1 through Tandes', () => {
    const anggrek = realTrip('1');
    const tes = frameAt(anggrek, 'TES');
    expect(tes[4] & PASS).toBe(PASS);
    const before = speedAt(REAL, anggrek, tes[0]);
    const after = speedAfter(REAL, anggrek, tes[0]);
    expect(Math.abs(before - after) / before).toBeLessThan(0.02);
    expect(before).toBeGreaterThan(30);
    expect(trainAt(anggrek, assembleShape(REAL, anggrek), tes[0])!.dwelling).toBe(false);
  });

  it('does not step its speed at any pass on the real timetable', () => {
    // Per-leg speeds stepped at 463 passes by over 2x: KA 113 at Lempuyangan
    // went from 103 to 25 km/h in an instant.
    let worst = 1;
    const stopped: string[] = [];
    for (const t of REAL.trips) {
      const m = motionOf(t);
      t.k.forEach((frame, i) => {
        if (!(frame[4] & PASS)) return;
        const before = (motionDistance(m, frame[0]) - motionDistance(m, frame[0] - 1)) * 3600;
        const after = (motionDistance(m, frame[0] + 1) - motionDistance(m, frame[0])) * 3600;
        if (!(before > 1) || i === 0) stopped.push(`KA ${t.n} at ${frame[3]}`);
        worst = Math.max(worst, before / after, after / before);
      });
    }
    expect(stopped).toEqual([]);
    expect(worst).toBeLessThan(1.1);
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
  it('finds the next stop after a keyframe, past any passes', () => {
    expect([0, 1, 2, 3].map((i) => nextStopAfter(EXPRESS(), i))).toEqual([3, 3, 3, -1]);
    expect([0, 1, 2, 3].map((i) => nextStopAfter(LOCAL(), i))).toEqual([1, 2, 3, -1]);
    const anggrek = realTrip('1');
    expect(anggrek.k[1][4] & PASS).toBe(PASS);
    expect(isStop(anggrek.k[nextStopAfter(anggrek, 0)])).toBe(true);
  });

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
