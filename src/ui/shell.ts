/**
 * The frame around the map: the sidebar's tabs, folding it to a rail, focus
 * mode, the phone's bottom sheet, and the map's own controls.
 *
 * Focus mode hides the sidebar and the controls so the map has the window. It
 * deliberately does not ask the browser for fullscreen: a real fullscreen
 * request can be refused, can hang behind a prompt, or - inside an embedded
 * frame - never settle at all. The caveat that positions are scheduled, not
 * live, stays on screen in every state, focus mode included.
 */
import type { Map as MapLibreMap } from 'maplibre-gl';
import { hydrateIcons, icon } from './icons';

export type Tab = 'lines' | 'train' | 'station';
export type Sheet = 'peek' | 'half' | 'full';

const TABS: readonly Tab[] = ['lines', 'train', 'station'];
const SHEETS: readonly Sheet[] = ['peek', 'half', 'full'];

/** Below this width the sidebar is a bottom sheet. */
export const PHONE_QUERY = '(max-width: 760px)';

export interface Shell {
  readonly tab: Tab;
  /** Show a tab; on a phone, raise the sheet so it can be read. */
  setTab(tab: Tab, reveal?: boolean): void;
  readonly focus: boolean;
  setFocus(on: boolean): void;
  /** True while the sidebar is a bottom sheet. */
  readonly phone: boolean;
  /** Move the phone's bottom sheet. */
  setSheet(state: Sheet): void;
}

export interface ShellEvents {
  /** The reset button: fit the view again, north up. */
  reset(): void;
  /** The layout around the map changed size. */
  resized(): void;
}

