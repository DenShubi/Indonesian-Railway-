import { describe, expect, it } from 'vitest';
import { buildNetwork, type Bundle } from '../../data/bundle';
import { LOCAL, REAL, STOP, bundleOf, trip } from '../../data/__tests__/fixtures';
import { View, defaultVisible } from '../view';

const NET = buildNetwork(REAL);

describe('the default view', () => {
  it('leaves fakultatif runs out of the default visible set', () => {
    // Every Ketandan run is FAKULTATIF, so its route has nothing to show by default.
    expect(NET.tripsByRoute.get('KA_BARANG_KETANDAN')!.every((t) => t.f)).toBe(true);
    expect(defaultVisible(NET).has('KA_BARANG_KETANDAN')).toBe(false);
    expect(defaultVisible(NET, null, { fakultatif: true }).has('KA_BARANG_KETANDAN')).toBe(true);
  });

  it('keeps a route with any REGULER run, whatever its FAKULTATIF ones', () => {
    // Commuter Line Bogor: 386 runs, 13 of them FAKULTATIF.
    expect(defaultVisible(NET).has('KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR')).toBe(true);
  });

  it('opens on All Java, with every route that has a REGULER run', () => {
    const view = new View(NET);
    expect(view.region).toBeNull();
    expect(view.fakultatif).toBe(false);
    const regular = NET.routeIds.filter((id) => NET.tripsByRoute.get(id)!.some((t) => !t.f));
    expect([...view.visible].sort()).toEqual(regular.sort());
    expect(view.visible.size).toBe(125);
  });

  it('shows a region\'s own lines when one is chosen', () => {
    const view = new View(NET);
    view.setRegion('surabaya');
    expect([...view.visible].sort()).toEqual([...NET.routeIdsByRegion.get('surabaya')!].sort());
    view.setRegion(null);
    expect(view.visible.size).toBe(125);
  });
});

/**
 * A regular local on route R, and on route F a FAKULTATIF run, a minute behind
 * it, by C@east: the only run on B>C@east and C@east>D.
 */
function withFakultatif(): Bundle {
  const b = bundleOf([
    LOCAL(),
    trip(
      'F',
      ['A>B', 'B>C@east', 'C@east>D'],
      [
        [60, 60, 0, 'A', STOP],
        [660, 720, 10, 'B', STOP],
        [1320, 1380, 20.5, 'C', STOP],
        [1980, 1980, 30, 'D', STOP],
      ],
      { r: 'F', f: true },
    ),
  ]);
  b.routes['F'] = { name: 'Fak', color: '#abcdef', c: 'Argo', g: '' };
  return b;
}

/** A stand-in for the map, recording what the track source is given. */
function fakeMap() {
  const data: unknown[] = [];
  const source = { setData: (d: unknown) => data.push(d) };
  return {
    data,
    map: {
      addSource: (_id: string, spec: { data: unknown }) => data.push(spec.data),
      getSource: () => source,
      getLayer: () => undefined,
      addLayer: () => undefined,
    } as never,
  };
}

function segmentsOf(collection: unknown): string[] {
  return (collection as { features: { properties: { segment: string } }[] }).features.map((f) => f.properties.segment);
}

