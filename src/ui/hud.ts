/**
 * The clock and the time controls: the sidebar's clock and train count (and
 * their copies in the floating status pill and the phone's top and time bars),
 * the view picker, play/pause, speed, "Now" and the time-of-day scrubber.
 */
import type { BundleRegion, RegionId } from '../data/bundle';
import { formatClock, SPEEDS, type Speed, type ServiceClock } from '../sim/clock';
import { esc } from './html';
import { icon } from './icons';

export interface Hud {
  /**
   * Called every frame; cheap enough to run at frame rate. `nextDeparture` is the
   * time of day service resumes, used only while nothing is running.
   */
  sync(trainCount: number, nextDeparture: number | null): void;
  /** Show the selected network, or null for all of Java, in the view pickers. */
  setRegion(region: BundleRegion | null): void;
}

/**
 * The view's name: a region's commuter line, whose published lines are all a
 * regional view lists, or for the island every train on Java - commuter,
 * intercity, local, airport and freight - rather than its commuter lines alone.
 */
export function boardTitle(region: BundleRegion | null): string {
  return region ? `${region.name} Commuter Line` : 'Every Train on Java';
}

/** The train count as the sidebar prints it. */
export function runningText(trainCount: number, nextDeparture: number | null): string {
  if (trainCount === 0) {
    return nextDeparture === null
      ? 'No trains running'
      : `No trains running · next at ${formatClock(nextDeparture, false)}`;
  }
  return trainCount === 1 ? '1 train running' : `${trainCount} trains running`;
}

export function initHud(
  clock: ServiceClock,
  regions: readonly BundleRegion[],
  onRegion: (id: RegionId | null) => void,
): Hud {
  const clockEls = [...document.querySelectorAll<HTMLElement>('.js-clock')];
  const countEls = [...document.querySelectorAll<HTMLElement>('.js-count')];
  const shortEls = [...document.querySelectorAll<HTMLElement>('.js-count-short')];
  const selects = [...document.querySelectorAll<HTMLSelectElement>('.region-select')];
  const playEl = document.getElementById('play') as HTMLButtonElement;
  const nowEl = document.getElementById('now') as HTMLButtonElement;
  const speedsEl = document.getElementById('speeds') as HTMLElement;
  const scrubEl = document.getElementById('scrub') as HTMLInputElement;

  // The whole day, not just the service window: trains that run past midnight are
  // out there in the small hours, and the scrubber has to be able to reach them.
  scrubEl.min = '0';
  scrubEl.max = String(24 * 3600);

  const options =
    '<option value="">All Java</option>' +
    regions.map((r) => `<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('');
  for (const select of selects) {
    select.innerHTML = options;
    select.addEventListener('change', () => onRegion(select.value === '' ? null : select.value));
  }

  for (const speed of SPEEDS) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'seg';
    button.dataset['speed'] = String(speed);
    button.textContent = `${speed}×`;
    button.setAttribute('aria-label', `${speed} times speed`);
    button.addEventListener('click', () => clock.setSpeed(speed as Speed));
    speedsEl.append(button);
  }

  playEl.addEventListener('click', () => clock.toggle());
  nowEl.addEventListener('click', () => clock.goLive());

  let scrubbing = false;
  scrubEl.addEventListener('pointerdown', () => {
    scrubbing = true;
  });
  scrubEl.addEventListener('pointerup', () => {
    scrubbing = false;
  });
  scrubEl.addEventListener('input', () => clock.setTime(Number(scrubEl.value)));

  let lastText = '';
  let lastCount = '';
  let lastPlaying: boolean | null = null;
  let lastSpeed = -1;
  let lastLive: boolean | null = null;
  let lastLiveDot: boolean | null = null;
  let lastScrub = -1;
  return {
    setRegion(region: BundleRegion | null) {
      for (const select of selects) select.value = region?.id ?? '';
    },
    sync(trainCount: number, nextDeparture: number | null) {
      const text = formatClock(clock.time);
      if (text !== lastText) {
        for (const el of clockEls) el.textContent = text;
        lastText = text;
      }
      const count = runningText(trainCount, nextDeparture);
      if (count !== lastCount) {
        for (const el of countEls) el.textContent = count;
        for (const el of shortEls) el.textContent = trainCount === 0 ? 'None running' : `${trainCount} running`;
        lastCount = count;
      }
      if (clock.playing !== lastPlaying) {
        playEl.innerHTML = icon(clock.playing ? 'pause' : 'play');
        playEl.setAttribute('aria-label', clock.playing ? 'Pause' : 'Play');
        lastPlaying = clock.playing;
      }
      const live = clock.live && clock.playing;
      if (live !== lastLiveDot) {
        // The red dot: the clock is the wall clock, and running.
        document.getElementById('app')?.classList.toggle('is-live', live);
        lastLiveDot = live;
      }
      if (clock.live !== lastLive) {
        nowEl.classList.toggle('is-active', clock.live);
        nowEl.setAttribute('aria-pressed', String(clock.live));
        lastLive = clock.live;
      }
      if (clock.speed !== lastSpeed) {
        for (const button of speedsEl.children) {
          const on = button.getAttribute('data-speed') === String(clock.speed);
          button.classList.toggle('is-active', on);
          button.setAttribute('aria-pressed', String(on));
        }
        lastSpeed = clock.speed;
      }
      const at = Math.round(clock.time) % (24 * 3600);
      if (!scrubbing && at !== lastScrub) {
        scrubEl.value = String(at);
        scrubEl.style.setProperty('--pct', `${((at / (24 * 3600)) * 100).toFixed(2)}%`);
        lastScrub = at;
      }
    },
  };
}
