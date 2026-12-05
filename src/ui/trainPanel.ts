/**
 * Detail card for one selected train: where it is now, and its whole run drawn as
 * a route diagram - a line in the service's own colour with a dot at every stop,
 * the way Mini Tokyo 3D lists a train's stops.
 *
 * The diagram lists stops only. A pass is never a call: an Argo runs through
 * dozens of stations, and listing them would bury its few stops among them.
 */
import { isEstimated, isStop, stopName, type Network } from '../data/bundle';
import type { TrainState } from '../sim/trains';
import { esc } from './html';
import { estimateNote, timeMarkup } from './times';

function relative(seconds: number): string {
  const mins = Math.round(seconds / 60);
  if (mins <= 0) return 'now';
  if (mins === 1) return 'in 1 min';
  if (mins < 60) return `in ${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `in ${h} h ${m} min` : `in ${h} h`;
}

export function renderTrainPanel(net: Network, state: TrainState, time: number, follow: boolean): string {
  const { bundle } = net;
  const route = bundle.routes[state.trip.r];
  const frames = state.trip.k;
  const last = frames[frames.length - 1];
  const progress = last[2] > 0 ? (state.distance / last[2]) * 100 : 0;

  const next = frames[state.nextIndex];
  const status = state.dwelling
    ? `At <strong>${esc(stopName(bundle, state.toStop))}</strong>`
    : `Next stop <strong>${esc(stopName(bundle, state.toStop))}</strong> ` +
      `<span class="muted">${timeMarkup(state.toArrival, isEstimated(next))} &middot; ${relative(state.toArrival - time)}</span>`;

  // The next stop is in the diagram, so its mark is explained with the rest.
  let marked = false;
  const calls = frames
    .map((frame, index) => {
      if (!isStop(frame)) return '';
      const [arrival, departure, distance, code] = frame;
      const done = index < state.nextIndex || (index === state.nextIndex && state.dwelling);
      const current = index === state.nextIndex;
      const estimated = isEstimated(frame);
      marked ||= estimated;
      // Both times only where the train actually waits; one line otherwise.
      const times =
        arrival === departure
          ? timeMarkup(arrival, estimated)
          : timeMarkup(arrival, estimated) + timeMarkup(departure, estimated);
      return (
        `<li class="tl${done ? ' is-done' : ''}${current ? ' is-current' : ''}">` +
        `<span class="tl-dot"></span>` +
        `<span class="tl-name">${esc(stopName(bundle, code))}</span>` +
        `<span class="tl-times">${times}<span class="small muted">${distance.toFixed(1)} km</span></span>` +
        `</li>`
      );
    })
    .join('');

  const color = esc(route.color);
  return `
    <div class="panel-head has-bar" style="--chip:${color}">
      <span>${esc(route.name)} &middot; Train ${esc(state.trip.n)}</span>
      <button class="x" type="button" data-action="close" aria-label="Close">&times;</button>
    </div>
    <div class="detail-body" style="--chip:${color}">
      <p class="headsign"><span class="badge">${esc(state.trip.c)}</span> for ${esc(state.trip.h)}</p>
      <p class="status">${status}</p>
      <div class="progress"><span style="width:${progress.toFixed(1)}%;background:${color}"></span></div>
      <p class="muted small">${state.distance.toFixed(1)} of ${last[2].toFixed(1)} km &middot;
        ${timeMarkup(frames[0][1], isEstimated(frames[0]))} &rarr; ${timeMarkup(last[0], isEstimated(last))}</p>
      <button class="btn btn-wide${follow ? ' is-active' : ''}" type="button" data-action="follow">
        ${follow ? 'Stop following' : 'Follow this train'}
      </button>
      <ol class="timeline">${calls}</ol>
      ${estimateNote(marked)}
    </div>`;
}

/** The card of a selected train that is not out at this time of day. */
export function renderNotRunning(n: string): string {
  return (
    `<div class="panel-head"><span>Train ${esc(n)}</span>` +
    `<button class="x" type="button" data-action="close" aria-label="Close">&times;</button></div>` +
    `<div class="detail-body"><p class="status">Not running at this time of day.</p></div>`
  );
}
