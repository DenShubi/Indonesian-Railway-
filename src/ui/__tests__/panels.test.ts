import { describe, expect, it } from 'vitest';
import { assembleShape, buildNetwork } from '../../data/bundle';
import { EXPRESS, LOCAL, bundleOf } from '../../data/__tests__/fixtures';
import { trainAt } from '../../sim/trains';
import { tooltipMarkup } from '../tooltip';
import { renderTrainPanel } from '../trainPanel';

/** The route diagram's rows, name and whether each is marked done. */
function diagram(html: string): [string, boolean][] {
  return [...html.matchAll(/<li class="tl([^"]*)">.*?<span class="tl-name">([^<]*)<\/span>/g)].map(
    (m) => [m[2], m[1].includes('is-done')],
  );
}

describe('the tooltip', () => {
  it('names the next stop, not the next station run through', () => {
    // Standing at A, the express's next keyframes are its passes at B and C.
    const b = bundleOf([EXPRESS()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 0)!;
    expect(state.dwelling).toBe(true);
    const html = tooltipMarkup(b, state);
    expect(html).toContain('Next stop:</span> Delta');
    expect(html).not.toContain('Bravo');
  });

  it('names a local\'s next stop as the next keyframe', () => {
    const b = bundleOf([LOCAL()]);
    const state = trainAt(b.trips[0], assembleShape(b, b.trips[0]), 630)!;
    expect(tooltipMarkup(b, state)).toContain('Next stop:</span> Charlie');
  });
});

describe('the train panel', () => {
  it('marks a pass done only once the train has run through it', () => {
    const b = bundleOf([EXPRESS()]);
    const net = buildNetwork(b);
    const express = b.trips[0];
    const at = (time: number) => diagram(renderTrainPanel(net, trainAt(express, assembleShape(b, express), time)!, time, false));
    expect(at(300)).toEqual([['Alpha', true], ['Bravo', false], ['Charlie', false], ['Delta', false]]);
    expect(at(900)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
    expect(at(1500)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', true], ['Delta', false]]);
  });

  it('marks a stop done once left, and the one stood at while dwelling', () => {
    const b = bundleOf([LOCAL()]);
    const net = buildNetwork(b);
    const local = b.trips[0];
    const at = (time: number) => diagram(renderTrainPanel(net, trainAt(local, assembleShape(b, local), time)!, time, false));
    expect(at(630)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
    expect(at(900)).toEqual([['Alpha', true], ['Bravo', true], ['Charlie', false], ['Delta', false]]);
  });
});

