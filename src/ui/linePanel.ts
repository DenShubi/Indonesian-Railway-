/**
 * The left panel: which part of Java you are looking at, which of its lines are
 * on, and whether FAKULTATIF runs are shown.
 *
 * Lines are grouped by family - Commuter, Intercity, Local, Airport, Freight -
 * each group foldable, with the line's colour dot, name and run count per chip.
 * On the island there are 125 routes with a REGULER run (144 with FAKULTATIF
 * ones), 89 of them intercity: a group over COLLAPSE_OVER lines starts folded,
 * and a folded group's chips are not built until it is opened.
 *
 * Caveats about a region's timetable edition stay out of here. They are a fact
 * about the data pipeline, they are recorded in the README, and on screen they
 * only amount to telling a reader the project is unfinished.
 */
import type { Network, RegionId, RouteId } from '../data/bundle';
import { esc } from './html';
import { regionRoutes, shownRuns, type View } from './view';

/** The families the register's categories fall in, in the order they are listed. */
export const FAMILIES = ['Commuter', 'Intercity', 'Local', 'Airport', 'Freight'] as const;

/**
 * Each register category's family, as the palette (CATEGORY_ARC in
 * scripts/make_bundle.py) and the track's CATEGORY_PRIORITY have them. Eleven
 * of the twelve published regional lines, and Merak, are "Ekonomi Lokal" in the
 * register, so their category is Local, the family of the colour their track
 * takes on the island; routeFamily lists them under Commuter in the panel.
 */
const FAMILY_OF: Record<string, (typeof FAMILIES)[number]> = {
  'Commuter Line Daop 1 Jak': 'Commuter',
  'Commuter Line Daop 6 YK': 'Commuter',
  Argo: 'Intercity',
  Eksekutif: 'Intercity',
  'Eksekutif Campuran': 'Intercity',
  'Ekonomi Jarak Jauh': 'Intercity',
  'Ekonomi Lokal': 'Local',
  'Ekonomi Lokal (Feeder)': 'Local',
  'Commuter Line Bandara Soetta': 'Airport',
  'Bandara YIA': 'Airport',
  'Bandara SMO': 'Airport',
  Barang: 'Freight',
};

/** A group starts folded when it has more lines than this, and opened otherwise. */
export const COLLAPSE_OVER = 12;

/** The family a category is listed under; a category it does not know is its own. */
export function familyOf(category: string): string {
  return FAMILY_OF[category] ?? category;
}

/**
 * The family a route is listed under in the panel. Its category's, except that
 * a local route named "Commuter Line ..." is listed under Commuter: the twelve
 * published regional lines (and Merak) are "Ekonomi Lokal" in the register, but
 * a reader looks for them by the name they ride under, and the regional views
 * are titled Commuter Line. Their track still takes the Local colour.
 */
export function routeFamily(route: { name: string; c: string }): string {
  const family = familyOf(route.c);
  return family === 'Local' && route.name.startsWith('Commuter Line ') ? 'Commuter' : family;
}

export interface LineGroup {
  family: string;
  routes: RouteId[];
}

/**
 * `routes` grouped by family: the five in order, then any other category by
 * name. Within a group routes keep the order given (the bundle's, which is
 * the register's), and a family with no routes is left out.
 */
export function lineGroups(net: Network, routes: readonly RouteId[]): LineGroup[] {
  const byFamily = new Map<string, RouteId[]>();
  for (const id of routes) {
    const family = routeFamily(net.bundle.routes[id]);
    const list = byFamily.get(family);
    if (list) list.push(id);
    else byFamily.set(family, [id]);
  }
  const known: readonly string[] = FAMILIES;
  const order = [...FAMILIES, ...[...byFamily.keys()].filter((f) => !known.includes(f)).sort()];
  return order.filter((f) => byFamily.has(f)).map((family) => ({ family, routes: byFamily.get(family)! }));
}

