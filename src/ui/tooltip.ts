/**
 * The hover card over a train, after Mini Tokyo 3D's: the line's colour beside
 * its name, then the service, the train's number, where it has just been and
 * where it is going, with the times in a column.
 */
import { isEstimated, stopName, type Bundle, type Network } from '../data/bundle';
import { nextStopAfter, type TrainState } from '../sim/trains';
import { esc } from './html';
import { timeMarkup } from './times';

export interface TrainTooltip {
  /** Place the card above (x, y), in pixels within the map canvas. */
  show(state: TrainState, x: number, y: number): void;
  hide(): void;
}

/** One row of the card: a label, a stop or value, and a time where there is one. */
function row(label: string, value: string, time = ''): string {
  return `<div class="tip-row"><span class="tip-k">${label}</span><span>${value}</span>${time || '<span></span>'}</div>`;
}

/** The card's contents for one train. */
export function tooltipMarkup(bundle: Bundle, state: TrainState): string {
  const route = bundle.routes[state.trip.r];
  const frames = state.trip.k;
  const rows: string[] = [row('Train', esc(state.trip.n))];

  // Previous and next are stops: the stations a train runs through are not
  // where it has been or where it is going. An estimated time carries its mark,
  // which the Train tab explains.
  const here = frames[state.nextIndex];
  if (state.dwelling) {
    rows.push(row('At', esc(stopName(bundle, state.toStop)), timeMarkup(here[1], isEstimated(here))));
    const after = nextStopAfter(state.trip, state.nextIndex);
    if (after >= 0) {
      rows.push(
        row('Next stop', esc(stopName(bundle, frames[after][3])), timeMarkup(frames[after][0], isEstimated(frames[after]))),
      );
    }
  } else {
    if (state.fromIndex < state.nextIndex) {
      const previous = frames[state.fromIndex];
      rows.push(row('Last stop', esc(stopName(bundle, previous[3])), timeMarkup(previous[1], isEstimated(previous))));
    }
    rows.push(row('Next stop', esc(stopName(bundle, state.toStop)), timeMarkup(state.toArrival, isEstimated(here))));
  }

  return (
    `<div class="tip-line">${esc(route.name)}</div>` +
    `<div class="tip-sub"><span class="badge">${esc(state.trip.c)}</span> to ${esc(state.trip.h)}</div>` +
    rows.join('')
  );
}

export function initTooltip(net: Network): TrainTooltip {
  const el = document.getElementById('tooltip') as HTMLElement;
  const { bundle } = net;
  let signature = '';

  return {
    show(state, x, y) {
      const route = bundle.routes[state.trip.r];
      // Rebuilt only when the content would actually differ: this runs on every
      // mouse move over the fleet.
      const next = `${state.trip.n}:${state.nextIndex}:${state.dwelling}`;
      if (next !== signature) {
        signature = next;
        el.style.setProperty('--chip', route.color);
        el.innerHTML = tooltipMarkup(bundle, state);
      }
      // Shown before it is measured: a hidden card has no size.
      el.hidden = false;
      const width = el.parentElement?.clientWidth ?? 0;
      const half = el.offsetWidth / 2 + 8;
      el.style.left = `${Math.min(Math.max(x, half), Math.max(width - half, half))}px`;
      // Below the cursor where there is no room above it.
      const below = y < el.offsetHeight + 40;
      el.style.top = `${below ? y + el.offsetHeight + 36 : y}px`;
    },
    hide() {
      el.hidden = true;
      signature = '';
    },
  };
}
