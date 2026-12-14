import { describe, expect, it } from 'vitest';
import { buildNetwork } from '../../data/bundle';
import { REAL } from '../../data/__tests__/fixtures';
import {
  COLLAPSE_OVER,
  FAMILIES,
  applyPanelClick,
  familyOf,
  foldKey,
  lineGroups,
  routeFamily,
  renderLinePanel,
} from '../linePanel';
import { View } from '../view';

const NET = buildNetwork(REAL);

/** The group heads a panel shows, in order, each with whether it is open. */
function heads(html: string): [string, boolean][] {
  return [...html.matchAll(/aria-expanded="(true|false)"[^>]*data-family="([^"]*)"/g)].map((m) => [m[2], m[1] === 'true']);
}

/** The routes a panel has chips for. */
function chips(html: string): string[] {
  return [...html.matchAll(/data-route="([^"]*)"/g)].map((m) => m[1]);
}

describe('category families', () => {
  it('puts every category the bundle has in one of the five families', () => {
    for (const category of Object.keys(REAL.categories)) expect(FAMILIES).toContain(familyOf(category));
  });

  it('files each category where the palette and the track priority do', () => {
    expect(familyOf('Commuter Line Daop 1 Jak')).toBe('Commuter');
    expect(familyOf('Commuter Line Daop 6 YK')).toBe('Commuter');
    for (const c of ['Argo', 'Eksekutif', 'Eksekutif Campuran', 'Ekonomi Jarak Jauh']) expect(familyOf(c)).toBe('Intercity');
    expect(familyOf('Ekonomi Lokal')).toBe('Local');
    expect(familyOf('Ekonomi Lokal (Feeder)')).toBe('Local');
    for (const c of ['Commuter Line Bandara Soetta', 'Bandara YIA', 'Bandara SMO']) expect(familyOf(c)).toBe('Airport');
    expect(familyOf('Barang')).toBe('Freight');
  });

  it('lists a local route by the Commuter Line name it rides under', () => {
    const route = (name: string, c: string) => routeFamily({ name, c });
    expect(route('Commuter Line Dhoho', 'Ekonomi Lokal')).toBe('Commuter');
    expect(route('Commuter Line Merak', 'Ekonomi Lokal')).toBe('Commuter');
    expect(route('Siliwangi', 'Ekonomi Lokal')).toBe('Local');
    expect(route('Ka Feeder', 'Ekonomi Lokal (Feeder)')).toBe('Local');
    expect(route('Commuter Line YIA', 'Bandara YIA')).toBe('Airport');
    expect(route('Commuter Line BST', 'Commuter Line Bandara Soetta')).toBe('Airport');
    expect(route('Commuter Line Bogor', 'Commuter Line Daop 1 Jak')).toBe('Commuter');
  });

  it('keeps a category it does not know under its own name, after the five', () => {
    expect(familyOf('Wisata')).toBe('Wisata');
  });
});

describe('line groups', () => {
  it('groups the island\'s routes in family order, each route once, in bundle order', () => {
    const groups = lineGroups(NET, NET.routeIds);
    expect(groups.map((g) => g.family)).toEqual([...FAMILIES]);
    expect(groups.flatMap((g) => g.routes).sort()).toEqual([...NET.routeIds].sort());
    for (const group of groups) {
      const order = group.routes.map((id) => NET.routeIds.indexOf(id));
      expect(order).toEqual([...order].sort((a, b) => a - b));
      for (const id of group.routes) expect(routeFamily(REAL.routes[id])).toBe(group.family);
    }
  });

  it('lists a category of no known family after the five, by name', () => {
    const b = {
      ...REAL,
      routes: {
        ...REAL.routes,
        KA_ARGO_ANGGREK: { ...REAL.routes['KA_ARGO_ANGGREK'], c: 'Wisata' },
        KA_BARANG_KETANDAN: { ...REAL.routes['KA_BARANG_KETANDAN'], c: 'Istimewa' },
      },
    };
    const net = buildNetwork(b);
    const groups = lineGroups(net, net.routeIds);
    expect(groups.map((g) => g.family)).toEqual([...FAMILIES, 'Istimewa', 'Wisata']);
    expect(groups.at(-1)!.routes).toEqual(['KA_ARGO_ANGGREK']);
    expect(groups.flatMap((g) => g.routes)).toHaveLength(net.routeIds.length);
  });

  it('leaves out a family with no routes', () => {
    const groups = lineGroups(NET, NET.routeIdsByRegion.get('surabaya')!);
    expect(groups.map((g) => g.family)).toEqual(['Commuter']);
  });
});