describe('the FAKULTATIF toggle', () => {
  const net = buildNetwork(withFakultatif());

  it('is off by default, in every layer', () => {
    const view = new View(net);
    expect(view.visible.has('F')).toBe(false);
    expect(view.trains(900).map((s) => s.trip.n)).toEqual(['2']);
    expect(view.board('B', 0)).not.toContain('data-trip="F"');
    // At 00:00:30 the next departure is tomorrow's local, not the FAKULTATIF run at 00:01.
    expect(view.nextDeparture(30)?.at).toBe(0);
    const { data, map } = fakeMap();
    view.addTrack(map);
    view.drawTrack(map);
    for (const collection of data) expect(segmentsOf(collection)).not.toContain('B>C@east');
  });

  it('reaches every layer when it is turned on', () => {
    const view = new View(net);
    view.setFakultatif(true);
    expect(view.fakultatif).toBe(true);
    expect(view.visible.has('F')).toBe(true);
    expect(view.trains(900).map((s) => s.trip.n).sort()).toEqual(['2', 'F']);
    expect(view.board('B', 0)).toContain('data-trip="F"');
    expect(view.nextDeparture(30)?.at).toBe(60);
    const { data, map } = fakeMap();
    view.addTrack(map);
    view.drawTrack(map);
    expect(data).toHaveLength(2);
    for (const collection of data) expect(segmentsOf(collection)).toContain('B>C@east');
  });

  it('takes them all away again when it is turned off', () => {
    const view = new View(net);
    view.setFakultatif(true);
    view.setFakultatif(false);
    expect(view.visible.has('F')).toBe(false);
    expect(view.trains(900).map((s) => s.trip.n)).toEqual(['2']);
    expect(view.board('B', 0)).not.toContain('data-trip="F"');
    const { data, map } = fakeMap();
    view.drawTrack(map);
    expect(segmentsOf(data[0])).not.toContain('B>C@east');
  });

  it('holds FAKULTATIF runs of a shown route back too', () => {
    // On the real bundle: Commuter Line Bogor is on, its 13 FAKULTATIF runs are not.
    const view = new View(NET);
    const bogor = 'KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR';
    const fak = NET.tripsByRoute.get(bogor)!.filter((t) => t.f);
    expect(fak).toHaveLength(13);
    for (const t of fak) expect(view.shows(t)).toBe(false);
    // Drawn only once the toggle is on, though their route is on all along.
    const at = (fak[0].k[0][1] + fak[0].k[fak[0].k.length - 1][0]) / 2;
    expect(view.trains(at).map((s) => s.trip.n)).not.toContain(fak[0].n);
    view.setFakultatif(true);
    for (const t of fak) expect(view.shows(t)).toBe(true);
    expect(view.trains(at).map((s) => s.trip.n)).toContain(fak[0].n);
  });

  it('lists on the departures board only the runs of the routes switched on', () => {
    const view = new View(net);
    view.setFakultatif(true);
    expect(view.board('B', 0)).toContain('data-trip="2"');
    view.toggleRoute('R');
    // Route R's local is not drawn, so the board does not offer it.
    expect(view.trains(900).map((s) => s.trip.n)).toEqual(['F']);
    expect(view.board('B', 0)).not.toContain('data-trip="2"');
    expect(view.board('B', 0)).toContain('data-trip="F"');
    expect(view.board('B', 0)).toContain('1 scheduled calls per day');
    view.toggleRoute('F');
    expect(view.board('B', 0)).toContain('no scheduled calls');
  });

  it('does not switch back on a FAKULTATIF-only route the viewer hid', () => {
    const view = new View(net);
    view.setFakultatif(true);
    view.toggleRoute('F');
    view.setFakultatif(false);
    view.setFakultatif(true);
    expect(view.visible.has('F')).toBe(false);
    expect(view.trains(900).map((s) => s.trip.n)).toEqual(['2']);
    // Switched on again by hand, it comes and goes with the toggle once more.
    view.toggleRoute('F');
    view.setFakultatif(false);
    expect(view.visible.has('F')).toBe(false);
    view.setFakultatif(true);
    expect(view.visible.has('F')).toBe(true);
  });

  it('keeps a FAKULTATIF-only route hidden with its group, until the group is shown', () => {
    const view = new View(net);
    // Hidden while FAKULTATIF runs are off, when it is not listed.
    view.setRoutes(['R', 'F'], false);
    view.setFakultatif(true);
    expect(view.visible.has('F')).toBe(false);
    // Shown again, it is on only while it has a run to show.
    view.setFakultatif(false);
    view.setRoutes(['R', 'F'], true);
    expect([...view.visible]).toEqual(['R']);
    view.setFakultatif(true);
    expect(view.visible.has('F')).toBe(true);
  });

  it('forgets what the viewer hid when the region changes', () => {
    const view = new View(net);
    view.setFakultatif(true);
    view.toggleRoute('F');
    view.setRegion(null);
    expect(view.visible.has('F')).toBe(true);
    view.toggleRoute('F');
    view.setRegion(null);
    view.setFakultatif(false);
    view.setFakultatif(true);
    expect(view.visible.has('F')).toBe(true);
  });

  it('survives a change of region', () => {
    const view = new View(net);
    view.setFakultatif(true);
    view.setRegion('surabaya');
    view.setRegion(null);
    expect(view.fakultatif).toBe(true);
    expect(view.visible.has('F')).toBe(true);
  });
});
