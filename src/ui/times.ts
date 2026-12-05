/**
 * Timetable times as the panels print them. A time the timetable does not print
 * (an untimed row, estimated by distance between the printed times either side)
 * is never shown as a printed one: it carries a mark, `≈ 20:09`, in the muted
 * style, and a card that shows one says once what the mark means.
 */
import { formatClock } from '../sim/clock';

/** What the mark means, said once on any card that shows one. */
export const ESTIMATE_NOTE =
  '≈ marks an estimated time: the timetable prints none for that stop, so it is placed by distance between the printed times either side.';

/** What the mark on a station's name means, said once on its board. */
export const POSITION_NOTE =
  '≈ marks an estimated position: no source places this station, so it is drawn on the track between the nearest placed stations either side of it in the timetable.';

/** A time of day as `20:09`, or `≈ 20:09` in the muted style where it is estimated. */
export function timeMarkup(seconds: number, estimated: boolean): string {
  const text = formatClock(seconds, false);
  return estimated ? `<span class="muted">≈&nbsp;${text}</span>` : `<span>${text}</span>`;
}

/** The explanation, as a paragraph for the foot of a card, or '' where nothing is marked. */
export function estimateNote(shown: boolean): string {
  return shown ? `<p class="muted small">${ESTIMATE_NOTE}</p>` : '';
}
