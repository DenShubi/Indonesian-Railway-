import { describe, expect, it } from 'vitest';
import { expression, featureFilter, latest } from '@maplibre/maplibre-gl-style-spec';
import { buildNetwork, isStop, type Bundle } from '../../data/bundle';
import { EXPRESS, LOCAL, PASS, REAL, STOP, bundleOf, trip } from '../../data/__tests__/fixtures';
import {
  STATION_LABEL_LAYER,
  addStationLayers,
  corridorsOf,
  stationFeatures,
  stationFilter,
  stationRank,
} from '../stationLayer';

const NET = buildNetwork(REAL);
const CORRIDORS = corridorsOf(REAL);

/** The express and local on A-B-C-D, and a branch from C to Z that runs nowhere further. */
function branched(): Bundle {
  const b = bundleOf([EXPRESS(), LOCAL()]);
  b.segments['C>Z'] = { c: [b.segments['C>D'].c[0], [0.18, 0.05]], d: [0, 5.6] };
  b.segments['Z>C'] = { c: [[0.18, 0.05], b.segments['C>D'].c[0]], d: [0, 5.6] };
  return b;
}

describe('station rank', () => {
  it('ranks a station by how many corridors touch it', () => {
    expect(stationRank('KYA', CORRIDORS)).toBe('junction');     // Kroya: three ways out
    expect(stationRank('MRI', CORRIDORS)).toBe('junction');     // Manggarai: four
    expect(stationRank('SMT', CORRIDORS)).toBe('terminus');     // Semarang Tawang: runs end there
    expect(stationRank('KLM', CORRIDORS)).toBe('terminus');     // Kalimas: the end of the line
    expect(stationRank('TES', CORRIDORS)).toBe('other');        // Tandes: a through station
  });

  it('counts the lines out of a station by the stations they reach, routing points aside', () => {
    const corridors = corridorsOf(branched());
    expect(stationRank('C', corridors)).toBe('junction');        // to B, D and Z
    expect(stationRank('B', corridors)).toBe('other');           // B>C and B>C@east are one way
    expect(stationRank('A', corridors)).toBe('terminus');        // runs start there
    expect(stationRank('Z', corridors)).toBe('terminus');        // track ends there
  });

  it('does not count a run that skips a station as a line of its own', () => {
    // Andir, Cicayur, Cakung and Kranji: some runs' timetables leave out the
    // station next door, so their segment library has a direct segment past
    // it, the same track as the two segments either side of that station.
    for (const code of ['AND', 'CC', 'CUK', 'KRI']) expect(stationRank(code, CORRIDORS), code).not.toBe('junction');
    for (const code of ['KYA', 'MRI', 'JNG']) expect(stationRank(code, CORRIDORS), code).toBe('junction');
  });

  it('drops a direct segment as long as the way through the station it skips', () => {
    const skip = (km: number) => {
      const b = bundleOf([EXPRESS(), LOCAL()]);
      // A to C without B: the same 20 km of track as A>B and B>C, or a chord.
      b.segments['A>C'] = { c: [b.segments['A>B'].c[0], b.segments['B>C'].c[2]], d: [0, km] };
      return corridorsOf(b);
    };
    expect(stationRank('C', skip(20.04))).toBe('other');
    expect([...skip(20.04).neighbours.get('A')!]).toEqual(['B']);
    // A chord 2 km shorter is a line of its own.
    expect(stationRank('C', skip(18))).toBe('junction');
    expect([...skip(18).neighbours.get('A')!].sort()).toEqual(['B', 'C']);
  });

  it('keeps the island view to a hundred-odd stations', () => {
    const major = Object.keys(REAL.stops).filter((code) => stationRank(code, CORRIDORS) !== 'other');
    expect(major.length).toBeGreaterThan(80);
    expect(major.length).toBeLessThan(150);
  });
});

describe('station dots', () => {
  const fc = stationFeatures(NET, CORRIDORS);
  const dots = (code: string) => fc.features.filter((f) => f.properties.code === code);

  it('draws a dot at each routing point a station\'s trains stop at, under one name', () => {
    expect(dots('SLO')).toHaveLength(2);    // Solo Balapan: 80 and 66 trains (the Bandara SMO stop at the platforms)
    expect(dots('BBG')).toHaveLength(2);    // Brumbung: 9 and 8
    expect(dots('CNP')).toHaveLength(2);    // Cirebon Prujakan: 25 and 20
    for (const code of ['SLO', 'BBG', 'CNP']) {
      expect(new Set(dots(code).map((f) => f.properties.name)).size).toBe(1);
      expect(dots(code).filter((f) => f.properties.label)).toHaveLength(1);
    }
    const split = new Set(['SLO', 'BBG', 'CNP']);
    for (const code of Object.keys(REAL.stops)) if (!split.has(code)) expect(dots(code)).toHaveLength(1);
  });

  it('labels the dot where most of a station\'s trains stop', () => {
    const [labelled] = dots('SLO').filter((f) => f.properties.label);
    const at = NET.stationPositions.get('SLO')!;
    expect(labelled.geometry.coordinates).toEqual([at.lon, at.lat]);
  });

  it('puts every dwelling train on a dot of its station', () => {
    const at = new Map<string, Set<string>>();
    for (const f of fc.features) {
      const key = f.properties.code;
      if (!at.has(key)) at.set(key, new Set());
      at.get(key)!.add(f.geometry.coordinates.join(','));
    }
    let checked = 0;
    for (const t of REAL.trips) {
      t.k.forEach((k, i) => {
        if (!isStop(k)) return;
        const p = i < t.g.length ? REAL.segments[t.g[i]].c[0] : REAL.segments[t.g[i - 1]].c.at(-1)!;
        expect(at.get(k[3])!.has(p.join(',')), `${t.n} at ${k[3]}`).toBe(true);
        checked += 1;
      });
    }
    expect(checked).toBeGreaterThan(25000);
  });

  it('draws a minority routing point as a dot of its own on a hand-built station', () => {
    const b = bundleOf([
      trip('4', ['B>C@east', 'C@east>D'], [[0, 0, 0, 'B', STOP], [600, 660, 10.5, 'C', STOP], [1260, 1260, 20, 'D', STOP]]),
      LOCAL(),
      trip('5', LOCAL().g, LOCAL().k),
    ]);
    const net = buildNetwork(b);
    const c = stationFeatures(net, corridorsOf(b)).features.filter((f) => f.properties.code === 'C');
    expect(c.map((f) => f.geometry.coordinates)).toEqual([b.segments['C>D'].c[0], b.segments['C@east>D'].c[0]]);
    expect(c.map((f) => f.properties.label)).toEqual([true, false]);
  });

  it('draws a station only passed through as one dot, wherever its trains pass', () => {
    const other = trip('4', ['A>B', 'B>C@east', 'C@east>D'], [
      [0, 0, 0, 'A', STOP], [600, 600, 10, 'B', PASS], [1200, 1200, 20.5, 'C', PASS], [1800, 1800, 30, 'D', STOP],
    ]);
    const b = bundleOf([EXPRESS(), other]);
    const c = stationFeatures(buildNetwork(b), corridorsOf(b)).features.filter((f) => f.properties.code === 'C');
    expect(c).toHaveLength(1);
  });
});

