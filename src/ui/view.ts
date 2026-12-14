/**
 * What the viewer has chosen to see: a region (or the whole island), the routes
 * switched on, and whether FAKULTATIF runs are shown.
 *
 * Every layer asks this one object, so they cannot disagree: the trains, the
 * track, the departures board and the "next departure" note all take the same
 * routes and the same FAKULTATIF setting from here. A FAKULTATIF run is a
 * scheduled path that may not run, and is shown only when asked for.
 */
import type { Map as MapLibreMap } from 'maplibre-gl';
import type { BundleTrip, Network, RegionId, RouteId, StopCode } from '../data/bundle';
import type { StationRank } from '../map/stationLayer';
import { addTrackLayers, setVisibleRoutes } from '../map/trackLayer';
import {
  activeTrains,
  isShown,
  isVisible,
  secondsToNextDeparture,
  type TrainState,
  type Visibility,
} from '../sim/trains';
import { renderStationPanel } from './stationPanel';

/** A region's routes, or every route on the island for `null`. */
export function regionRoutes(net: Network, region: RegionId | null): RouteId[] {
  return region === null ? net.routeIds : (net.routeIdsByRegion.get(region) ?? []);
}

/** The runs of a route that are shown under `options`. */
export function shownRuns(net: Network, route: RouteId, options: Visibility = {}): BundleTrip[] {
  return (net.tripsByRoute.get(route) ?? []).filter((trip) => isShown(trip, options));
}

/**
 * The routes a region opens with: all of its routes that have a run to show. A
 * route whose every run is FAKULTATIF (19 of them, Ketandan among them) has
 * none by default, so it is neither listed nor on.
 */
export function defaultVisible(net: Network, region: RegionId | null = null, options: Visibility = {}): Set<RouteId> {
  return new Set(regionRoutes(net, region).filter((id) => shownRuns(net, id, options).length > 0));
}

export class View {
  /** The region shown, or null for All Java, the default. */
  region: RegionId | null;
  /** Routes switched on: always ones with a run to show. */
  readonly visible: Set<RouteId>;
  /**
   * Routes the viewer switched off, singly or with their group, since the
   * region was chosen. The FAKULTATIF toggle never switches these back on.
   */
  private readonly hidden = new Set<RouteId>();
  private showFakultatif = false;

  constructor(
    private readonly net: Network,
    region: RegionId | null = null,
  ) {
    this.region = region;
    this.visible = defaultVisible(net, region, this.options);
  }

  get fakultatif(): boolean {
    return this.showFakultatif;
  }

  /** The visibility options every layer is given. */
  get options(): Visibility {
    return { fakultatif: this.showFakultatif };
  }

  /** The region's routes that have a run to show: what the lines panel lists. */
  routes(): RouteId[] {
    return regionRoutes(this.net, this.region).filter((id) => shownRuns(this.net, id, this.options).length > 0);
  }

  /** Show a region, or the island for null, with all of its routes on. */
  setRegion(region: RegionId | null): void {
    this.region = region;
    this.hidden.clear();
    this.visible.clear();
    for (const id of defaultVisible(this.net, region, this.options)) this.visible.add(id);
  }

  /**
   * Show or hide FAKULTATIF runs. A route with only FAKULTATIF runs comes on
   * with them, unless the viewer switched it off, and goes off without them;
   * other routes stay as they are.
   */
  setFakultatif(on: boolean): void {
    if (on === this.showFakultatif) return;
    const before = this.options;
    this.showFakultatif = on;
    for (const id of regionRoutes(this.net, this.region)) {
      const had = shownRuns(this.net, id, before).length > 0;
      const has = shownRuns(this.net, id, this.options).length > 0;
      if (!had && has && !this.hidden.has(id)) this.visible.add(id);
      if (had && !has) this.visible.delete(id);
    }
  }

  /** Switch one route; returns whether it is now on. */
  toggleRoute(id: RouteId): boolean {
    this.setRoutes([id], !this.visible.has(id));
    return this.visible.has(id);
  }

  /**
   * Switch a set of routes all on or all off. Switched on, a route is drawn
   * once it has a run to show: a FAKULTATIF-only route in a group shown while
   * those runs are off comes on with them.
   */
  setRoutes(ids: readonly RouteId[], on: boolean): void {
    for (const id of ids) {
      if (on) {
        this.hidden.delete(id);
        if (shownRuns(this.net, id, this.options).length > 0) this.visible.add(id);
      } else {
        this.hidden.add(id);
        this.visible.delete(id);
      }
    }
  }

  /** Whether a run is drawn: its route is on and the run is shown. */
  shows(trip: BundleTrip): boolean {
    return isVisible(trip, this.visible, this.options);
  }

  /** The trains drawn at time of day `t`. */
  trains(t: number): TrainState[] {
    return activeTrains(this.net, t, this.visible, this.options);
  }

  /** When the next drawn train leaves, for when none is running. */
  nextDeparture(t: number): { at: number; wait: number } | null {
    return secondsToNextDeparture(this.net, t, this.visible, this.options);
  }

  /** A station's departures board at time of day `t`: the drawn runs only. */
  board(code: StopCode, t: number, rank?: StationRank): string {
    return renderStationPanel(this.net, code, t, (trip) => this.shows(trip), rank);
  }

  /** Add the track layers to the map, drawn for this view. */
  addTrack(map: MapLibreMap): void {
    addTrackLayers(map, this.net.bundle, this.visible, this.options);
  }

  /** Redraw the track after the routes or the FAKULTATIF setting changed. */
  drawTrack(map: MapLibreMap): void {
    setVisibleRoutes(map, this.net.bundle, this.visible, this.options);
  }
}
