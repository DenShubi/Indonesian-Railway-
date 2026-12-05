/**
 * Departures board for one station, read straight off the timetable.
 */
import { isEstimated, stopName, type BundleTrip, type Network, type StopCall, type StopCode } from '../data/bundle';
import { isShown } from '../sim/trains';
import { esc } from './html';
import { POSITION_NOTE, estimateNote, timeMarkup } from './times';

const LIMIT = 10;
const DAY = 86400;

/**
 * Seconds from `time` (a time of day) until the call, wrapped into one day the
 * way secondsToNextDeparture wraps: a call's time may run past 86,400, the
 * timetable's next-day time for a run that crossed midnight, and such a call
 * happens every day at that time of day.
 */
function wait(call: StopCall, time: number): number {
  return (((call.departure - time) % DAY) + DAY) % DAY;
}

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
): string {
  const { bundle } = net;
  const calls = (net.callsByStop.get(code) ?? []).filter((call) => shows(call.trip));
  // Sorted by departure already, and the sort is stable: calls at one time of day
  // keep that order.
  const shown = calls
    .map((call) => ({ call, wait: wait(call, time) }))
    .sort((a, b) => a.wait - b.wait)
    .slice(0, LIMIT)
    .map(({ call }) => call);

  const placed = !bundle.stops[code]?.e;
  const marked = shown.some((call) => isEstimated(call.trip.k[call.idx]));
  const rows = shown
    .map((call) => {
      const route = bundle.routes[call.trip.r];
      const terminus = call.trip.k[call.trip.k.length - 1][3];
      const isLast = call.idx === call.trip.k.length - 1;
      return (
        `<tr data-action="select-train" data-trip="${esc(call.trip.n)}">` +
        `<td class="time">${timeMarkup(call.departure, isEstimated(call.trip.k[call.idx]))}</td>` +
        `<td class="route"><span class="chip-dot" style="--chip:${esc(route.color)}"></span>${esc(route.name)}</td>` +
        `<td class="dest">${isLast ? `terminates (${esc(stopName(bundle, terminus))})` : `for ${esc(call.trip.h)}`}</td>` +
        `<td class="num">${esc(call.trip.n)}</td>` +
        `</tr>`
      );
    })
    .join('');

  return `
    <div class="panel-head">
      <span>${placed ? '' : '<span class="muted">≈</span> '}${esc(stopName(bundle, code))} <span class="muted">${esc(code)}</span></span>
      <button class="x" type="button" data-action="close" aria-label="Close">&times;</button>
    </div>
    <div class="detail-body">
      <p class="status">Next departures</p>
      <table class="calls">
        <tbody>${rows || '<tr><td>no scheduled calls</td></tr>'}</tbody>
      </table>
      <p class="muted small">${calls.length} scheduled calls per day</p>
      ${estimateNote(marked)}
      ${placed ? '' : `<p class="muted small">${POSITION_NOTE}</p>`}
    </div>`;
}
