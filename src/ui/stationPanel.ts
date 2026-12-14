/**
 * The Station tab: one station's departures board, read straight off the
 * timetable.
 */
import { isEstimated, stopName, type BundleTrip, type Network, type StopCall, type StopCode } from '../data/bundle';
import type { StationRank } from '../map/stationLayer';
import { isShown } from '../sim/trains';
import { esc } from './html';
import { icon } from './icons';
import { POSITION_NOTE, estimateNote, timeMarkup } from './times';

const LIMIT = 10;
const DAY = 86400;

/** At most this many line colours are drawn beside a station's name. */
const SWATCHES = 4;

/**
 * Seconds from `time` (a time of day) until the call, wrapped into one day the
 * way secondsToNextDeparture wraps: a call's time may run past 86,400, the
 * timetable's next-day time for a run that crossed midnight, and such a call
 * happens every day at that time of day.
 */
function wait(call: StopCall, time: number): number {
  return (((call.departure - time) % DAY) + DAY) % DAY;
}

/** A wait as the board's IN column prints it: `2 min`, `1 h 5 min`. */
function waitText(seconds: number): string {
  const mins = Math.round(seconds / 60);
  if (mins <= 0) return 'now';
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/**
 * The service class as a few words under a train's name: the register's
 * category, shortened where it is long. A category not listed is printed as
 * it is.
 */
const SHORT_CLASS: Record<string, string> = {
  'Commuter Line Daop 1 Jak': 'KRL',
  'Commuter Line Daop 6 YK': 'KRL',
  'Commuter Line Bandara Soetta': 'Bandara',
  'Bandara YIA': 'Bandara',
  'Bandara SMO': 'Bandara',
  'Ekonomi Jarak Jauh': 'Ekonomi',
  'Ekonomi Lokal': 'Lokal',
  'Ekonomi Lokal (Feeder)': 'Lokal',
  'Eksekutif Campuran': 'Campuran',
  Barang: 'Freight',
};

export function shortClass(category: string): string {
  return SHORT_CLASS[category] ?? category;
}

const RANK_LABEL: Record<StationRank, string> = {
  junction: 'Junction',
  terminus: 'Terminus',
  other: 'Station',
};

/**
 * The board reads forward from `time`: the calls in the order they next
 * happen, past midnight into tomorrow's, so a station's small-hours calls of
 * multi-day freight (Kalitidu's 02:48, timetabled as 26:48) come after this
 * evening's rather than among them.
 *
 * It lists only the runs the map draws, by `shows`: the View's own check
 * (View.shows), which the trains and the track ask too, so a run of a route
 * switched off, or a FAKULTATIF run while those are hidden, is neither listed
 * nor counted, and choosing a train on the board never selects one that is not
 * drawn. Without `shows`, every REGULER run is listed.
 */
export function renderStationPanel(
  net: Network,
  code: StopCode,
  time: number,
  shows: (trip: BundleTrip) => boolean = (trip) => isShown(trip),
  rank?: StationRank,
): string {
  const { bundle } = net;
  const calls = (net.callsByStop.get(code) ?? []).filter((call) => shows(call.trip));
  // Sorted by departure already, and the sort is stable: calls at one time of day
  // keep that order.
  const shown = calls
    .map((call) => ({ call, wait: wait(call, time) }))
    .sort((a, b) => a.wait - b.wait)
    .slice(0, LIMIT);

  const placed = !bundle.stops[code]?.e;
  const marked = shown.some(({ call }) => isEstimated(call.trip.k[call.idx]));
  const rows = shown
    .map(({ call, wait: seconds }) => {
      const route = bundle.routes[call.trip.r];
      const isLast = call.idx === call.trip.k.length - 1;
      return (
        `<button type="button" class="board-row" data-action="select-train" data-trip="${esc(call.trip.n)}" ` +
        `style="--chip:${esc(route.color)}">` +
        `<span class="board-time">${timeMarkup(call.departure, isEstimated(call.trip.k[call.idx]))}</span>` +
        `<span class="board-train"><span class="board-name">${esc(route.name)}</span>` +
        `<span class="board-sub">Train ${esc(call.trip.n)} &middot; ${esc(shortClass(call.trip.c))}</span></span>` +
        `<span class="board-to">${isLast ? 'Terminates here' : esc(call.trip.h)}</span>` +
        `<span class="board-in">${waitText(seconds)}</span>` +
        `</button>`
      );
    })
    .join('');

  // The lines that call here, each once, in the order the board meets them.
  const lines = [...new Set(calls.map((call) => call.trip.r))];
  const swatches = lines
    .slice(0, SWATCHES)
    .map((id) => `<i style="--chip:${esc(bundle.routes[id].color)}"></i>`)
    .join('');
  // Where nothing stops, say how many drawn runs pass, so an empty board does
  // not read as a station no train reaches.
  const passing = calls.length
    ? 0
    : bundle.trips.filter((trip) => shows(trip) && trip.k.some((frame) => frame[3] === code)).length;
  const facts = [
    ...(rank ? [RANK_LABEL[rank]] : []),
    ...(calls.length
      ? [lines.length === 1 ? '1 line' : `${lines.length} lines`, calls.length === 1 ? '1 stop a day' : `${calls.length} stops a day`]
      : [`No train stops here${passing ? ` &middot; ${passing} pass through a day` : ''}`]),
  ].join(' &middot; ');

  const notes = [estimateNote(marked), placed ? '' : `<p class="muted small">${POSITION_NOTE}</p>`].join('');

  return `
    <div class="pane">
      <div class="pane-scroll">
        <div class="pane-head">
          <span class="overline">Station &middot; ${esc(code)}</span>
          <h2 class="pane-title">${placed ? '' : '<span class="muted">≈</span> '}${esc(stopName(bundle, code))}</h2>
          <p class="pane-sub"><span class="st-lines" aria-hidden="true">${swatches}</span>${facts}</p>
          <p class="pane-note">Stops only. Trains that pass through without stopping are not listed.</p>
          <button class="icon-btn icon-btn-quiet pane-close" type="button" data-action="close" aria-label="Close">${icon('x')}</button>
        </div>
        <div class="board-head" aria-hidden="true"><span>Time</span><span>Train</span><span>To</span><span>In</span></div>
        <div class="board" aria-label="Next departures">${rows || '<p class="pane-empty">No scheduled calls.</p>'}</div>
      </div>
      ${notes ? `<div class="pane-foot">${notes}</div>` : ''}
    </div>`;
}

/** The Station tab with nothing selected. */
export function renderNoStation(): string {
  return (
    '<div class="pane-empty"><strong>No station selected</strong>' +
    'Click a station on the map to see the trains that stop there next.</div>'
  );
}