describe('the lines panel', () => {
  it('opens the small groups and folds the big ones on the island', () => {
    const html = renderLinePanel(NET, new View(NET), new Map());
    expect(heads(html)).toEqual([
      ['Commuter', true],
      ['Intercity', false],
      ['Local', true],
      ['Airport', true],
      ['Freight', false],
    ]);
    // A folded group's chips are not built at all.
    expect(chips(html)).toContain('KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR');
    // Commuter starts open though it has more lines than COLLAPSE_OVER.
    expect(lineGroups(NET, NET.routeIds)[0].routes.length).toBeGreaterThan(COLLAPSE_OVER);
    expect(chips(html)).toContain('KA_EKONOMI_LOKAL_COMMUTER_LINE_DHOHO');
    expect(chips(html)).not.toContain('KA_ARGO_ANGGREK');
  });

  it('opens and folds a group as asked, whatever its size', () => {
    const html = renderLinePanel(NET, new View(NET), new Map([[foldKey(null, 'Intercity'), true], [foldKey(null, 'Commuter'), false]]));
    expect(chips(html)).toContain('KA_ARGO_ANGGREK');
    expect(chips(html)).not.toContain('KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR');
  });

  it('keeps the dot, name and count chip, coloured through --chip', () => {
    const html = renderLinePanel(NET, new View(NET), new Map([[foldKey(null, 'Commuter'), true]]));
    const bogor = REAL.routes['KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR'];
    expect(html).toContain(
      `class="chip is-on" style="--chip:${bogor.color}" data-action="line" ` +
        `data-route="KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR">` +
        `<span class="chip-dot"></span><span class="chip-name">Commuter Line Bogor</span>` +
        // 386 runs, 13 of them FAKULTATIF and off.
        `<span class="chip-count">373</span>`,
    );
  });

  it('counts FAKULTATIF runs, and lists their routes, only when they are shown', () => {
    const view = new View(NET);
    const open = new Map(FAMILIES.map((f) => [foldKey(null, f), true] as [string, boolean]));
    expect(chips(renderLinePanel(NET, view, open))).not.toContain('KA_BARANG_KETANDAN');
    expect(renderLinePanel(NET, view, open)).toMatch(/data-action="fakultatif" aria-pressed="false"/);
    view.setFakultatif(true);
    const html = renderLinePanel(NET, view, open);
    expect(chips(html)).toContain('KA_BARANG_KETANDAN');
    expect(chips(html)).toHaveLength(144);
    expect(html).toContain('<span class="chip-name">Commuter Line Bogor</span><span class="chip-count">386</span>');
    expect(html).toMatch(/data-action="fakultatif" aria-pressed="true"/);
  });

  it('keeps All Java and the three regions in the picker', () => {
    const html = renderLinePanel(NET, new View(NET), new Map());
    const picker = [...html.matchAll(/data-action="region" data-region="([^"]*)">([^<]*)</g)].map((m) => [m[1], m[2]]);
    expect(picker).toEqual([
      ['', 'All Java'],
      ['surabaya', 'Surabaya'],
      ['bandung', 'Bandung'],
      ['yogyakarta', 'Yogyakarta'],
    ]);
    expect(html).toMatch(/class="btn btn-region is-active"[^>]*data-region=""/);
  });

  it('shows a region\'s lines open, and no toggle where it has no FAKULTATIF runs', () => {
    const view = new View(NET);
    view.setRegion('surabaya');
    const html = renderLinePanel(NET, view, new Map());
    expect(heads(html)).toEqual([['Commuter', true]]);
    expect(chips(html)).toEqual(NET.routeIdsByRegion.get('surabaya'));
    expect(html).not.toContain('data-action="fakultatif"');
  });

  it('counts the lines on in each group head', () => {
    const view = new View(NET);
    view.toggleRoute('KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR');
    const html = renderLinePanel(NET, view, new Map());
    const commuter = lineGroups(NET, view.routes()).find((g) => g.family === 'Commuter')!;
    expect(html).toContain(`data-count="Commuter">${commuter.routes.length - 1}/${commuter.routes.length}<`);
    // All on, just the number.
    const intercity = lineGroups(NET, view.routes()).find((g) => g.family === 'Intercity')!;
    expect(html).toContain(`data-count="Intercity">${intercity.routes.length}<`);
  });

  it('escapes a route name', () => {
    const b = { ...REAL, routes: { ...REAL.routes, KA_ARGO_ANGGREK: { ...REAL.routes['KA_ARGO_ANGGREK'], name: 'A<b>' } } };
    const net = buildNetwork(b);
    expect(renderLinePanel(net, new View(net), new Map([[foldKey(null, 'Intercity'), true]]))).toContain('A&#60;b&#62;');
  });
});

