import { describe, expect, it } from 'vitest';
import { contrast } from '../color';
import { GROUND } from '../basemap';
import type { Bundle, BundleTrip } from '../../data/bundle';
import { EXPRESS, LOCAL, REAL, STOP, bundleOf, trip } from '../../data/__tests__/fixtures';
import {
  CATEGORY_PRIORITY,
  casingColor,
  isLineView,
  segmentColor,
  trackFeatures,
  visibleSegments,
} from '../trackLayer';

const COLORS = REAL.categories;
const COMMUTER = 'Commuter Line Daop 1 Jak';
const ALL = new Set(Object.keys(REAL.routes));

/** Two routes on A-B-C-D: an Argo express on R and a commuter local on L. */
function twoRoutes(extra: BundleTrip[] = []): Bundle {
  return bundleOf([EXPRESS(), trip('2', LOCAL().g, LOCAL().k, { r: 'L', c: 'Commuter Line' }), ...extra]);
}

describe('segment colour', () => {
  it('gives a shared segment the highest-priority category colour', () => {
    expect(segmentColor(new Set(['Barang', COMMUTER]), COLORS)).toBe(COLORS[COMMUTER]);
    expect(segmentColor(new Set(['Ekonomi Lokal', 'Argo', 'Bandara YIA']), COLORS)).toBe(COLORS['Argo']);
    expect(segmentColor(new Set(['Bandara YIA', 'Ekonomi Lokal']), COLORS)).toBe(COLORS['Ekonomi Lokal']);
  });

  it('ranks commuter, then intercity, local, airport, and freight last', () => {
    const family = (c: string) =>
      c.startsWith('Commuter Line Daop') ? 0
        : ['Argo', 'Eksekutif', 'Eksekutif Campuran', 'Ekonomi Jarak Jauh'].includes(c) ? 1
          : c.startsWith('Ekonomi Lokal') ? 2
            : c === 'Barang' ? 4 : 3;
    const families = CATEGORY_PRIORITY.map(family);
    expect(families).toEqual([...families].sort());
    expect(CATEGORY_PRIORITY[CATEGORY_PRIORITY.length - 1]).toBe('Barang');
  });

  it('knows every category the bundle has', () => {
    expect([...CATEGORY_PRIORITY].sort()).toEqual(Object.keys(COLORS).sort());
  });

  it('draws freight-only track in the neutral grey', () => {
    expect(segmentColor(new Set(['Barang']), COLORS)).toBe(COLORS['Barang']);
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(COLORS['Barang'].slice(i, i + 2), 16));
    expect(Math.max(r, g, b) - Math.min(r, g, b)).toBeLessThan(16);
  });
});

describe('visible segments', () => {
  it('hides a segment only when no visible run uses it', () => {
    expect(visibleSegments(REAL, new Set())).toHaveLength(0);
    expect(visibleSegments(REAL, ALL).length).toBeGreaterThan(900);
    const b = twoRoutes([trip('3', ['B>C@east'], [[0, 0, 0, 'B', STOP], [600, 600, 10.5, 'C', STOP]], { r: 'L', c: 'Commuter Line' })]);
    expect(visibleSegments(b, new Set(['R'])).map((s) => s.key)).toEqual(['A>B', 'B>C', 'C>D']);
    expect(visibleSegments(b, new Set(['L'])).map((s) => s.key)).toEqual(['A>B', 'B>C', 'C>D', 'B>C@east']);
  });

  it('carries the categories and routes of the visible runs on each segment', () => {
    const [ab] = visibleSegments(twoRoutes(), new Set(['R', 'L']));
    expect(ab.key).toBe('A>B');
    expect([...ab.categories].sort()).toEqual(['Argo', 'Commuter Line']);
    expect([...ab.routes].sort()).toEqual(['L', 'R']);
    const [only] = visibleSegments(twoRoutes(), new Set(['R']));
    expect([...only.categories]).toEqual(['Argo']);
  });

  it('leaves out a FAKULTATIF run unless asked, as the trains do', () => {
    const b = bundleOf([trip('1F', EXPRESS().g, EXPRESS().k, { f: true })]);
    expect(visibleSegments(b, new Set(['R']))).toHaveLength(0);
    expect(visibleSegments(b, new Set(['R']), { fakultatif: true })).toHaveLength(3);
  });

  it('counts a segment and its reverse as one piece of track', () => {
    const back = trip('4', ['C>B'], [[0, 0, 0, 'C', STOP], [600, 600, 10, 'B', STOP]], { r: 'L', c: 'Commuter Line' });
    const b = bundleOf([EXPRESS(), back]);
    b.segments['C>B'] = { c: [...b.segments['B>C'].c].reverse(), d: b.segments['B>C'].d };
    const byKey = new Map(visibleSegments(b, new Set(['R', 'L'])).map((s) => [s.key, s]));
    expect([...byKey.get('B>C')!.categories].sort()).toEqual(['Argo', 'Commuter Line']);
    expect([...byKey.get('C>B')!.categories].sort()).toEqual(['Argo', 'Commuter Line']);
    expect(byKey.has('A>B') && !byKey.has('D>C')).toBe(true);
  });
});

