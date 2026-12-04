import { describe, expect, it } from 'vitest';
import { assembleShape, buildNetwork, isEstimated, isPass, isStop, validate } from '../bundle';
import type { Bundle, Keyframe } from '../bundle';
import { EXPRESS, LOCAL, PASS, REAL, STOP, bundleOf, realTrip, trip } from './fixtures';

const NET = buildNetwork(REAL);

describe('keyframe flags', () => {
  it('reads bit 1 as a pass and bit 2 as an estimated time', () => {
    const frame = (flags: number): Keyframe => [0, 0, 0, 'A', flags];
    expect([isPass(frame(0)), isPass(frame(1)), isPass(frame(2)), isPass(frame(3))]).toEqual([
      false, true, false, true,
    ]);
    expect([isEstimated(frame(0)), isEstimated(frame(1)), isEstimated(frame(2)), isEstimated(frame(3))]).toEqual([
      false, false, true, true,
    ]);
    expect(isStop(frame(2))).toBe(true);
  });
});

describe('the departures board', () => {
  // Review Focus 4. Tandes is a stop for local trains, so its board is not
  // empty, as the plan's version of this test assumed; KA 1 is simply not on it.
  it('keeps passes off the departures board', () => {
    const anggrek = realTrip('1');
    expect(anggrek.k.find((k) => k[3] === 'TES')).toBeDefined();
    expect(NET.callsByStop.get('TES')?.some((call) => call.trip.n === '1')).toBe(false);
  });

  it('indexes stops only, every one of them', () => {
    const net = buildNetwork(bundleOf([EXPRESS(), LOCAL()]));
    expect(net.callsByStop.get('B')?.map((call) => call.trip.n)).toEqual(['2']);
    expect(net.callsByStop.get('C')?.map((call) => call.trip.n)).toEqual(['2']);
    expect(net.callsByStop.get('A')?.map((call) => call.trip.n)).toEqual(['1', '2']);
  });

  it('lists the calls at each station in departure order', () => {
    const late = trip('3', LOCAL().g, LOCAL().k.map((k) => [k[0] + 3600, k[1] + 3600, k[2], k[3], k[4]]));
    const net = buildNetwork(bundleOf([late, LOCAL(), EXPRESS()]));
    expect(net.callsByStop.get('B')?.map((call) => call.trip.n)).toEqual(['2', '3']);
    expect(net.callsByStop.get('A')?.map((call) => call.trip.n)).toEqual(['2', '1', '3']);
    for (const calls of NET.callsByStop.values()) {
      for (let i = 1; i < calls.length; i++) expect(calls[i].departure).toBeGreaterThanOrEqual(calls[i - 1].departure);
    }
  });

  it('holds exactly the stop rows of the committed bundle', () => {
    let calls = 0;
    for (const list of NET.callsByStop.values()) {
      for (const call of list) {
        expect(isStop(call.trip.k[call.idx])).toBe(true);
        calls += 1;
      }
    }
    const stops = REAL.trips.reduce((sum, t) => sum + t.k.filter(isStop).length, 0);
    expect(calls).toBe(stops);
  });
});

describe('assembleShape', () => {
  it('shares segment coordinates between trips rather than copying', () => {
    const b = bundleOf([EXPRESS(), LOCAL()]);
    const [one, two] = b.trips;
    expect(assembleShape(b, one).c[0]).toBe(assembleShape(b, two).c[0]);
    expect(assembleShape(b, one).c[0]).toBe(b.segments['A>B'].c[0]);
  });

  it('shares a segment met part-way through a run', () => {
    const b = bundleOf([EXPRESS(), trip('3', ['B>C'], [[0, 0, 0, 'B', STOP], [600, 600, 10, 'C', STOP]])]);
    const middle = b.segments['B>C'].c[1];
    expect(assembleShape(b, b.trips[0]).c).toContain(middle);
    expect(assembleShape(b, b.trips[1]).c[1]).toBe(middle);
  });

  it('shares segments between real trips that run the same track', () => {
    const [first, second] = REAL.trips.filter((t) => t.g[0] === realTrip('1').g[0]);
    expect(second).toBeDefined();
    expect(assembleShape(REAL, first).c[0]).toBe(assembleShape(REAL, second).c[0]);
    expect(assembleShape(REAL, first).c[0]).toBe(REAL.segments[first.g[0]].c[0]);
  });

  it('shares one shape between trips on the same segments, whose km must then agree', () => {
    const b = bundleOf([EXPRESS(), trip('2', EXPRESS().g, EXPRESS().k.map((k) => [k[0] + 60, k[1] + 60, k[2], k[3], k[4]]))]);
    expect(assembleShape(b, b.trips[0])).toBe(assembleShape(b, b.trips[1]));
    const k = EXPRESS().k.map((f) => [...f] as Keyframe);
    k[2][2] = 21;
    const odd = bundleOf([EXPRESS(), trip('3', EXPRESS().g, k)]);
    assembleShape(odd, odd.trips[0]);
    expect(() => assembleShape(odd, odd.trips[1])).toThrow(/trip 3: keyframe C at 21 km, where another trip/);
  });

  it('finds every real trip on shared segments at the same km', () => {
    expect(() => REAL.trips.forEach((t) => assembleShape(REAL, t))).not.toThrow();
  });

  it('is cached per trip', () => {
    const b = bundleOf([EXPRESS()]);
    expect(assembleShape(b, b.trips[0])).toBe(assembleShape(b, b.trips[0]));
  });

  it('lays segments end to end, offset by the keyframe km, keeping each joint once', () => {
    const b = bundleOf([EXPRESS()]);
    const shape = assembleShape(b, b.trips[0]);
    expect(shape.d).toEqual([0, 5, 10, 15, 20, 25, 30]);
    expect(shape.c).toHaveLength(7);
  });

  it('puts every real keyframe at the km of its joint', () => {
    for (const t of REAL.trips.slice(0, 200)) {
      const shape = assembleShape(REAL, t);
      expect(shape.d[shape.d.length - 1]).toBeCloseTo(t.k[t.k.length - 1][2], 6);
      for (let i = 1; i < shape.d.length; i++) expect(shape.d[i]).toBeGreaterThanOrEqual(shape.d[i - 1]);
    }
  });
});