/**
 * The fold state's key for a family in a region (null for the island): a
 * group folded on All Java stays open in a region, where it may be the only one.
 */
export function foldKey(region: RegionId | null, family: string): string {
  return `${region ?? ''}|${family}`;
}

/**
 * Whether a group is open in `region`: as the viewer last left it there, else
 * by its size, except that Commuter, the lines this map began with, always
 * starts open.
 */
function isOpen(group: LineGroup, region: RegionId | null, open: ReadonlyMap<string, boolean>): boolean {
  return (
    open.get(foldKey(region, group.family)) ??
    (group.family === 'Commuter' || group.routes.length <= COLLAPSE_OVER)
  );
}

/** A group's line count, as `on/all` where only some of its lines are on. */
function onCount(view: View, group: LineGroup): string {
  const on = group.routes.filter((id) => view.visible.has(id)).length;
  return on === group.routes.length ? `${on}` : `${on}/${group.routes.length}`;
}

/**
 * The panel's markup. `open` holds the groups the viewer has opened or folded,
 * by foldKey(); the rest follow COLLAPSE_OVER.
 */
export function renderLinePanel(net: Network, view: View, open: ReadonlyMap<string, boolean>): string {
  const parts: string[] = [];

  const entries: Array<[RegionId | null, string]> = [
    [null, 'All Java'],
    ...net.regions.map((r) => [r.id, r.name] as [RegionId, string]),
  ];
  parts.push('<div class="regions">');
  for (const [id, label] of entries) {
    parts.push(
      `<button class="btn btn-region${view.region === id ? ' is-active' : ''}" type="button" ` +
        `data-action="region" data-region="${esc(id ?? '')}">${esc(label)}</button>`,
    );
  }
  parts.push('</div>');

  for (const group of lineGroups(net, view.routes())) {
    const expanded = isOpen(group, view.region, open);
    const anyOn = group.routes.some((id) => view.visible.has(id));
    const family = esc(group.family);
    parts.push(
      `<div class="panel-head group-head">` +
        `<button class="group-toggle" type="button" aria-expanded="${expanded}" data-action="fold" data-family="${family}">` +
        `<span class="group-caret" aria-hidden="true">${expanded ? '▾' : '▸'}</span>` +
        `<span class="chip-name">${family}</span>` +
        `<span class="chip-count" data-count="${family}">${onCount(view, group)}</span>` +
        `</button>` +
        `<button class="btn btn-small" type="button" data-action="group" data-family="${family}" ` +
        `aria-label="${anyOn ? 'Hide' : 'Show'} every ${family} line">${anyOn ? 'Hide' : 'Show'}</button>` +
        `</div>`,
    );
    if (!expanded) continue;
    parts.push('<div class="chips">');
    for (const id of group.routes) {
      const route = net.bundle.routes[id];
      parts.push(
        `<button type="button" class="chip${view.visible.has(id) ? ' is-on' : ''}" ` +
          `style="--chip:${esc(route.color)}" data-action="line" data-route="${esc(id)}">` +
          `<span class="chip-dot"></span><span class="chip-name">${esc(route.name)}</span>` +
          `<span class="chip-count">${shownRuns(net, id, view.options).length}</span></button>`,
      );
    }
    parts.push('</div>');
  }

  // The toggle only where the region has FAKULTATIF runs to show.
  const occasional = regionRoutes(net, view.region).reduce(
    (n, id) => n + (net.tripsByRoute.get(id) ?? []).filter((trip) => trip.f).length,
    0,
  );
  if (occasional > 0) {
    parts.push(
      `<button class="btn btn-wide${view.fakultatif ? ' is-active' : ''}" type="button" ` +
        `data-action="fakultatif" aria-pressed="${view.fakultatif}">` +
        `Show ${occasional} FAKULTATIF runs</button>` +
        `<p class="panel-note">FAKULTATIF runs are timetabled paths that run only when needed.</p>`,
    );
  }

  parts.push('<p class="panel-note">Click a train or a station for details.</p>');
  return parts.join('');
}

