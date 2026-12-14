import { describe, expect, it } from 'vitest';
import { REAL } from '../../data/__tests__/fixtures';
import { brighten, contrast } from '../color';

/** The dark map's land, which the lifted colours are drawn on. */
const NIGHT_LAND = '#1a1d22';

describe('brighten', () => {
  it('leaves a colour already that light as it is', () => {
    expect(brighten('#ffffff')).toBe('#ffffff');
    expect(brighten('#E9A13B')).toBe('#e9a13b');
  });

  it('lifts every route colour to stand 5:1 on the dark land', () => {
    for (const route of Object.values(REAL.routes)) {
      const night = brighten(route.color);
      expect(night, route.name).toMatch(/^#[0-9a-f]{6}$/);
      expect(contrast(night, NIGHT_LAND), route.name).toBeGreaterThanOrEqual(5);
    }
  });

  it("keeps a colour's hue: a red stays a red", () => {
    const night = brighten('#b52323');
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(night.slice(i, i + 2), 16));
    expect(r).toBeGreaterThan(g);
    expect(r).toBeGreaterThan(b);
  });
});
