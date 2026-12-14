/**
 * Indonesian Railway Visualizer - every timetabled train on Java, from GAPEKA 2026.
 *
 * Positions are derived from the published timetable, not from a live feed: no
 * public realtime source exists for this network. activeTrains() is the single
 * seam a future live adapter would replace.
 */
import 'maplibre-gl/dist/maplibre-gl.css';
import './styles.css';

import { Marker, type Map as MapLibreMap, type PointLike } from 'maplibre-gl';
import {
  assembleShape,
  buildNetwork,
  loadBundle,
  regionBounds,
  type Bbox,
  type Network,
  type RegionId,
  type StopCode,
} from './data/bundle';
import { ServiceClock } from './sim/clock';
import { activeTrains, trainAt, type TrainState } from './sim/trains';
import { createMap, flattenBasemap, GROUND, GROUND_DARK, tuneBuildings } from './map/basemap';
import { daylightTint } from './map/daylight';
import {
  addStationLayers,
  corridorsOf,
  enableStationHover,
  setStationTheme,
  setVisibleStationRegions,
  stationRank,
  STATION_CIRCLE_LAYER,
} from './map/stationLayer';
import { setTrackTheme } from './map/trackLayer';
import { TrainLayer } from './map/trainLayer';
import { esc } from './ui/html';
import { initHud } from './ui/hud';
import { icon } from './ui/icons';
import { initLinePanel } from './ui/linePanel';
import { initShell } from './ui/shell';
import { renderNoStation } from './ui/stationPanel';
import { renderNoTrain, renderNotRunning, renderTrainPanel } from './ui/trainPanel';
import { initTooltip } from './ui/tooltip';
import { View } from './ui/view';

// Guard the join as well as normalising `base` in vite.config.ts: a base without
// a trailing slash silently produces a URL one directory too high.
const BASE_URL = import.meta.env.BASE_URL.endsWith('/')
  ? import.meta.env.BASE_URL
  : `${import.meta.env.BASE_URL}/`;
const BUNDLE_URL = `${BASE_URL}data/bundle.json`;

/** Java, for the first frame of the map while the timetable is still loading. */
const JAVA: Bbox = { west: 105.2, south: -8.8, east: 114.6, north: -5.9 };

/** Degrees of bearing per second while the camera circles a followed train. */
const ORBIT_RATE = 1.5;

/** The bearing the map opens at. */
const BEARING = -18;

/* ---------- loading ---------- */

const loadingEl = document.getElementById('loading') as HTMLElement;

/** Move the loading card's bar to `fraction` (0-1) and name the step. */
function loadingStep(step: string, fraction: number): void {
  const pct = Math.round(Math.min(1, Math.max(0, fraction)) * 100);
  loadingEl.style.setProperty('--progress', `${pct}%`);
  (loadingEl.querySelector('.loading-step') as HTMLElement).textContent = step;
  (loadingEl.querySelector('.loading-pct') as HTMLElement).textContent = `${pct}%`;
}

function loadingFailed(message: string): void {
  loadingEl.classList.add('is-error');
  (loadingEl.querySelector('.loading-title') as HTMLElement).textContent = 'Could not load the timetable';
  (loadingEl.querySelector('.loading-meta') as HTMLElement).textContent = message;
  (loadingEl.querySelector('.loading-bar') as HTMLElement).hidden = true;
  (loadingEl.querySelector('.loading-row') as HTMLElement).hidden = true;
}

/** The download's share of the bar; building and drawing take the rest. */
const DOWNLOAD_SHARE = 0.8;