describe('what shows at which zoom', () => {
  const feature = (rank: string, region = '', label = true) => ({
    type: 1 as const,
    properties: { rank, region, label },
    geometry: [],
  });
  const shows = (filter: unknown, zoom: number, f: ReturnType<typeof feature>) =>
    featureFilter(filter as never, 'layers[0].filter').filter({ zoom }, f as never);

  it('shows only termini and junctions on the island below zoom 9, and every station from it', () => {
    const island = stationFilter(new Set(), false);
    expect(shows(island, 7, feature('junction'))).toBe(true);
    expect(shows(island, 7, feature('terminus'))).toBe(true);
    expect(shows(island, 7, feature('other'))).toBe(false);
    expect(shows(island, 9, feature('other'))).toBe(true);
  });

  it('keeps a region\'s stations to its own, from zoom 9, as before', () => {
    const surabaya = stationFilter(new Set(['surabaya']), false);
    expect(shows(surabaya, 8, feature('junction', 'surabaya'))).toBe(false);
    expect(shows(surabaya, 9, feature('other', 'surabaya'))).toBe(true);
    expect(shows(surabaya, 12, feature('junction', 'bandung'))).toBe(false);
  });

  it('labels one dot per station', () => {
    const labels = stationFilter(new Set(), true);
    expect(shows(labels, 10, feature('other', '', true))).toBe(true);
    expect(shows(labels, 10, feature('other', '', false))).toBe(false);
  });
});

describe('the station labels', () => {
  it('places the labels of termini and junctions before the others', () => {
    // A stand-in for the map that keeps the layers it is given.
    const layers = new Map<string, { layout: Record<string, unknown> }>();
    const map = { addSource: () => undefined, addLayer: (l: { id: string; layout: Record<string, unknown> }) => layers.set(l.id, l) };
    addStationLayers(map as never, NET);
    const spec = (latest as unknown as { layout_symbol: Record<string, never> }).layout_symbol['symbol-sort-key'];
    const key = expression.normalizePropertyExpression(
      layers.get(STATION_LABEL_LAYER)!.layout['symbol-sort-key'] as never,
      'symbol-sort-key',
      spec,
    );
    const sortKey = (rank: string) => key.evaluate({ zoom: 10 }, { type: 1, properties: { rank }, geometry: [] } as never);
    // MapLibre places a lower sort key first, and it keeps its place in a collision.
    expect(sortKey('junction')).toBeLessThan(sortKey('other'));
    expect(sortKey('terminus')).toBeLessThan(sortKey('other'));
  });
});

describe('estimated stations', () => {
  it('flags the dots of a station whose position is estimated, and no other', () => {
    const features = stationFeatures(NET, CORRIDORS).features;
    const flagged = new Set(features.filter((f) => f.properties.estimated).map((f) => f.properties.code));
    const expected = new Set(Object.entries(REAL.stops).filter(([, s]) => s.e).map(([code]) => code));
    expect(expected.size).toBe(11);
    expect(flagged).toEqual(expected);
    expect(flagged.has('KAT')).toBe(true);
    expect(flagged.has('MRI')).toBe(false);
  });

  it('labels an estimated station with the mark an estimated time carries', () => {
    const layers = new Map<string, { layout: Record<string, unknown> }>();
    const map = { addSource: () => undefined, addLayer: (l: { id: string; layout: Record<string, unknown> }) => layers.set(l.id, l) };
    addStationLayers(map as never, NET);
    const spec = (latest as unknown as { layout_symbol: Record<string, never> }).layout_symbol['text-field'];
    const field = expression.normalizePropertyExpression(
      layers.get(STATION_LABEL_LAYER)!.layout['text-field'] as never,
      'text-field',
      spec,
    );
    const text = (name: string, estimated: boolean) =>
      String(field.evaluate({ zoom: 10 }, { type: 1, properties: { name, estimated }, geometry: [] } as never));
    expect(text('Karet', true)).toBe('≈ Karet');
    expect(text('Manggarai', false)).toBe('Manggarai');
  });
});
