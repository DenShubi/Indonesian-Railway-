/**
 * The hover card over a train, after Mini Tokyo 3D's: the line's colour down one
 * edge, then the line, the service, where it has just been and where it is going.
 */
import { isEstimated, stopName, type Bundle, type Network } from '../data/bundle';
import { nextStopAfter, type TrainState } from '../sim/trains';
import { timeMarkup } from './times';

export interface TrainTooltip {
  /** Place the card above (x, y), in pixels within the map canvas. */
  show(state: TrainState, x: number, y: number): void;
  hide(): void;
}

function esc(text: string): string {
  return text.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** The card's contents for one train. */
export function tooltipMarkup(bundle: Bundle, state: TrainState): string {
  const route = bundle.routes[state.trip.r];
  const frames = state.trip.k;
  const rows: string[] = [];

  // Previous and next are stops: the stations a train runs through are not
  // where it has been or where it is going. An estimated time carries its mark,
  // which the detail card explains.
  const here = frames[state.nextIndex];
  if (state.dwelling) {
    rows.push(
      `<div class="tip-row"><span class="muted">At:</span> ${esc(stopName(bundle, state.toStop))} ` +
        `${timeMarkup(here[1], isEstimated(here))}</div>`,
    );
    const after = nextStopAfter(state.trip, state.nextIndex);
    if (after >= 0) {
      rows.push(
        `<div class="tip-row"><span class="muted">Next stop:</span> ${esc(stopName(bundle, frames[after][3]))} ` +
          `${timeMarkup(frames[after][0], isEstimated(frames[after]))}</div>`,
      );
    }
  } else {
    if (state.fromIndex < state.nextIndex) {
      const previous = frames[state.fromIndex];
      rows.push(
        `<div class="tip-row"><span class="muted">Previous stop:</span> ${esc(stopName(bundle, previous[3]))} ` +
          `${timeMarkup(previous[1], isEstimated(previous))}</div>`,
      );
    }
    rows.push(
      `<div class="tip-row"><span class="muted">Next stop:</span> ${esc(stopName(bundle, state.toStop))} ` +
        `${timeMarkup(state.toArrival, isEstimated(here))}</div>`,
    );
  }

  return (
    `<div class="tip-line">${esc(route.name)}</div>` +
    `<div class="tip-row"><span class="badge">${esc(state.trip.c)}</span> for ${esc(state.trip.h)}</div>` +
    `<div class="tip-row"><span class="muted">Train number:</span> ${esc(state.trip.n)}</div>` +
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
      const width = el.parentElement?.clientWidth ?? 0;
      el.style.left = `${Math.min(Math.max(x, 140), Math.max(width - 140, 140))}px`;
      el.style.top = `${y - 16}px`;
      el.hidden = false;
    },
    hide() {
      el.hidden = true;
      signature = '';
    },
  };
}
