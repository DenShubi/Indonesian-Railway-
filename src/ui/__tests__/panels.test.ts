import { describe, expect, it } from 'vitest';
import { assembleShape, buildNetwork, type Bundle } from '../../data/bundle';
import { isEstimated, isStop } from '../../data/bundle';
import { DAY, EST, EXPRESS, LOCAL, REAL, STOP, bundleOf, realTrip, trip } from '../../data/__tests__/fixtures';
import { isShown, trainAt } from '../../sim/trains';
import { renderStationPanel } from '../stationPanel';
import { tooltipMarkup } from '../tooltip';
import { ESTIMATE_NOTE, POSITION_NOTE } from '../times';
import { renderNotRunning, renderTrainPanel } from '../trainPanel';
import { renderLinePanel } from '../linePanel';
import { View } from '../view';

/** The run numbers a departures board lists. */
function board(html: string): string[] {
  return [...html.matchAll(/data-trip="([^"]*)"/g)].map((m) => m[1]);
}

/** A board's count of the stops made there in a day. */
function stopsADay(n: number): string {
  if (n === 0) return 'No train stops here';
  return n === 1 ? '1 stop a day' : `${n} stops a day`;
}

/** How many times are marked estimated. */
function marks(html: string): number {
  return html.split('≈&nbsp;').length - 1;
}

/** The route diagram's rows, as markup. */
function rows(html: string): string[] {
  return [...html.matchAll(/<li class="tl[^"]*">(.*?)<\/li>/g)].map((m) => m[1]);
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
    expect(html).toContain('<span class="tip-k">Next stop</span><span>Delta</span>');
    expect(html).not.toContain('Bravo');
  });

  it('names a local\'s next stop as the next keyframe', () => {
    const b = bundleOf([LOCAL()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 630)!;
    expect(tooltipMarkup(b, state)).toContain('<span class="tip-k">Next stop</span><span>Charlie</span>');
  });

  it("marks the previous stop's time when it is estimated", () => {
    // Under way from Charlie, whose time is estimated, to Delta.
    const b = bundleOf([LOCAL()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 1500)!;
    const html = tooltipMarkup(b, state);
    expect(html).toContain('<span class="tip-k">Last stop</span><span>Charlie</span><span class="muted">≈&nbsp;00:22</span>');
    expect(html).toContain('<span class="tip-k">Next stop</span><span>Delta</span><span>00:32</span>');
  });

  it('badges a run with its own category and marks an estimated time', () => {
    const b = bundleOf([trip('9', LOCAL().g, LOCAL().k, { c: 'Barang' })]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 630)!;
    const html = tooltipMarkup(b, state);
    expect(html).toContain('<span class="badge">Barang</span>');
    expect(html).not.toContain('Commuter');
    expect(html).toContain('<span>Charlie</span><span class="muted">≈&nbsp;00:21</span>');
    // Under way to Charlie, too.
    const moving = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 700)!;
    expect(tooltipMarkup(b, moving)).toContain('<span class="tip-k">Next stop</span><span>Charlie</span><span class="muted">≈&nbsp;00:21</span>');
  });
});

