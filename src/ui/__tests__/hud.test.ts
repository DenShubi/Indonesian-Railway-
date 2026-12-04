import { describe, expect, it } from 'vitest';
import raw from '../../../index.html?raw';
import { REAL } from '../../data/__tests__/fixtures';
import { boardTitle } from '../hud';

describe('the header', () => {
  it('names the island view for every train, not commuter lines', () => {
    expect(boardTitle(null)).toBe('Every Train on Java');
    expect(boardTitle(REAL.regions[0])).toBe('Surabaya Commuter Line');
  });

  it('says the same in the page title and the board before the app has loaded', () => {
    expect(raw).not.toMatch(/Commuter Lines/i);
    expect(raw).toContain(`<title>Indonesian Railway Visualizer — ${boardTitle(null)}</title>`);
    expect(raw).toContain(`<span class="hud-title">${boardTitle(null)}</span>`);
  });
});
