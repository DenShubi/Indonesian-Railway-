/**
 * Sanity check on the animation bundle, run with: npm run verify:geometry
 *
 * The bundle stores each piece of track once, as a segment {c, d} keyed "A>B",
 * and each trip as the keys of its segments (g) and one keyframe per printed
 * row (k: [arr, dep, km, code, flags]). A trip's line is its segments laid end
 * to end. This fails on anything that would break the animation:
 *   - a segment whose coordinates and distances disagree: d not starting at 0,
 *     going backwards, of a different length from c, or not the length of c
 *   - a trip naming a route, stop or segment the bundle does not hold, or a
 *     segment no trip uses
 *   - a trip whose segments do not meet end to end, or that has not one
 *     segment between each two keyframes, or whose segment between two
 *     keyframes does not run from the first's station to the second's
 *   - keyframe km going backwards, or outside the trip's assembled length, or
 *     not where its segments join
 *   - times going backwards, or a departure before its arrival
 *   - a trip turning back sharply where two of its segments meet, bar the
 *     reversals REVERSALS names, at a stop long enough to change ends. A run
 *     whose stations are out of order is drawn doubling back at a joint.
 *
 * Reports (without failing) how far each station's marker sits from the point
 * its trains are drawn at. A routing point (build_shapes.POINTS) can sit up to
 * 0.7 km from its marker on purpose; anything else over a few hundred metres means the
 * station's coordinate or its track is wrong.
 */
import { readFile } from 'node:fs/promises';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
// A path on the command line checks that bundle instead, so a broken copy can
// be held to the same rules.
const path = process.argv[2] ?? resolve(root, 'data/bundle.json');
const bundle = JSON.parse(await readFile(path, 'utf8'));

// Keyframe km are the segments' lengths summed joint by joint and rounded to
// the metre at each, as make_bundle.py sums them. Allow half a metre for
// rounding a tie the other way.
const round3 = (x) => Math.round(x * 1000) / 1000;
const SLACK_KM = 0.0005 + 1e-9;

function haversineKm(a, b) {
  const p = Math.PI / 180;
  const h =
    Math.sin(((b[1] - a[1]) * p) / 2) ** 2 +
    Math.cos(a[1] * p) * Math.cos(b[1] * p) * Math.sin(((b[0] - a[0]) * p) / 2) ** 2;
  return 2 * 6371.0088 * Math.asin(Math.sqrt(h));
}

function pointAtDist({ c, d }, km) {
  const last = d.length - 1;
  if (km <= d[0]) return c[0];
  if (km >= d[last]) return c[last];
  let lo = 0;
  let hi = last;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (d[mid] <= km) lo = mid;
    else hi = mid;
  }
  const span = d[hi] - d[lo];
  const f = span > 1e-9 ? (km - d[lo]) / span : 0;
  return [c[lo][0] + (c[hi][0] - c[lo][0]) * f, c[lo][1] + (c[hi][1] - c[lo][1]) * f];
}

// A heading change over TURN_LIMIT degrees within TURN_SPAN metres either side
// of where two segments meet is a train turning round (build_shapes.py's
// TURN_SPAN and TURN_LIMIT). No curve on a running line is that tight.
const TURN_SPAN_M = 40;
const TURN_LIMIT_DEG = 100;

// The joints a run really does turn round at, as build_shapes.REVERSALS names
// them: "before station after" -> the minutes the run must stand there, timed,
// to change ends. tests/test_verify.py holds this to build_shapes.REVERSALS.
const REVERSALS = {
  'SGU SDT SB': 30, // the Ketandan freight reverses in Sidotopo yard
  'SB SDT SGU': 30,
  'KDO SLO SK': 5, // the Bandara SMO sets change ends at Solo Balapan
  'SK SLO KDO': 5,
};

/** Radians, of the way from p to q ([lon, lat]) on a local plane. */
function heading(p, q) {
  return Math.atan2(q[1] - p[1], (q[0] - p[0]) * Math.cos((p[1] * Math.PI) / 180));
}

/**
 * Degrees a run turns where segment `into` ends and segment `out` begins: the
 * sharpest turn at any point within TURN_SPAN_M of the joint, each point's turn
 * taken between its heading from the point TURN_SPAN_M back and its heading to
 * the point TURN_SPAN_M on, as build_shapes.joint_turn() takes it.
 */