async function boot(): Promise<void> {
  const app = document.getElementById('app') as HTMLElement;
  const trainPane = document.getElementById('panel-train') as HTMLElement;
  const stationPane = document.getElementById('panel-station') as HTMLElement;
  const followPill = document.getElementById('follow-pill') as HTMLElement;
  const nightfallEl = document.getElementById('nightfall') as HTMLElement;
  const linesEl = document.getElementById('lines') as HTMLElement;
  const stillness = window.matchMedia('(prefers-reduced-motion: reduce)');

  linesEl.innerHTML = `<div class="skeleton" aria-hidden="true">${'<span></span>'.repeat(9)}</div>`;
  trainPane.innerHTML = renderNoTrain();
  stationPane.innerHTML = renderNoStation();

  // The map starts drawing while the timetable downloads, so the card sits over
  // the island rather than a blank pane.
  const map = createMap(document.getElementById('map') as HTMLElement, JAVA);
  const mapLoaded = new Promise<void>((resolve) => map.once('load', () => resolve()));
  map.on('error', (event) => {
    console.error('[map]', event.error?.message ?? event);
  });

  let follow = false;
  /** True once the camera has arrived at a followed train and may start to circle. */
  let orbiting = false;
  let fitRegion: (duration: number, bearing?: number) => void = () => {};
  /** Restyle the map for the theme; set once the layers are on it. */
  let applyTheme: (dark: boolean) => void = () => {};
  const shell = initShell(map, {
    reset() {
      follow = false;
      orbiting = false;
      fitRegion(stillness.matches ? 0 : 700, 0);
    },
    resized() {},
    theme(dark) {
      applyTheme(dark);
    },
  });

  let net: Network;
  try {
    // A compressed response does not say how big the timetable is unpacked;
    // the bar then eases towards the download's share instead.
    net = buildNetwork(
      await loadBundle(BUNDLE_URL, (received, total) => {
        const fraction = total ? received / total : 1 - Math.exp(-received / 1_500_000);
        loadingStep(`Downloading the timetable… ${(received / 1e6).toFixed(1)} MB`, fraction * DOWNLOAD_SHARE);
      }),
    );
  } catch (error) {
    loadingFailed((error as Error).message);
    return;
  }

  loadingStep('Building routes…', 0.88);
  (loadingEl.querySelector('.loading-meta') as HTMLElement).textContent =
    `GAPEKA 2026 · ${net.bundle.trips.length.toLocaleString('en')} train runs · ` +
    `${Object.keys(net.bundle.stops).length.toLocaleString('en')} stations`;
  // Let the card paint the step before the corridors are worked out.
  await new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));

  const clock = new ServiceClock();
  // All Java, with FAKULTATIF runs off: the island is the real view now that it
  // has every train, and the regions are one click away in the lines panel.
  const view = new View(net);
  const colors = Object.fromEntries(
    Object.entries(net.bundle.routes).map(([id, route]) => [id, route.color]),
  );
  const corridors = corridorsOf(net.bundle);

  let selectedTrain: string | null = null;
  let selectedStation: StopCode | null = null;
  let states: TrainState[] = [];
  let layersReady = false;

  const bounds = () => {
    const current = net.regions.find((r) => r.id === view.region);
    return current ? regionBounds(current) : net.bbox;
  };

  /**
   * Fit the current region. A tilted camera sees a trapezoid, so the far corners
   * of a very wide fit fall outside the screen - flatten the view when showing
   * the whole island, and tilt back in for a single network.
   */
  fitRegion = (duration: number, bearing?: number) => {
    const b = bounds();
    const folded = app.dataset['sidebar'] === 'rail' && !shell.phone;
    const detail = shell.tab !== 'lines';
    // Below 1200 px a train's or station's panel takes the lines panel's place.
    const linesShown = !folded && !(detail && window.innerWidth < 1200);
    map.fitBounds([[b.west, b.south], [b.east, b.north]], {
      // Clear of whatever floats over the map: on a phone the top bar and the
      // sheet; otherwise the top bar, the time bar and the panels either side.
      padding: shell.phone
        ? { top: 110, bottom: 160, left: 24, right: 24 }
        : { top: 90, bottom: 90, left: linesShown ? 360 : 60, right: detail ? 420 : 80 },
      duration,
      pitch: view.region ? 55 : 15,
      ...(bearing === undefined ? {} : { bearing }),
    });
  };

  const trainLayer = new TrainLayer(colors);
  const tooltip = initTooltip(net);

  const stationRegions = () => new Set(view.region ? [view.region] : []);

  function setRegion(id: RegionId | null): void {
    if (id === view.region) return;
    view.setRegion(id);
    panel.refresh();
    if (layersReady) {
      view.drawTrack(map);
      setVisibleStationRegions(map, stationRegions());
    }
    clearSelection();
    countLines();
    hud.setRegion(net.regions.find((r) => r.id === view.region) ?? null);
    fitRegion(stillness.matches ? 0 : 900);
  }

  const hud = initHud(clock, net.regions, setRegion);
  const panel = initLinePanel(net, view, {
    region: setRegion,
    lines: viewChanged,
    fakultatif: viewChanged,
  });
  hud.setRegion(net.regions.find((r) => r.id === view.region) ?? null);

  /** The lines panel's counts: lines listed, and how many of them are on. */
  function countLines(): void {
    const listed = view.routes().length;
    const on = view.routes().filter((id) => view.visible.has(id)).length;
    for (const el of document.querySelectorAll('.js-lines-count')) el.textContent = `${listed} lines`;
    for (const el of document.querySelectorAll('.js-lines-shown')) el.textContent = `${on} of ${listed} shown`;
  }
  countLines();

  loadingStep('Drawing the map…', 0.95);
  await mapLoaded;
  flattenBasemap(map);
  tuneBuildings(map);
  view.addTrack(map);
  addStationLayers(map, net, corridors);
  map.addLayer(trainLayer);
  enableStationHover(map);
  setVisibleStationRegions(map, stationRegions());
  applyTheme = (dark: boolean) => {
    flattenBasemap(map, dark ? GROUND_DARK : GROUND);
    tuneBuildings(map, dark ? GROUND_DARK : GROUND);
    setTrackTheme(map, dark);
    setStationTheme(map, dark);
    trainLayer.setTheme(dark);
    map.triggerRepaint();
  };
  if (shell.dark) applyTheme(true);
  layersReady = true;
  loadingStep('Ready', 1);
  loadingEl.remove();
  app.classList.remove('is-loading');
  fitRegion(0, BEARING);

  /* ---------- selection ---------- */

  const selectedState = (): TrainState | null =>
    selectedTrain === null ? null : (states.find((state) => state.trip.n === selectedTrain) ?? null);

  let trainSignature = '';
  let stationSignature = '';

  function renderTrain(force = false): void {
    if (selectedTrain === null) {
      if (trainSignature !== 'none' || force) {
        trainPane.innerHTML = renderNoTrain();
        trainSignature = 'none';
      }
      return;
    }
    const state = selectedState();
    if (!state) {
      // The train has finished its run, or not yet begun it. One whose line or
      // FAKULTATIF runs were switched off is let go in viewChanged().
      const signature = `gone:${selectedTrain}`;
      if (signature !== trainSignature || force) {
        trainPane.innerHTML = renderNotRunning(selectedTrain);
        trainSignature = signature;
      }
      return;
    }
    const signature = [
      state.trip.n,
      state.nextIndex,
      state.dwelling,
      follow,
      Math.round(state.distance * 2),
      Math.floor(clock.time / 30),
    ].join(':');
    if (signature === trainSignature && !force) return;
    const scroller = trainPane.querySelector('.pane-scroll');
    const top = scroller?.scrollTop ?? null;
    trainPane.innerHTML = renderTrainPanel(net, state, clock.time, follow);
    const fresh = trainPane.querySelector('.pane-scroll');
    if (fresh && top !== null && trainSignature.startsWith(`${state.trip.n}:`)) fresh.scrollTop = top;
    trainSignature = signature;
  }

  function renderStation(force = false): void {
    if (selectedStation === null) {
      if (stationSignature !== 'none' || force) {
        stationPane.innerHTML = renderNoStation();
        stationSignature = 'none';
      }
      return;
    }
    const signature = `${selectedStation}:${Math.floor(clock.time / 30)}`;
    if (signature === stationSignature && !force) return;
    stationPane.innerHTML = view.board(selectedStation, clock.time, stationRank(selectedStation, corridors));
    stationSignature = signature;
  }

  /** The pill over the map while a train is followed. */
  function renderFollowPill(): void {
    const state = selectedState();
    if (!follow || !state) {
      followPill.hidden = true;
      return;
    }
    const name = net.bundle.routes[state.trip.r].name;
    followPill.innerHTML =
      `${icon('locate')}<span>Following ${esc(name)} <span class="muted">${stillness.matches ? 'camera locked' : 'slow orbit'}</span></span>` +
      `<button class="link-btn" type="button" data-action="unfollow">Stop <kbd>Esc</kbd></button>`;
    followPill.hidden = false;
  }

  /** The flag over a selected station. */
  const flag = document.createElement('div');
  flag.className = 'station-flag';
  const flagMarker = new Marker({ element: flag, anchor: 'bottom', offset: [0, -10] });

  function placeFlag(): void {
    if (selectedStation === null) {
      flagMarker.remove();
      return;
    }
    const stop = net.bundle.stops[selectedStation];
    const at = net.stationPositions.get(selectedStation)?.points[0] ?? [stop.x, stop.y];
    flag.textContent = `${stop.e ? '≈ ' : ''}${stop.n}`;
    flagMarker.setLngLat(at as [number, number]).addTo(map);
  }

  function setFollow(on: boolean): void {
    follow = on;
    // The camera is handed over in two stages: a long ease onto the train, then
    // the frame loop takes it. Circling before it has arrived fights the ease.
    orbiting = false;
    const state = selectedState();
    if (follow && state) {
      map.easeTo({
        center: [state.lon, state.lat],
        zoom: Math.max(map.getZoom(), 13.2),
        pitch: 62,
        duration: stillness.matches ? 0 : 1800,
        essential: true,
      });
      map.once('moveend', () => {
        if (follow) orbiting = true;
      });
    }
    renderTrain(true);
    renderFollowPill();
  }

  function selectTrain(tripId: string): void {
    if (selectedTrain !== tripId) {
      follow = false;
      orbiting = false;
    }
    selectedTrain = tripId;
    renderTrain(true);
    renderFollowPill();
    shell.setTab('train', true);
  }

  function selectStation(code: StopCode): void {
    selectedStation = code;
    renderStation(true);
    placeFlag();
    shell.setTab('station', true);
  }

  /**
   * After lines or FAKULTATIF runs were switched: redraw the track, let go of a
   * selected train that is no longer drawn (a hidden train is not "not
   * running"), and re-read an open departures board, which lists drawn runs only.
   */
  function viewChanged(): void {
    if (layersReady) view.drawTrack(map);
    countLines();
    if (selectedTrain !== null) {
      const tripId = selectedTrain;
      const trip = net.bundle.trips.find((candidate) => candidate.n === tripId);
      if (trip && !view.shows(trip)) clearTrain();
    }
    renderTrain(true);
    renderStation(true);
  }

  function clearTrain(): void {
    selectedTrain = null;
    follow = false;
    orbiting = false;
    renderTrain(true);
    renderFollowPill();
  }

  function clearStation(): void {
    selectedStation = null;
    renderStation(true);
    placeFlag();
  }

  function clearSelection(): void {
    clearTrain();
    clearStation();
    shell.setTab('lines');
  }

  trainPane.addEventListener('click', (event) => {
    const target = (event.target as HTMLElement).closest('[data-action]') as HTMLElement | null;
    const action = target?.dataset['action'];
    if (action === 'close') {
      clearTrain();
      shell.setTab(selectedStation === null ? 'lines' : 'station');
    } else if (action === 'follow') {
      setFollow(!follow);
    }
  });

  followPill.addEventListener('click', (event) => {
    if ((event.target as HTMLElement).closest('[data-action="unfollow"]')) setFollow(false);
  });

  stationPane.addEventListener('click', (event) => {
    const target = (event.target as HTMLElement).closest('[data-action]') as HTMLElement | null;
    if (!target) return;
    const action = target.dataset['action'];
    if (action === 'close') {
      clearStation();
      shell.setTab(selectedTrain === null ? 'lines' : 'train');
      return;
    }
    if (action === 'select-train') {
      const tripId = target.dataset['trip'];
      if (!tripId) return;
      const trip = net.bundle.trips.find((candidate) => candidate.n === tripId);
      // The board lists drawn runs only; never select one that is not drawn.
      if (!trip || !view.shows(trip)) return;
      const state = trainAt(trip, assembleShape(net.bundle, trip), clock.time);
      if (state) map.easeTo({ center: [state.lon, state.lat], zoom: 12.5, duration: stillness.matches ? 0 : 900 });
      selectTrain(tripId);
    }
  });

  map.on('click', (event) => {
    const train = trainLayer.pick(event.point);
    if (train) {
      selectTrain(train.trip.n);
      return;
    }
    // A few pixels of slack: station dots are small at city zoom levels.
    const slack = 7;
    const box: [PointLike, PointLike] = [
      [event.point.x - slack, event.point.y - slack],
      [event.point.x + slack, event.point.y + slack],
    ];
    const station = layersReady
      ? map.queryRenderedFeatures(box, { layers: [STATION_CIRCLE_LAYER] })[0]
      : undefined;
    const code = station?.properties?.['code'];
    if (typeof code === 'string') selectStation(code);
    else clearSelection();
  });

  let hoverCursor = '';
  map.on('mousemove', (event) => {
    const train = trainLayer.pick(event.point);
    if (train) tooltip.show(train, event.point.x, event.point.y);
    else tooltip.hide();

    const wanted = train ? 'pointer' : '';
    if (wanted === hoverCursor) return;
    hoverCursor = wanted;
    const canvas = map.getCanvas();
    // Leave the station layer's own cursor alone.
    if (wanted || canvas.style.cursor === 'pointer') canvas.style.cursor = wanted;
  });

  // The card is pinned to a pixel, and the fleet moves under it: anything that
  // moves the camera, or the pointer leaving the map, takes it away.
  for (const event of ['mouseout', 'dragstart', 'zoomstart', 'rotatestart'] as const) {
    map.on(event, () => tooltip.hide());
  }

  // A drag or a zoom by hand ends following: the viewer has taken the camera.
  map.on('dragstart', () => {
    if (follow) setFollow(false);
  });

  document.addEventListener('keydown', (event) => {
    const typing = event.target instanceof Element && event.target.matches('input, button, select, textarea');
    if (event.key === 'Escape') {
      // One step back at a time: following, then focus mode, then the selection.
      if (follow) setFollow(false);
      else if (shell.focus) shell.setFocus(false);
      else clearSelection();
      return;
    }
    if (event.code === 'Space' && !typing) {
      event.preventDefault();
      clock.toggle();
    }
  });

  /* ---------- frame loop ---------- */

  let lastFrameTime = 0;
  let lastTint = '';

  function frame(frameTime: number): void {
    // Seconds of wall clock since the last frame, for anything that moves at a
    // rate rather than a step. Clamped: a backgrounded tab resumes with a gap.
    const elapsed = lastFrameTime ? Math.min((frameTime - lastFrameTime) / 1000, 0.1) : 0;
    lastFrameTime = frameTime;

    clock.advance(frameTime);
    // The trains always glide: their movement is the timetable itself, not
    // decoration, so reduced motion takes away the camera's easing and circling
    // but not this.
    states = view.trains(clock.time);

    if (layersReady) {
      trainLayer.setTrains(states, selectedTrain);
      map.triggerRepaint();
    }

    if (follow && orbiting) {
      const state = selectedState();
      // Hold the train in the middle and drift the bearing around it - about one
      // turn every four minutes, slow enough to read as the world moving rather
      // than the camera being swung.
      if (state) {
        map.jumpTo({
          center: [state.lon, state.lat],
          bearing: stillness.matches ? map.getBearing() : map.getBearing() + ORBIT_RATE * elapsed,
        });
      }
    }

    const tint = daylightTint(clock.time);
    if (tint !== lastTint) {
      nightfallEl.style.backgroundColor = tint;
      lastTint = tint;
    }

    // Only worth computing when the map is empty and the viewer needs telling why.
    const next = states.length === 0 ? view.nextDeparture(clock.time) : null;
    hud.sync(states.length, next?.at ?? null);
    renderTrain();
    renderStation();
    if (follow && followPill.hidden) renderFollowPill();
    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);
  exposeDebug(map, net, clock, trainLayer, view);
}

/** Small handle for poking at the running app from the browser console. */
function exposeDebug(
  map: MapLibreMap,
  net: Network,
  clock: ServiceClock,
  trainLayer: TrainLayer,
  view: View,
): void {
  (window as unknown as Record<string, unknown>)['jtv'] = { map, net, clock, trainLayer, view, activeTrains };
}

void boot();