/** A group head's Show/Hide button, as its label and its aria-label. */
function groupButton(html: string, family: string): [string, string] {
  const m = html.match(new RegExp(`data-action="group" data-family="${family}" aria-label="([^"]*)">([^<]*)<`));
  if (!m) throw new Error(`no ${family} button`);
  return [m[2], m[1]];
}

describe('a click on the lines panel', () => {
  it('folds and opens a group, and redraws the panel', () => {
    const view = new View(NET);
    const open = new Map<string, boolean>();
    const fold = (family: string) => applyPanelClick(NET, view, open, { action: 'fold', family });
    expect(fold('Intercity')).toEqual({ kind: 'redraw', event: null });
    expect(heads(renderLinePanel(NET, view, open))).toContainEqual(['Intercity', true]);
    expect(chips(renderLinePanel(NET, view, open))).toContain('KA_ARGO_ANGGREK');
    fold('Intercity');
    expect(heads(renderLinePanel(NET, view, open))).toContainEqual(['Intercity', false]);
    fold('Commuter');
    expect(heads(renderLinePanel(NET, view, open))).toContainEqual(['Commuter', false]);
    // Folding changes no line.
    expect(view.visible.size).toBe(125);
  });

  it('hides a group whose lines are on, and shows it again', () => {
    const view = new View(NET);
    const open = new Map<string, boolean>();
    const commuter = lineGroups(NET, view.routes()).find((g) => g.family === 'Commuter')!.routes;
    const group = () => applyPanelClick(NET, view, open, { action: 'group', family: 'Commuter' });
    expect(group()).toEqual({ kind: 'redraw', event: 'lines' });
    expect(commuter.filter((id) => view.visible.has(id))).toEqual([]);
    expect(view.visible.size).toBe(125 - commuter.length);
    group();
    expect(commuter.every((id) => view.visible.has(id))).toBe(true);
    // One line on is enough for the button to hide the group.
    view.setRoutes(commuter, false);
    view.toggleRoute(commuter[0]);
    group();
    expect(commuter.filter((id) => view.visible.has(id))).toEqual([]);
  });

  it("labels a group's button Hide while any of its lines is on, Show once none is", () => {
    const view = new View(NET);
    const open = new Map<string, boolean>();
    expect(groupButton(renderLinePanel(NET, view, open), 'Freight')).toEqual(['Hide all', 'Hide every Freight line']);
    applyPanelClick(NET, view, open, { action: 'group', family: 'Freight' });
    expect(groupButton(renderLinePanel(NET, view, open), 'Freight')).toEqual(['Show all', 'Show every Freight line']);
  });

  it('switches one line', () => {
    const view = new View(NET);
    const bogor = 'KA_COMMUTER_LINE_DAOP_1_JAK_COMMUTER_LINE_BOGOR';
    const line = () => applyPanelClick(NET, view, new Map(), { action: 'line', route: bogor });
    expect(line()).toEqual({ kind: 'redraw', event: 'lines' });
    expect(view.visible.has(bogor)).toBe(false);
    line();
    expect(view.visible.has(bogor)).toBe(true);
  });

  it('switches FAKULTATIF runs', () => {
    const view = new View(NET);
    expect(applyPanelClick(NET, view, new Map(), { action: 'fakultatif' })).toEqual({ kind: 'redraw', event: 'fakultatif' });
    expect(view.fakultatif).toBe(true);
    applyPanelClick(NET, view, new Map(), { action: 'fakultatif' });
    expect(view.fakultatif).toBe(false);
  });

  it('hands a region, or the island, to the map', () => {
    const view = new View(NET);
    expect(applyPanelClick(NET, view, new Map(), { action: 'region', region: 'bandung' })).toEqual({ kind: 'region', region: 'bandung' });
    expect(applyPanelClick(NET, view, new Map(), { action: 'region', region: '' })).toEqual({ kind: 'region', region: null });
  });

  it('keeps a fold to the region it was made in', () => {
    const view = new View(NET);
    const open = new Map<string, boolean>();
    const fold = () => applyPanelClick(NET, view, open, { action: 'fold', family: 'Commuter' });
    fold();
    expect(heads(renderLinePanel(NET, view, open))[0]).toEqual(['Commuter', false]);
    // Surabaya's only group is still open there.
    view.setRegion('surabaya');
    expect(heads(renderLinePanel(NET, view, open))).toEqual([['Commuter', true]]);
    fold();
    expect(heads(renderLinePanel(NET, view, open))).toEqual([['Commuter', false]]);
    view.setRegion('bandung');
    expect(heads(renderLinePanel(NET, view, open))[0]).toEqual(['Commuter', true]);
    // Each region as it was left.
    view.setRegion(null);
    expect(heads(renderLinePanel(NET, view, open))[0]).toEqual(['Commuter', false]);
    fold();
    view.setRegion('surabaya');
    expect(heads(renderLinePanel(NET, view, open))).toEqual([['Commuter', false]]);
  });

  it('keeps a group the viewer hid hidden when FAKULTATIF runs come on', () => {
    const view = new View(NET);
    const open = new Map<string, boolean>();
    const click = (control: { action: string; family?: string }) => applyPanelClick(NET, view, open, control);
    const freight = lineGroups(NET, NET.routeIds).find((g) => g.family === 'Freight')!.routes;
    const ketandan = 'KA_BARANG_KETANDAN';
    // Hidden while FAKULTATIF runs are off, when Ketandan is not even listed.
    click({ action: 'group', family: 'Freight' });
    click({ action: 'fakultatif' });
    expect(freight.filter((id) => view.visible.has(id))).toEqual([]);
    expect(groupButton(renderLinePanel(NET, view, open), 'Freight')[0]).toBe('Show all');
    // Shown again, Ketandan with it; hidden with the toggle on, it stays hidden
    // when the toggle goes off and on.
    click({ action: 'group', family: 'Freight' });
    expect(view.visible.has(ketandan)).toBe(true);
    click({ action: 'group', family: 'Freight' });
    click({ action: 'fakultatif' });
    click({ action: 'fakultatif' });
    expect(freight.filter((id) => view.visible.has(id))).toEqual([]);
  });

  it('ignores a family it does not list, and an unknown action', () => {
    const view = new View(NET);
    expect(applyPanelClick(NET, view, new Map(), { action: 'group', family: 'Wisata' })).toBeNull();
    expect(applyPanelClick(NET, view, new Map(), { action: 'fold', family: 'Wisata' })).toBeNull();
    expect(applyPanelClick(NET, view, new Map(), { action: 'close' })).toBeNull();
    expect(view.visible.size).toBe(125);
  });
});