function jointTurn(into, out) {
  const path = into.concat(out.slice(1));
  const at = [0];
  for (let i = 1; i < path.length; i += 1) at.push(at[i - 1] + haversineKm(path[i - 1], path[i]) * 1000);
  const near = at[into.length - 1];
  let worst = 0;
  for (let i = 1; i < path.length - 1; i += 1) {
    if (Math.abs(at[i] - near) > TURN_SPAN_M) continue;
    let j = i - 1;
    while (j > 0 && at[i] - at[j] < TURN_SPAN_M) j -= 1;
    let k = i + 1;
    while (k < path.length - 1 && at[k] - at[i] < TURN_SPAN_M) k += 1;
    const turn = heading(path[i], path[k]) - heading(path[j], path[i]);
    const wrapped = ((((turn + Math.PI) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)) - Math.PI;
    worst = Math.max(worst, (Math.abs(wrapped) * 180) / Math.PI);
  }
  return worst;
}

/** The station code at one end of a segment key, without any routing point. */
const station = (end) => end.split('@')[0];

const errors = [];

// --- the segment library ---
for (const [key, seg] of Object.entries(bundle.segments)) {
  const { c, d } = seg;
  if (!Array.isArray(c) || !Array.isArray(d) || c.length < 2 || c.length !== d.length) {
    errors.push(`segment ${key}: ${c?.length} points against ${d?.length} distances`);
    continue;
  }
  if (d[0] !== 0) errors.push(`segment ${key}: starts at ${d[0]} km, not 0`);
  let length = 0;
  for (let i = 1; i < c.length; i += 1) {
    if (d[i] < d[i - 1]) errors.push(`segment ${key}: d goes backwards at point ${i}`);
    length += haversineKm(c[i - 1], c[i]);
  }
  // Coordinates are rounded to 1e-5 degrees, about a metre a point.
  if (Math.abs(length - d[d.length - 1]) > 0.01 + 0.001 * length) {
    errors.push(`segment ${key}: d says ${d[d.length - 1]} km, its points ${length.toFixed(3)}`);
  }
}

// --- the trips ---
const used = new Set();
/** "into out" -> degrees turned where the two segments meet, measured once */
const turns = new Map();
const reversals = [];
/** stop code -> smallest distance from its marker to where a train is drawn there */
const offsets = new Map();
let keyframes = 0;

for (const trip of bundle.trips) {
  const id = `KA ${trip.n}`;
  if (!bundle.routes[trip.r]) errors.push(`${id}: unknown route ${trip.r}`);
  const segs = trip.g.map((key) => bundle.segments[key]);
  const missing = trip.g.filter((key, i) => !segs[i]);
  if (missing.length) {
    errors.push(`${id}: unknown segments ${missing.join(', ')}`);
    continue;
  }
  trip.g.forEach((key) => used.add(key));
  if (trip.g.length !== trip.k.length - 1) {
    errors.push(`${id}: ${trip.g.length} segments between ${trip.k.length} keyframes`);
    continue;
  }
  // As src/data/bundle.ts's validate() holds it: segment i joins keyframe i to i + 1.
  const joined = trip.g.findIndex((key, i) => {
    const [from, to] = key.split('>');
    return station(from) !== trip.k[i][3] || station(to ?? '') !== trip.k[i + 1][3];
  });
  if (joined >= 0) {
    errors.push(`${id}: segment ${trip.g[joined]} between keyframes ` +
      `${trip.k[joined][3]} and ${trip.k[joined + 1][3]}`);
    continue;
  }

  // Joints: where each keyframe sits on the assembled line.
  const joints = [0];
  for (let i = 0; i < segs.length; i += 1) {
    if (i > 0) {
      const [x0, y0] = segs[i - 1].c[segs[i - 1].c.length - 1];
      const [x1, y1] = segs[i].c[0];
      if (x0 !== x1 || y0 !== y1) errors.push(`${id}: ${trip.g[i - 1]} and ${trip.g[i]} do not meet`);
    }
    joints.push(round3(joints[i] + segs[i].d[segs[i].d.length - 1]));
  }
  const length = joints[joints.length - 1];

  for (let i = 1; i < segs.length; i += 1) {
    const pair = `${trip.g[i - 1]} ${trip.g[i]}`;
    if (!turns.has(pair)) turns.set(pair, jointTurn(segs[i - 1].c, segs[i].c));
    const deg = turns.get(pair);
    if (deg <= TURN_LIMIT_DEG) continue;
    const [arrival, departure, , code, flags] = trip.k[i];
    const codes = `${station(trip.g[i - 1].split('>')[0])} ${code} ${station(trip.g[i].split('>')[1])}`;
    const minutes = REVERSALS[codes];
    // A timed stop (no pass or estimated bit) standing long enough to change ends.
    if (minutes !== undefined && flags === 0 && departure - arrival >= minutes * 60) {
      reversals.push(`${id} at ${code}, ${deg.toFixed(0)} degrees`);
    } else {
      errors.push(`${id} @ ${code}: turns ${deg.toFixed(0)} degrees where ${trip.g[i - 1]} meets ${trip.g[i]}`);
    }
  }

  let prevDist = -Infinity;
  let prevTime = -Infinity;
  trip.k.forEach(([arrival, departure, km, code], i) => {
    keyframes += 1;
    const stop = bundle.stops[code];
    if (!stop) errors.push(`${id}: unknown stop ${code}`);
    if (km < prevDist) errors.push(`${id} @ ${code}: km goes backwards (${km} < ${prevDist})`);
    if (km < 0 || km > length + SLACK_KM) {
      errors.push(`${id} @ ${code}: km ${km} outside its line's 0-${length.toFixed(3)}`);
    }
    if (Math.abs(km - joints[i]) > SLACK_KM) {
      errors.push(`${id} @ ${code}: km ${km}, but its segments join at ${joints[i].toFixed(3)}`);
    }
    if (arrival < prevTime) errors.push(`${id} @ ${code}: arrives ${arrival}, before ${prevTime}`);
    if (departure < arrival) errors.push(`${id} @ ${code}: departs before it arrives`);
    prevDist = km;
    prevTime = departure;

    if (stop) {
      // The keyframe's point: the start of its segment out, or the end of the last.
      const at = i < segs.length ? segs[i].c[0] : pointAtDist(segs[i - 1], Infinity);
      const off = haversineKm(at, [stop.x, stop.y]) * 1000;
      const seen = offsets.get(code);
      if (seen === undefined || off < seen) offsets.set(code, off);
    }
  });
}

const unused = Object.keys(bundle.segments).filter((key) => !used.has(key));
if (unused.length) errors.push(`segments no trip uses: ${unused.join(', ')}`);

const bands = { '<100 m': 0, '100-300 m': 0, '300 m-1 km': 0, '>1 km': 0 };
for (const off of offsets.values()) {
  if (off < 100) bands['<100 m'] += 1;
  else if (off < 300) bands['100-300 m'] += 1;
  else if (off < 1000) bands['300 m-1 km'] += 1;
  else bands['>1 km'] += 1;
}

console.log(
  `${bundle.trips.length} trips, ${keyframes} keyframes, ` +
    `${Object.keys(bundle.segments).length} segments, ${offsets.size} stations`,
);
console.log('\nstation marker vs where its trains are drawn (the nearest of its calls):');
for (const [band, n] of Object.entries(bands)) console.log(`  ${band.padEnd(12)} ${n}`);

console.log(`
reversals where two segments meet, named in REVERSALS: ${reversals.join('; ') || 'none'}`);

const worst = [...offsets.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
console.log('\nlargest offsets:');
for (const [code, off] of worst) {
  console.log(`  ${code.padEnd(5)} ${bundle.stops[code].n.padEnd(22)} ${(off / 1000).toFixed(2)} km`);
}

if (errors.length) {
  console.error(`\n${errors.length} structural problem(s):`);
  for (const line of errors.slice(0, 30)) console.error(`  - ${line}`);
  process.exit(1);
}
console.log(
  '\nstructure OK: segments measure their points, references resolve, ' +
    'trips meet end to end without turning back, km and times are monotonic',
);