describe('the track features', () => {
  it('draws one feature per segment, coloured by category on the island', () => {
    const fc = trackFeatures(REAL, ALL);
    const keys = fc.features.map((f) => f.properties.segment);
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys.length).toBe(visibleSegments(REAL, ALL).length);
    const colors = new Set(fc.features.map((f) => f.properties.color));
    for (const color of colors) expect(Object.values(COLORS)).toContain(color);
  });

  it('shares each segment\'s coordinates rather than copying them', () => {
    const f = trackFeatures(REAL, ALL).features[0];
    expect(f.geometry.coordinates).toBe(REAL.segments[f.properties.segment].c);
  });

  it('keeps a region\'s own line colours when that region is selected', () => {
    const surabaya = new Set(Object.keys(REAL.routes).filter((id) => REAL.routes[id].g === 'surabaya'));
    expect(isLineView(REAL, surabaya)).toBe(true);
    expect(isLineView(REAL, ALL)).toBe(false);
    const lineColors = new Set([...surabaya].map((id) => REAL.routes[id].color));
    const fc = trackFeatures(REAL, surabaya);
    expect(fc.features.length).toBeGreaterThan(50);
    for (const f of fc.features) expect(lineColors).toContain(f.properties.color);
    // Dhoho alone on its own track keeps its own colour.
    const dhoho = Object.keys(REAL.routes).find((id) => REAL.routes[id].name === 'Commuter Line Dhoho')!;
    const own = trackFeatures(REAL, new Set([dhoho]));
    expect(new Set(own.features.map((f) => f.properties.color))).toEqual(new Set([REAL.routes[dhoho].color]));
  });

  it('gives a selected single line its own colour, published or not', () => {
    const argo = Object.keys(REAL.routes).find((id) => REAL.routes[id].c === 'Argo')!;
    expect(isLineView(REAL, new Set([argo]))).toBe(true);
    const fc = trackFeatures(REAL, new Set([argo]));
    expect(new Set(fc.features.map((f) => f.properties.color))).toEqual(new Set([REAL.routes[argo].color]));
  });

  it('draws track shared by two of a region\'s lines in the busier one\'s colour, both ways', () => {
    const b = twoRoutes();
    b.routes['M'] = { name: 'Other', color: '#335577', c: 'Commuter Line', g: 'surabaya' };
    b.routes['L'] = { ...b.routes['L'], g: 'surabaya' };
    b.trips.push(trip('5', ['A>B'], [[0, 0, 0, 'A', STOP], [600, 600, 10, 'B', STOP]], { r: 'M', c: 'Commuter Line' }));
    b.trips.push(trip('6', ['A>B'], [[0, 0, 0, 'A', STOP], [600, 600, 10, 'B', STOP]], { r: 'M', c: 'Commuter Line' }));
    const fc = trackFeatures(b, new Set(['L', 'M']));
    const ab = fc.features.find((f) => f.properties.segment === 'A>B')!;
    expect(ab.properties.color).toBe('#335577');
    expect(fc.features.find((f) => f.properties.segment === 'B>C')!.properties.color).toBe(b.routes['L'].color);
  });
});

describe('the casing', () => {
  const LAND = GROUND.land;

  it('leaves a colour that holds 3:1 on the land in the white casing', () => {
    expect(casingColor('#2378c2')).toBeNull();
  });

  it('rings a published line under 3:1 in a darker shade of itself that holds it', () => {
    const jenggala = '#E9A13B';
    expect(contrast(jenggala, LAND)).toBeLessThan(2);
    const casing = casingColor(jenggala)!;
    expect(casing).not.toBeNull();
    expect(contrast(casing, LAND)).toBeGreaterThanOrEqual(3);
    // The same hue: darker in linear light, channel for channel in proportion.
    const lin = (hex: string) =>
      [1, 3, 5].map((i) => {
        const c = parseInt(hex.slice(i, i + 2), 16) / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
    const [r0, g0] = lin(jenggala);
    const [r1, g1] = lin(casing);
    expect(r1 / g1).toBeCloseTo(r0 / g0, 1);
  });

  it('gives every line the island draws either 3:1 on the land or a casing that has it', () => {
    const colors = [...Object.values(REAL.routes).map((r) => r.color), ...Object.values(COLORS)];
    const cased: string[] = [];
    for (const color of colors) {
      const casing = casingColor(color);
      if (casing) {
        cased.push(color.toUpperCase());
        expect(contrast(casing, LAND)).toBeGreaterThanOrEqual(3);
      } else {
        expect(contrast(color, LAND)).toBeGreaterThanOrEqual(3);
      }
    }
    expect(cased.sort()).toEqual(['#27A567', '#2E9BD6', '#6AA84F', '#E9A13B']);
  });

  it('puts the casing on the feature that needs it', () => {
    const jenggala = Object.keys(REAL.routes).find((id) => REAL.routes[id].name === 'Commuter Line Jenggala')!;
    const fc = trackFeatures(REAL, new Set([jenggala]));
    for (const f of fc.features) expect(f.properties.casing).toBe(casingColor('#E9A13B'));
    for (const f of trackFeatures(REAL, ALL).features) expect(f.properties.casing).toBe('');
  });
});
