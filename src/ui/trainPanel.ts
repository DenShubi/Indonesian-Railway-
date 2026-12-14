/**
 * The Train tab: where one selected train is now, and its whole run drawn as a
 * route diagram - a line in the service's own colour with a dot at every stop
 * and the arrival, departure and distance of each in aligned columns, the way
 * Mini Tokyo 3D lists a train's stops.
 *
 * The diagram lists stops only. A pass is never a call: an Argo runs through
 * dozens of stations, and listing them would bury its few stops among them.
 * Between two stops, a "Now" row marks where the train is.
 */
import { isEstimated, isStop, stopName, type Network } from '../data/bundle';
import type { TrainState } from '../sim/trains';
import { esc } from './html';
import { icon } from './icons';
import { estimateNote, timeMarkup } from './times';

/** How long until `seconds` from `time`, as `in 31 min`. */
export function relative(seconds: number): string {
  const mins = Math.round(seconds / 60);
  if (mins <= 0) return 'now';
  if (mins === 1) return 'in 1 min';
  if (mins < 60) return `in ${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `in ${h} h ${m} min` : `in ${h} h`;
}

const closeButton =
  `<button class="icon-btn icon-btn-quiet pane-close" type="button" data-action="close" aria-label="Close">${icon('x')}</button>`;

export function renderTrainPanel(net: Network, state: TrainState, time: number, follow: boolean): string {
  const { bundle } = net;
  const route = bundle.routes[state.trip.r];
  const frames = state.trip.k;
  const last = frames[frames.length - 1];
  const progress = last[2] > 0 ? (state.distance / last[2]) * 100 : 0;

  const next = frames[state.nextIndex];
  const status = state.dwelling
    ? `<span class="overline">At the platform</span>` +
      `<p class="status"><strong>${esc(stopName(bundle, state.toStop))}</strong> ` +
      `<span class="t">departs ${timeMarkup(next[1], isEstimated(next))}</span> ${relative(next[1] - time)}</p>`
    : `<span class="overline">Next stop</span>` +
      `<p class="status"><strong>${esc(stopName(bundle, state.toStop))}</strong> ` +
      `<span class="t">${timeMarkup(state.toArrival, isEstimated(next))}</span> ${relative(state.toArrival - time)}</p>`;

  // The next stop is in the diagram, so its mark is explained with the rest. A
  // stop whose time is estimated has a dashed dot, as the design's stop node.
  let marked = false;
  const stops = frames.map((frame, index) => ({ frame, index })).filter(({ frame }) => isStop(frame));
  const lastStop = stops[stops.length - 1]?.index ?? -1;
  const rows: string[] = [];
  for (const { frame, index } of stops) {
    const [arrival, departure, distance, code] = frame;

    // Under way, the train is between its last stop and this one.
    if (!state.dwelling && index === state.nextIndex) {
      rows.push(
        `<li class="now-row"><span class="tl-dot"></span>` +
          `<span class="now-label">Now, between ${esc(stopName(bundle, state.fromStop))} and ${esc(stopName(bundle, state.toStop))}</span>` +
          `<span class="tl-km">${state.distance.toFixed(1)}</span></li>`,
      );
    }

    const done = index < state.nextIndex || (index === state.nextIndex && state.dwelling);
    const current = index === state.nextIndex;
    const estimated = isEstimated(frame);
    marked ||= estimated;
    const arr = index === stops[0].index ? '–' : timeMarkup(arrival, estimated);
    const dep = index === lastStop ? '–' : timeMarkup(departure, estimated);
    rows.push(
      `<li class="tl${done ? ' is-done' : ''}${current ? ' is-current' : ''}${estimated ? ' is-est' : ''}">` +
        `<span class="tl-dot"></span>` +
        `<span class="tl-name">${esc(stopName(bundle, code))}</span>` +
        `<span class="tl-t">${arr}</span><span class="tl-t">${dep}</span>` +
        `<span class="tl-km">${distance.toFixed(1)}</span>` +
        `</li>`,
    );
  }

  const color = esc(route.color);
  const note = estimateNote(marked);
  return `
    <div class="pane" style="--chip:${color}">
      <div class="pane-scroll">
        <div class="pane-head">
          <span class="overline">Train</span>
          <h2 class="pane-title">${esc(route.name)} &middot; Train ${esc(state.trip.n)}</h2>
          <p class="pane-sub"><span class="badge">${esc(state.trip.c)}</span> for ${esc(state.trip.h)}</p>
          ${closeButton}
        </div>
        <div class="tp-next">
          ${status}
          <div class="progress" role="progressbar" aria-label="Distance run" aria-valuemin="0" aria-valuemax="100"
               aria-valuenow="${Math.round(progress)}"><span style="width:${progress.toFixed(1)}%"></span></div>
          <div class="tp-meta"><span>${state.distance.toFixed(1)} of ${last[2].toFixed(1)} km</span>
            <span>${timeMarkup(frames[0][1], isEstimated(frames[0]))} &rarr; ${timeMarkup(last[0], isEstimated(last))}</span></div>
        </div>
        <div class="tp-follow">
          <button class="btn btn-wide ${follow ? 'is-active' : 'btn-primary'}" type="button" data-action="follow" aria-pressed="${follow}">
            ${icon(follow ? 'rotate' : 'locate')}${follow ? 'Following &middot; Stop' : 'Follow this train'}
          </button>
        </div>
        <div class="stops-head" aria-hidden="true"><span></span><span>Station</span><span>Arr</span><span>Dep</span><span>Km</span></div>
        <ol class="timeline" aria-label="Stops">${rows.join('')}</ol>
      </div>
      ${note ? `<div class="pane-foot">${note}</div>` : ''}
    </div>`;
}

/** The tab of a selected train that is not out at this time of day. */
export function renderNotRunning(n: string): string {
  return (
    `<div class="pane"><div class="pane-head"><span class="overline">Train</span>` +
    `<h2 class="pane-title">Train ${esc(n)}</h2>${closeButton}</div>` +
    `<div class="pane-empty">Not running at this time of day.</div></div>`
  );
}

/** The Train tab with nothing selected. */
export function renderNoTrain(): string {
  return (
    '<div class="pane-empty"><strong>No train selected</strong>' +
    'Click a train on the map, or one on a station&rsquo;s departures board, to see its whole run.</div>'
  );
}