describe('station positions', () => {
  it('draws a station where most of its trains stop, not at an average', () => {
    const stopAt = (n: string, c: string) =>
      trip(n, ['B>' + c, c + '>D'], [[0, 0, 0, 'B', STOP], [600, 660, 10, 'C', STOP], [1260, 1260, 20, 'D', STOP]]);
    const b = bundleOf([stopAt('4', 'C@east'), stopAt('5', 'C@east'), stopAt('6', 'C'), EXPRESS()]);
    const at = buildNetwork(b).stationPositions.get('C')!;
    const east = b.segments['C@east>D'].c[0];
    expect([at.lon, at.lat]).toEqual(east);
  });

  it('draws a station where its trains stop, however many more pass it elsewhere', () => {
    // One train stops at C's eastern point; two more pass the plain one.
    const stopAt = trip('4', ['B>C@east', 'C@east>D'], [[0, 0, 0, 'B', STOP], [600, 660, 10.5, 'C', STOP], [1260, 1260, 20, 'D', STOP]]);
    const b = bundleOf([EXPRESS(), stopAt, trip('5', EXPRESS().g, EXPRESS().k)]);
    const at = buildNetwork(b).stationPositions.get('C')!;
    expect([at.lon, at.lat]).toEqual(b.segments['C@east>D'].c[0]);
  });

  it('draws a station only passed through on its track, and keeps an unserved marker', () => {
    const b = bundleOf([EXPRESS()]);
    const net = buildNetwork(b);
    const passed = net.stationPositions.get('B')!;
    expect([passed.lon, passed.lat]).toEqual(b.segments['B>C'].c[0]);
    expect(passed.offsetM).toBeGreaterThan(100);
    expect(net.stationPositions.get('Z')).toMatchObject({ lon: 5, lat: 5, offsetM: 0 });
  });

  it('draws every real station on a point where its trains stop, or pass if none stops', () => {
    // Counting passes too would draw Kasugihan 258 m and Brumbung 618 m from
    // where any train stops.
    const stops = new Map<string, Set<string>>();
    const passes = new Map<string, Set<string>>();
    for (const t of REAL.trips) {
      t.k.forEach((k, i) => {
        const seg = i < t.g.length ? REAL.segments[t.g[i]] : REAL.segments[t.g[i - 1]];
        const p = i < t.g.length ? seg.c[0] : seg.c[seg.c.length - 1];
        const byCode = isStop(k) ? stops : passes;
        if (!byCode.has(k[3])) byCode.set(k[3], new Set());
        byCode.get(k[3])!.add(`${p[0]},${p[1]}`);
      });
    }
    const off: string[] = [];
    for (const code of new Set([...stops.keys(), ...passes.keys()])) {
      const at = NET.stationPositions.get(code)!;
      const points = stops.get(code) ?? passes.get(code)!;
      if (!points.has(`${at.lon},${at.lat}`)) off.push(code);
    }
    expect(off).toEqual([]);
    expect(stops.has('KH') && stops.has('BBG')).toBe(true);
  });
});

describe('the network', () => {
  it('keeps routes outside the published regions under ""', () => {
    expect(NET.routeIdsByRegion.get('')).toHaveLength(132);
    expect(buildNetwork(bundleOf([EXPRESS()])).routeIdsByRegion.get('')).toEqual(['R']);
  });

  it('takes its bounds from the segment library', () => {
    const net = buildNetwork(bundleOf([EXPRESS()]));
    expect(net.bbox.west).toBe(0);
    expect(net.bbox.east).toBeCloseTo(30 / 111.32, 9);
  });

  it('loads the committed bundle: every run, three regions', () => {
    expect(() => validate(REAL)).not.toThrow();
    expect(REAL.trips).toHaveLength(2089);
    expect(NET.regions.map((r) => r.id)).toEqual(['surabaya', 'bandung', 'yogyakarta']);
  });

  it('rejects a trip whose segments and keyframes do not pair up', () => {
    const broken: Bundle = bundleOf([trip('7', ['A>B'], EXPRESS().k)]);
    expect(() => validate(broken)).toThrow(/4 keyframes against 1 segments/);
  });

  it('rejects a trip whose segment does not join its keyframes', () => {
    const k = EXPRESS().k.map((f) => [...f] as Keyframe);
    k[2][3] = 'D';
    expect(() => validate(bundleOf([trip('9', EXPRESS().g, k)]))).toThrow(/segment B>C does not join B to D/);
    // A routing point names its station before the @.
    expect(() =>
      validate(bundleOf([trip('9', ['B>C@east', 'C@east>D'], [[0, 0, 0, 'B', STOP], [600, 600, 10.5, 'C', PASS], [1200, 1200, 20, 'D', STOP]])])),
    ).not.toThrow();
  });

  it('rejects a route whose category has no colour', () => {
    const b = bundleOf([EXPRESS()]);
    delete b.categories['Argo'];
    expect(() => validate(b)).toThrow(/category Argo has no colour/);
  });

  it('rejects a trip naming a segment the bundle lacks', () => {
    const broken: Bundle = bundleOf([trip('8', ['A>Q'], [[0, 0, 0, 'A', STOP], [60, 60, 1, 'Q', PASS]])]);
    expect(() => validate(broken)).toThrow(/unknown segment A>Q/);
  });
});
