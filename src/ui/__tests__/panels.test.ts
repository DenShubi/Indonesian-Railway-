import { describe, expect, it } from 'vitest';
import { assembleShape, buildNetwork } from '../../data/bundle';
import { DAY, EXPRESS, LOCAL, REAL, STOP, bundleOf, trip } from '../../data/__tests__/fixtures';
import { trainAt } from '../../sim/trains';
import { renderStationPanel } from '../stationPanel';
import { tooltipMarkup } from '../tooltip';
import { renderTrainPanel } from '../trainPanel';

/** The run numbers a departures board lists. */
function board(html: string): string[] {
  return [...html.matchAll(/data-trip="([^"]*)"/g)].map((m) => m[1]);
}

/** The route diagram's rows, name and whether each is marked done. */
function diagram(html: string): [string, boolean][] {
  return [...html.matchAll(/<li class="tl([^"]*)">.*?<span class="tl-name">([^<]*)<\/span>/g)].map(
    (m) => [m[2], m[1].includes('is-done')],
  );
}

describe('the tooltip', () => {
  it('names the next stop, not the next station run through', () => {
    // Standing at A, the express's next keyframes are its passes at B and C.
    const b = bundleOf([EXPRESS()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 0)!;
    expect(state.dwelling).toBe(true);
    const html = tooltipMarkup(b, state);
    expect(html).toContain('Next stop:</span> Delta');
    expect(html).not.toContain('Bravo');
  });

  it('names a local\'s next stop as the next keyframe', () => {
    const b = bundleOf([LOCAL()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 630)!;
    expect(tooltipMarkup(b, state)).toContain('Next stop:</span> Charlie');
  });
});

describe('the train panel', () => {
  it('marks a pass done only once the train has run through it', () => {
    const b = bundleOf([EXPRESS()]);
    const net = buildNetwork(b);
    const express = b.trips[0];
    const at = (time: number) => diagram(renderTrainPanel(net, trainAt(express, assembleShape(b, express), time)!, time, false));
    expect(at(300)).toEqual([['Alpha', true], ['Bravo', false], ['Charlie', false], ['Delta', false]]);
    expect(at(900)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
    expect(at(1500)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', true], ['Delta', false]]);
  });

  it('marks a stop done once left, and the one stood at while dwelling', () => {
    const b = bundleOf([LOCAL()]);
    const net = buildNetwork(b);
    const local = b.trips[0];
    const at = (time: number) => diagram(renderTrainPanel(net, trainAt(local, assembleShape(b, local), time)!, time, false));
    expect(at(630)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
    expect(at(900)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
  });
});

describe('the departures board', () => {
  const regular = LOCAL();
  const fakultatif = trip('F2', regular.g, regular.k.map((k) => [k[0] + 60, k[1] + 60, k[2], k[3], k[4]]), { f: true });
  const net = buildNetwork(bundleOf([regular, fakultatif]));

  it('leaves out FAKULTATIF runs, as the map does, unless they are shown', () => {
    expect(board(renderStationPanel(net, 'B', 0))).toEqual(['2']);
    expect(renderStationPanel(net, 'B', 0)).toContain('1 scheduled calls per day');
    expect(board(renderStationPanel(net, 'B', 0, { fakultatif: true }))).toEqual(['2', 'F2']);
  });

  it('lists no FAKULTATIF run at any real station by default', () => {
    // 1,175 FAKULTATIF calls at 194 stations, none of them drawn by default.
    const real = buildNetwork(REAL);
    let hidden = 0;
    for (const [code, calls] of real.callsByStop) {
      const html = renderStationPanel(real, code, 0);
      const listed = new Set(board(html));
      expect(html).toContain(`${calls.filter((call) => !call.trip.f).length} scheduled calls per day`);
      for (const call of calls) {
        if (call.trip.f) {
          hidden += 1;
          expect(listed.has(call.trip.n)).toBe(false);
        }
      }
    }
    expect(hidden).toBe(1175);
  });

  it('reads forward from now, wrapping past midnight', () => {
    // Kalitidu's four freight calls, two of them next-day times of multi-day runs:
    // 2530 at 15:53, 2524 at 26:48 (02:48), 2528 at 35:20 (11:20), 2526 at 38:52 (14:52).
    const real = buildNetwork(REAL);
    expect(board(renderStationPanel(real, 'KIT', 3 * 3600))).toEqual(['2528', '2526', '2530', '2524']);
    expect(board(renderStationPanel(real, 'KIT', 12 * 3600))).toEqual(['2526', '2530', '2524', '2528']);
    expect(board(renderStationPanel(real, 'KIT', 15 * 3600))).toEqual(['2530', '2524', '2528', '2526']);
    expect(board(renderStationPanel(real, 'KIT', 15 * 3600 + 53 * 60))).toEqual(['2530', '2524', '2528', '2526']);
    expect(board(renderStationPanel(real, 'KIT', 15 * 3600 + 54 * 60))).toEqual(['2524', '2528', '2526', '2530']);
  });

  it('lists tomorrow\'s first calls after tonight\'s last, and today\'s small hours after both', () => {
    const at = (n: string, dep: number) =>
      trip(n, ['A>B', 'B>C'], [[dep - 600, dep - 600, 0, 'A', STOP], [dep, dep, 10, 'B', STOP], [dep + 600, dep + 600, 20, 'C', STOP]]);
    const net2 = buildNetwork(bundleOf([at('early', 6 * 3600), at('late', 23 * 3600 + 1800), at('overnight', DAY + 1200)]));
    // At 23:00: 23:30 tonight, then 00:20 (yesterday's overnight run, on its second day), then 06:00.
    expect(board(renderStationPanel(net2, 'B', 23 * 3600))).toEqual(['late', 'overnight', 'early']);
    // At 00:10 the overnight run's call at 00:20 is next, not last.
    expect(board(renderStationPanel(net2, 'B', 600))).toEqual(['overnight', 'early', 'late']);
  });
});