describe('the train panel', () => {
  const NET = buildNetwork(REAL);
  const stateOf = (n: string, time: number) => {
    const t = realTrip(n);
    const state = trainAt(t, assembleShape(REAL, t), time);
    if (!state) throw new Error(`${n} is not running at ${time}`);
    return state;
  };

  it('lists only stops in the route diagram', () => {
    // KA 1 Anggrek runs through Tandes, its first station out of Surabaya Pasarturi.
    const html = renderTrainPanel(NET, stateOf('1', 29700), 29700, false);
    expect(html).not.toContain('Tandes');
    expect(diagram(html).map(([name]) => name)).toEqual(
      realTrip('1').k.filter(isStop).map((k) => REAL.stops[k[3]].n),
    );
  });

  it('leaves an express\'s passes out of the diagram', () => {
    const b = bundleOf([EXPRESS()]);
    const express = b.trips[0];
    const html = renderTrainPanel(buildNetwork(b), trainAt(express, assembleShape(b, express), 900)!, 900, false);
    expect(diagram(html)).toEqual([['Alpha', true], ['Delta', false]]);
  });

  it('marks a stop done once left, and the one stood at while dwelling', () => {
    const b = bundleOf([LOCAL()]);
    const net = buildNetwork(b);
    const local = b.trips[0];
    const at = (time: number) => diagram(renderTrainPanel(net, trainAt(local, assembleShape(b, local), time)!, time, false));
    expect(at(630)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
    expect(at(900)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
    expect(at(1290)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', true], ['Delta', false]]);
  });

  it('marks an estimated time as estimated', () => {
    // KA 1000, a Bogor line run, prints no time at Tebet and the other small stops.
    const html = renderTrainPanel(NET, stateOf('1000', 19000), 19000, false);
    expect(html).toContain('≈');
    const marked = rows(html).map((row) => row.includes('≈'));
    expect(marked).toEqual(realTrip('1000').k.filter(isStop).map(isEstimated));
    expect(marked.filter(Boolean)).toHaveLength(8);
    expect(html.split(ESTIMATE_NOTE)).toHaveLength(2);   // explained once
  });

  it('marks exactly the estimated rows, in the muted style', () => {
    const b = bundleOf([LOCAL()]);
    const local = b.trips[0];
    const html = renderTrainPanel(buildNetwork(b), trainAt(local, assembleShape(b, local), 630)!, 630, false);
    expect(rows(html).map((row) => row.includes('≈'))).toEqual([false, false, true, false]);
    expect(rows(html)[2]).toContain('<span class="muted">≈&nbsp;00:21</span>');
    // Under way from Bravo, the next stop is Charlie, whose time is estimated:
    // the status line says so too.
    const moving = renderTrainPanel(buildNetwork(b), trainAt(local, assembleShape(b, local), 700)!, 700, false);
    expect(moving).toContain('<span class="overline">Next stop</span>');
    expect(moving).toMatch(/<strong>Charlie<\/strong> <span class="t"><span class="muted">≈&nbsp;00:21<\/span>/);
  });

  it('puts no mark and no explanation on a run whose times are all printed', () => {
    const b = bundleOf([EXPRESS()]);
    const express = b.trips[0];
    const html = renderTrainPanel(buildNetwork(b), trainAt(express, assembleShape(b, express), 900)!, 900, false);
    expect(html).not.toContain('≈');
    expect(html).not.toContain(ESTIMATE_NOTE);
  });

  it('badges a run with its own category', () => {
    expect(renderTrainPanel(NET, stateOf('1', 29700), 29700, false)).toContain('<span class="badge">Argo</span>');
    expect(renderTrainPanel(NET, stateOf('1000', 19000), 19000, false)).toContain(
      '<span class="badge">Commuter Line Daop 1 Jak</span>',
    );
    const b = bundleOf([trip('9', LOCAL().g, LOCAL().k, { c: 'Barang' })]);
    const freight = b.trips[0];
    const html = renderTrainPanel(buildNetwork(b), trainAt(freight, assembleShape(b, freight), 630)!, 630, false);
    expect(html).toContain('<span class="badge">Barang</span>');
    expect(html).not.toContain('Commuter');
  });
});

describe('the departures board', () => {
  const regular = LOCAL();
  const fakultatif = trip('F2', regular.g, regular.k.map((k) => [k[0] + 60, k[1] + 60, k[2], k[3], k[4]]), { f: true });
  const net = buildNetwork(bundleOf([regular, fakultatif]));

  it('leaves out FAKULTATIF runs, as the map does, unless they are shown', () => {
    expect(board(renderStationPanel(net, 'B', 0))).toEqual(['2']);
    expect(renderStationPanel(net, 'B', 0)).toContain('1 stop a day');
    expect(board(renderStationPanel(net, 'B', 0, (t) => isShown(t, { fakultatif: true })))).toEqual(['2', 'F2']);
  });

  it('lists no FAKULTATIF run at any real station by default', () => {
    // 1,175 FAKULTATIF calls at 194 stations, none of them drawn by default.
    const real = buildNetwork(REAL);
    let hidden = 0;
    for (const [code, calls] of real.callsByStop) {
      const html = renderStationPanel(real, code, 0);
      const listed = new Set(board(html));
      expect(html).toContain(stopsADay(calls.filter((call) => !call.trip.f).length));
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

  describe('with more calls than it lists', () => {
    // Twelve locals a quarter of an hour apart; the last two estimated at Bravo.
    const runs = Array.from({ length: 12 }, (_, i) =>
      trip(`L${i}`, LOCAL().g, LOCAL().k.map((k, j) => [k[0] + 900 * i, k[1] + 900 * i, k[2], k[3], j === 1 && i >= 10 ? EST : STOP])),
    );
    const html = renderStationPanel(buildNetwork(bundleOf(runs)), 'B', 0);

    it('lists the next ten', () => {
      expect(board(html)).toEqual(['L0', 'L1', 'L2', 'L3', 'L4', 'L5', 'L6', 'L7', 'L8', 'L9']);
      expect(html).toContain('12 stops a day');
    });

    it('explains the estimate mark only when a listed time carries it', () => {
      expect(html).not.toContain('≈');
      expect(html).not.toContain(ESTIMATE_NOTE);
      // Later, one of the estimated calls is among the ten.
      const later = renderStationPanel(buildNetwork(bundleOf(runs)), 'B', 900);
      expect(board(later)).toContain('L10');
      expect(later.split(ESTIMATE_NOTE)).toHaveLength(2);
    });
  });

  it('marks a station whose position is estimated, and says why, once', () => {
    const real = buildNetwork(REAL);
    const karet = renderStationPanel(real, 'KAT', 8 * 3600);
    expect(karet).toContain('<span class="muted">≈</span> Karet');
    expect(karet.split(POSITION_NOTE)).toHaveLength(2);
    const manggarai = renderStationPanel(real, 'MRI', 8 * 3600);
    expect(manggarai).not.toContain(POSITION_NOTE);
    expect(manggarai).not.toContain('<span class="muted">≈</span> Manggarai');
  });

  it('marks an estimated departure and explains the mark once', () => {
    const b = bundleOf([LOCAL(), trip('3', LOCAL().g, LOCAL().k.map((k) => [k[0] + 900, k[1] + 900, k[2], k[3], k[4]]))]);
    const html = renderStationPanel(buildNetwork(b), 'C', 0);
    expect(marks(html)).toBe(2);
    expect(html).toContain('<span class="muted">≈&nbsp;00:22</span>');
    expect(html.split(ESTIMATE_NOTE)).toHaveLength(2);
    expect(renderStationPanel(buildNetwork(b), 'B', 0)).not.toContain('≈');
  });
});

describe('bundle text in the markup', () => {
  // Every name, number and category the panels print comes from the bundle.
  const RAW = '<&">';
  const SAFE = '&#60;&#38;&#34;&#62;';

  /** The local on R, every piece of its text ending in RAW. */
  function marked(): Bundle {
    const local = LOCAL();
    const b = bundleOf([trip(`2${RAW}`, local.g, local.k, { c: `Argo${RAW}`, h: `Delta${RAW}` })]);
    for (const stop of Object.values(b.stops)) stop.n += RAW;
    b.routes['R'] = { ...b.routes['R'], name: `Route${RAW}`, c: `Argo${RAW}`, color: `#123456${RAW}` };
    return b;
  }
  const b = marked();
  const net = buildNetwork(b);
  const local = b.trips[0];
  const at = (time: number) => trainAt(local, assembleShape(b, local), time)!;

  function escaped(html: string, texts: string[]): void {
    expect(html).not.toContain(RAW);
    for (const text of texts) expect(html, text).toContain(`${text}${SAFE}`);
  }

  it('escapes it in the train panel', () => {
    escaped(renderTrainPanel(net, at(700), 700, false), ['Alpha', 'Bravo', 'Charlie', 'Route', 'Argo', 'Delta', '2', '#123456']);
    escaped(renderTrainPanel(net, at(630), 630, false), ['Bravo']);   // "At Bravo"
  });

  it('escapes it in the departures board', () => {
    escaped(renderStationPanel(net, 'B', 0), ['Bravo', 'Route', 'Delta', '2', '#123456']);
    escaped(renderStationPanel(net, 'D', 0), ['Delta']);   // "terminates (Delta)"
  });

  it('escapes it in the tooltip', () => {
    escaped(tooltipMarkup(b, at(630)), ['Bravo', 'Charlie', 'Route', 'Argo', 'Delta', '2']);
    escaped(tooltipMarkup(b, at(700)), ['Bravo', 'Charlie']);
  });

  it('escapes it in the lines panel', () => {
    const view = new View(net);
    // A category of no known family is listed under its own name.
    escaped(renderLinePanel(net, view, new Map()), ['Route', 'Argo', '#123456']);
  });

  it('escapes it on the card of a train not running', () => {
    escaped(renderNotRunning(`2${RAW}`), ['2']);
  });
});