/** A control's data attributes, as a click on the panel reads them. */
export interface PanelControl {
  action?: string;
  family?: string;
  route?: string;
  region?: string;
}

/**
 * What a click leads to: a region chosen, for the caller to show; or the panel
 * to redraw, with the lines or the FAKULTATIF setting changed (`event`) or only
 * a group folded (null); or nothing, for a control the panel does not handle.
 */
export type PanelOutcome =
  | { kind: 'region'; region: RegionId | null }
  | { kind: 'redraw'; event: 'lines' | 'fakultatif' | null }
  | null;

/**
 * Apply a click on `control` to the view and the fold state, and say what
 * follows. The DOM side, initLinePanel, only reads the control and acts on
 * the outcome.
 */
export function applyPanelClick(
  net: Network,
  view: View,
  open: Map<string, boolean>,
  control: PanelControl,
): PanelOutcome {
  const { action = '', family = '', route = '' } = control;
  const group = lineGroups(net, view.routes()).find((g) => g.family === family);

  if (action === 'region') {
    const id = control.region ?? '';
    return { kind: 'region', region: id === '' ? null : id };
  }
  if (action === 'fold' && group) {
    open.set(foldKey(view.region, family), !isOpen(group, view.region, open));
    return { kind: 'redraw', event: null };
  }
  if (action === 'group' && group) {
    // The whole family, with the FAKULTATIF-only routes not listed while those
    // runs are off: a group hidden stays hidden when they come on.
    const whole = lineGroups(net, regionRoutes(net, view.region)).find((g) => g.family === family)!;
    view.setRoutes(whole.routes, !group.routes.some((id) => view.visible.has(id)));
    return { kind: 'redraw', event: 'lines' };
  }
  if (action === 'line' && route) {
    view.toggleRoute(route);
    return { kind: 'redraw', event: 'lines' };
  }
  if (action === 'fakultatif') {
    view.setFakultatif(!view.fakultatif);
    return { kind: 'redraw', event: 'fakultatif' };
  }
  return null;
}

export interface LinePanel {
  /** Re-render, e.g. after the region changed. */
  refresh(): void;
}

export interface LinePanelEvents {
  /** The viewer chose a region, or the island for null. */
  region(id: RegionId | null): void;
  /** Lines were switched on or off. */
  lines(): void;
  /** FAKULTATIF runs were switched on or off. */
  fakultatif(): void;
}

export function initLinePanel(net: Network, view: View, on: LinePanelEvents): LinePanel {
  const root = document.getElementById('lines') as HTMLElement;
  const open = new Map<string, boolean>();

  /**
   * Rebuild the panel, keeping its scroll position and, where a control was
   * used, its focus. Every group open, the island's 144 chips build in about
   * 0.6 ms and go into the page in about 1.6 ms; redrawing the track after a
   * click costs more than this.
   */
  function render(focus?: string): void {
    const top = root.scrollTop;
    root.innerHTML = renderLinePanel(net, view, open);
    root.scrollTop = top;
    if (focus) (root.querySelector(focus) as HTMLElement | null)?.focus();
  }

  root.addEventListener('click', (event) => {
    const target = (event.target as HTMLElement).closest('[data-action]') as HTMLElement | null;
    if (!target || !root.contains(target)) return;
    const control: PanelControl = target.dataset;
    const outcome = applyPanelClick(net, view, open, control);
    if (!outcome) return;
    if (outcome.kind === 'region') {
      on.region(outcome.region);
      return;
    }
    const { action = '', family = '', route = '' } = control;
    render(
      route
        ? `[data-route="${CSS.escape(route)}"]`
        : family
          ? `[data-action="${action}"][data-family="${CSS.escape(family)}"]`
          : `[data-action="${action}"]`,
    );
    if (outcome.event) on[outcome.event]();
  });

  render();
  return { refresh: render };
}
