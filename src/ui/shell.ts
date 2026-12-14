/**
 * The frame around the map: which panels show, folding the lines panel, focus
 * mode, dark mode, the phone's bottom sheet, and the map's own controls.
 *
 * Focus mode hides the panels and the controls so the map has the window. It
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

/** Below this width the panels share a bottom sheet. */
export const PHONE_QUERY = '(max-width: 760px)';

export interface Shell {
  readonly tab: Tab;
  /** Show the lines alone, or a train's or a station's panel; on a phone, raise the sheet so it can be read. */
  setTab(tab: Tab, reveal?: boolean): void;
  readonly focus: boolean;
  setFocus(on: boolean): void;
  /** True while the panels share a bottom sheet. */
  readonly phone: boolean;
  /** Move the phone's bottom sheet. */
  setSheet(state: Sheet): void;
  /** True in dark mode. */
  readonly dark: boolean;
  /**
   * True while the panels float over the map (everywhere but a phone): the
   * lines panel stays open beside a train's or a station's.
   */
  readonly floating: boolean;
}

export interface ShellEvents {
  /** The reset button: fit the view again, north up. */
  reset(): void;
  /** The layout around the map changed size. */
  resized(): void;
  /** Dark mode went on or off. */
  theme(dark: boolean): void;
}

const THEME_KEY = 'jtv-theme';

export function initShell(map: MapLibreMap, on: ShellEvents): Shell {
  const app = document.getElementById('app') as HTMLElement;
  const focusPill = document.getElementById('focus-pill') as HTMLElement;
  const themeButton = document.getElementById('theme') as HTMLButtonElement;
  const phoneQuery = window.matchMedia(PHONE_QUERY);
  hydrateIcons();

  let tab: Tab = 'lines';
  let focus = false;
  /** True while the panels float over the map: everywhere but a phone. */
  const floating = () => !phoneQuery.matches;

  const relayout = () => {
    // MapLibre needs telling when its container changes size; the layout
    // settles over a frame or two.
    requestAnimationFrame(() => {
      map.resize();
      on.resized();
    });
    window.setTimeout(() => map.resize(), 220);
  };

  /* ---------- panels ---------- */

  /**
   * Which panel shows beside the lines: the lines alone, a train's or a
   * station's. With room, the lines panel stays open and the other opens on the
   * right; on a phone they take turns in the one sheet.
   */
  function setTab(next: Tab, reveal = false): void {
    tab = next;
    for (const name of TABS) {
      const panel = document.getElementById(`panel-${name}`) as HTMLElement;
      panel.hidden = floating() ? name !== 'lines' && name !== next : name !== next;
    }
    app.dataset['tab'] = next;
    if (reveal && phoneQuery.matches && app.dataset['sheet'] === 'peek') setSheet('half');
  }

  /* ---------- folding the lines panel ---------- */

  function setRail(folded: boolean): void {
    app.dataset['sidebar'] = folded ? 'rail' : 'open';
    for (const button of document.querySelectorAll<HTMLElement>('[data-sidebar-toggle]')) {
      button.setAttribute('aria-label', folded ? 'Show the lines panel' : 'Fold the lines panel');
      button.setAttribute('aria-expanded', String(!folded));
    }
    relayout();
  }

  for (const button of document.querySelectorAll<HTMLElement>('[data-sidebar-toggle]')) {
    button.addEventListener('click', () => setRail(app.dataset['sidebar'] !== 'rail'));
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

  /*
   * Dark mode: the same layout in the design's dark tokens, on a near-black map.
   * The page sets the theme before its first paint (index.html), from a choice
   * saved here or else the system's; this button switches it and saves it.
   */
  function setDark(dark: boolean, save: boolean): void {
    document.documentElement.dataset['theme'] = dark ? 'dark' : 'light';
    themeButton.setAttribute('aria-pressed', String(dark));
    themeButton.innerHTML = icon(dark ? 'sun' : 'moon');
    themeButton.title = dark ? 'Light mode' : 'Dark mode';
    themeButton.setAttribute('aria-label', dark ? 'Light mode' : 'Dark mode');
    if (save) {
      try {
        localStorage.setItem(THEME_KEY, dark ? 'dark' : 'light');
      } catch {
        // Storage refused (a private window): the choice lasts this visit.
      }
    }
    setTab(tab);
    setRail(app.dataset['sidebar'] === 'rail');
    on.theme(dark);
  }
  themeButton.addEventListener('click', () => setDark(document.documentElement.dataset['theme'] !== 'dark', true));

  // Following the system until the viewer chooses.
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (event) => {
    let saved: string | null = null;
    try {
      saved = localStorage.getItem(THEME_KEY);
    } catch {
      // As above.
    }
    if (!saved) setDark(event.matches, false);
  });

  /* ---------- the phone's bottom sheet ---------- */

  function setSheet(state: Sheet): void {
    app.dataset['sheet'] = state;
  }
  setSheet('peek');

  const cycle = () => {
    const current = (app.dataset['sheet'] as Sheet) ?? 'peek';
    setSheet(SHEETS[(SHEETS.indexOf(current) + 1) % SHEETS.length]);
  };

  // The handle steps peek, half, full; a drag on it, or on the Lines header, moves
  // the sheet the way the finger went.
  const handle = document.querySelector('.sheet-handle') as HTMLElement;
  const linesHead = document.querySelector('.float-head') as HTMLElement | null;
  for (const grip of [handle, linesHead].filter((el): el is HTMLElement => el !== null)) {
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

  phoneQuery.addEventListener('change', () => {
    setTab(tab);
    relayout();
  });

  setTab('lines');
  const dark = document.documentElement.dataset['theme'] === 'dark';
  themeButton.innerHTML = icon(dark ? 'sun' : 'moon');
  themeButton.setAttribute('aria-pressed', String(dark));
  themeButton.setAttribute('aria-label', dark ? 'Light mode' : 'Dark mode');
  themeButton.title = dark ? 'Light mode' : 'Dark mode';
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
    get dark() {
      return document.documentElement.dataset['theme'] === 'dark';
    },
    get floating() {
      return floating();
    },
  };
}