export function initShell(map: MapLibreMap, on: ShellEvents): Shell {
  const app = document.getElementById('app') as HTMLElement;
  const focusPill = document.getElementById('focus-pill') as HTMLElement;
  const daylight = document.getElementById('daylight') as HTMLButtonElement;
  const phoneQuery = window.matchMedia(PHONE_QUERY);
  hydrateIcons();

  let tab: Tab = 'lines';
  let focus = false;

  const relayout = () => {
    // MapLibre needs telling when its container changes size; the grid settles
    // over a frame or two.
    requestAnimationFrame(() => {
      map.resize();
      on.resized();
    });
    window.setTimeout(() => map.resize(), 220);
  };

  /* ---------- tabs ---------- */

  function setTab(next: Tab, reveal = false): void {
    tab = next;
    for (const name of TABS) {
      const button = document.getElementById(`tab-${name}`) as HTMLElement;
      const panel = document.getElementById(`panel-${name}`) as HTMLElement;
      button.setAttribute('aria-selected', String(name === next));
      button.tabIndex = name === next ? 0 : -1;
      panel.hidden = name !== next;
    }
    for (const button of document.querySelectorAll<HTMLElement>('[data-tab-open]')) {
      button.classList.toggle('is-active', button.dataset['tabOpen'] === next);
    }
    if (reveal && phoneQuery.matches && app.dataset['sheet'] === 'peek') setSheet('half');
  }

  for (const button of document.querySelectorAll<HTMLElement>('[data-tab]')) {
    button.addEventListener('click', () => setTab(button.dataset['tab'] as Tab, true));
  }

  // Arrow keys move along the tabs, as a tablist does.
  document.querySelector('.sb-tabs')?.addEventListener('keydown', (event) => {
    const key = (event as KeyboardEvent).key;
    if (key !== 'ArrowRight' && key !== 'ArrowLeft') return;
    const step = key === 'ArrowRight' ? 1 : -1;
    const next = TABS[(TABS.indexOf(tab) + step + TABS.length) % TABS.length];
    setTab(next);
    document.getElementById(`tab-${next}`)?.focus();
  });

  /* ---------- the rail ---------- */

  function setRail(folded: boolean): void {
    app.dataset['sidebar'] = folded ? 'rail' : 'open';
    for (const button of document.querySelectorAll<HTMLElement>('[data-sidebar-toggle]')) {
      button.setAttribute('aria-label', folded ? 'Show the sidebar' : 'Fold the sidebar to a rail');
      button.setAttribute('aria-expanded', String(!folded));
    }
    relayout();
  }

  for (const button of document.querySelectorAll<HTMLElement>('[data-sidebar-toggle]')) {
    button.addEventListener('click', () => setRail(app.dataset['sidebar'] !== 'rail'));
  }

  for (const button of document.querySelectorAll<HTMLElement>('[data-tab-open]')) {
    button.addEventListener('click', () => {
      setTab(button.dataset['tabOpen'] as Tab);
      setRail(false);
    });
  }

  /* ---------- focus mode ---------- */

  function setFocus(next: boolean): void {
    focus = next;
    app.classList.toggle('is-focus', next);
    focusPill.hidden = !next;
    relayout();
  }

  document.getElementById('focus')?.addEventListener('click', () => setFocus(true));
  document.getElementById('focus-exit')?.addEventListener('click', () => setFocus(false));

  document.addEventListener('keydown', (event) => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target instanceof Element && event.target.matches('input, select, textarea')) return;
    if (event.key === 'f' || event.key === 'F') {
      event.preventDefault();
      setFocus(!focus);
    }
  });

  /* ---------- map controls ---------- */

  document.getElementById('zoom-in')?.addEventListener('click', () => map.zoomIn());
  document.getElementById('zoom-out')?.addEventListener('click', () => map.zoomOut());
  document.getElementById('reset-view')?.addEventListener('click', () => on.reset());

  function setDaylight(shaded: boolean): void {
    app.classList.toggle('no-daylight', !shaded);
    daylight.setAttribute('aria-pressed', String(shaded));
    daylight.innerHTML = icon(shaded ? 'moon' : 'sun');
    daylight.title = shaded ? 'Time-of-day shading on' : 'Time-of-day shading off';
  }
  setDaylight(true);
  daylight.addEventListener('click', () => setDaylight(app.classList.contains('no-daylight')));

  /* ---------- the phone's bottom sheet ---------- */

  function setSheet(state: Sheet): void {
    app.dataset['sheet'] = state;
  }
  setSheet('peek');

  const cycle = () => {
    const current = (app.dataset['sheet'] as Sheet) ?? 'peek';
    setSheet(SHEETS[(SHEETS.indexOf(current) + 1) % SHEETS.length]);
  };

  // The handle steps peek, half, full; a drag on it, or on the tab row, moves
  // the sheet the way the finger went.
  const handle = document.querySelector('.sheet-handle') as HTMLElement;
  const tabsRow = document.querySelector('.sb-tabs') as HTMLElement;
  for (const grip of [handle, tabsRow]) {
    let startY: number | null = null;
    let moved = false;
    grip.addEventListener('pointerdown', (event) => {
      if (!phoneQuery.matches) return;
      startY = event.clientY;
      moved = false;
    });
    grip.addEventListener('pointermove', (event) => {
      if (startY === null) return;
      const dy = event.clientY - startY;
      if (Math.abs(dy) < 24) return;
      moved = true;
      const current = SHEETS.indexOf((app.dataset['sheet'] as Sheet) ?? 'peek');
      const next = Math.min(SHEETS.length - 1, Math.max(0, current + (dy < 0 ? 1 : -1)));
      setSheet(SHEETS[next]);
      startY = event.clientY;
    });
    const end = () => {
      if (startY !== null && !moved && grip === handle) cycle();
      startY = null;
    };
    grip.addEventListener('pointerup', end);
    grip.addEventListener('pointercancel', () => {
      startY = null;
    });
  }

  document.querySelector('[data-sheet-cycle]')?.addEventListener('click', () => {
    if (app.dataset['sheet'] === 'peek') {
      setTab('lines');
      setSheet('half');
    } else {
      setSheet('peek');
    }
  });

  phoneQuery.addEventListener('change', relayout);

  setTab('lines');
  return {
    get tab() {
      return tab;
    },
    setTab,
    get focus() {
      return focus;
    },
    setFocus,
    get phone() {
      return phoneQuery.matches;
    },
    setSheet,
  };
}
