// THE ENCODING. Everything that turns a measured number into geometry lives here.
//
//   extra minutes in the air  ->  laps of ink round the ruler (one lap = one minute)
//                                 and height on the ruler (each lap climbs one graduation)
//   95% interval              ->  a brass caliper clamped on the ruler from ci_lo to ci_hi
//   busy or quiet months      ->  dark ink, or diluted ink on a second ruler
//   descriptive class         ->  black ink, outside the blue of the pooled estimate
//
// The ruler is a real object with a fixed scale (assets/README.md), so nothing is
// rescaled to the data. No figure is written in this file.
import { Vector3 } from '../vendor/three.bundle.js';

// Metres. The first four come from the ruler and paper assets.
export const SET = {
  zero: 0.03, // height of the 0 graduation
  minute: 0.02, // height of one minute
  lap: 0.078, // radius of a lap, the circle drawn on the paper
  paper: 0.0004, // top of the paper
  axis: [-1.3, 12.4], // minutes that fit between the paper and the top of the ruler
  wake: 0.058, // from the pivot back to the tail cone, where the ink comes out
  wheels: 0.0112, // pivot above the ground with the gear down
  twin: new Vector3(-0.262, 0, 0), // foot of the second ruler
  // What lies on the sheet: x, z and the turn in degrees. The shadows of these things are
  // baked into assets/light_*.webp, so blender/paths.py (LIVE) holds the same numbers.
  props: { InkBottle: [0.165, -0.115, 16], Pencil: [0.158, 0.188, -17], Sharpener: [0.050, -0.118, -28] },
  crumbs: [0.012, 0.150], // where the eraser crumbs were swept to
};

// Circles that no line of ink may cross: the bottle, the sharpener and the length of the pencil.
const KEEP_OFF = [
  [SET.props.InkBottle[0], SET.props.InkBottle[1], 0.046],
  [SET.props.Sharpener[0], SET.props.Sharpener[1], 0.030],
  ...[-0.075, -0.045, -0.015, 0.015, 0.045, 0.075].map((t) => {
    const turn = (SET.props.Pencil[2] * Math.PI) / 180;
    return [SET.props.Pencil[0] + t * Math.cos(turn), SET.props.Pencil[1] - t * Math.sin(turn), 0.022];
  }),
];

const TAU = Math.PI * 2;
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
export const smooth = (a, b, x) => {
  const t = clamp((x - a) / (b - a), 0, 1);
  return t * t * (3 - 2 * t);
};

/** Height above the desk of a value in minutes, on the printed scale. */
export const heightOf = (minutes) => SET.zero + SET.minute * clamp(minutes, ...SET.axis);

/**
 * Minutes reached after `m` laps of a coil of `laps`. One graduation per lap, except that the
 * last lap is finished early: it meets the reading with no slope and stays there.
 */
export function climbed(m, laps) {
  const from = Math.max(0, laps - 1);
  if (m <= from) return m;
  const span = laps - from;
  const rise = span - Math.min(LEVEL, span * 0.4); // laps over which the last lap climbs
  const s = Math.min(1, (m - from) / rise);
  return from + (s * s * s - 2 * s * s + s) * rise + (3 * s * s - 2 * s * s * s) * span;
}

const SHEET = { x: [-0.318, 0.250], z: [-0.178, 0.216] }; // where ink may lie on the paper
const LEVEL = 0.2; // share of a lap that runs level at the reading, in front of the scale
const RAMP = 0.118; // from the paper up to the 0 graduation
const ROLL = 0.114; // line on the paper before that
const RUNWAY = 0.034; // line on the runway in clear weather, and at the start of every other flight

/**
 * How far the laps under the reading step aside where they pass the scale, in minutes. A lap
 * that would run through a numeral goes just under the line below it, or through the gap above
 * it. These laps are there to be counted. The top one is read, and it is never moved.
 */
export function sidestep(laps) {
  const part = laps % 1; // where the lower laps cross, as a share of the way to the next line
  return part < 0.05 || part > 0.72 ? 0 : part < 0.3 ? -part : 0.76 - part;
}

/**
 * The route of one aircraft in the frame of its ruler: roll along the paper, lift off to the
 * 0 graduation, wind |minutes| laps. The ink ends at the reading exactly, always at the same
 * place in front of the ruler, so that every aircraft comes to rest in the same pose beside
 * its scale and two of them can be compared. The laps are counted from the 0 graduation. A
 * fraction of a lap is made up below it: the ink always leaves the sheet at the same place in
 * front, and rises along the circle for as long as it takes to reach 0 where the count begins.
 *
 * The last lap does its climbing early and runs level for its last fifth (LEVEL), which is
 * the stretch that passes in front of the scale. A camera whose lens is at the height of the
 * reading (js/lens.js, `level`) sees that stretch as a straight line through the graduation
 * of the estimate, so the coil reads the same number as the caption.
 */
export class Route {
  constructor(minutes, { foot = new Vector3(), others = [] } = {}) {
    this.minutes = clamp(minutes, ...SET.axis);
    const flat = SET.paper;
    const laps = Math.abs(this.minutes);
    const sign = Math.sign(this.minutes) || 1;
    const climb = SET.minute / (TAU * SET.lap); // metres up per metre along
    const from = -TAU * laps; // angle where the coil leaves the 0 graduation
    const before = sign > 0 ? (Math.ceil(laps - 1e-6) - laps) * TAU * SET.lap : 0; // ink along the circle under the 0
    const RISE = RAMP + before;

    // Backwards from the 0 graduation, down to the paper and along it, on the straightest
    // bend that keeps to the sheet and off the feet of the rulers.
    const lead = (bend, length) => {
      const p = new Vector3(-SET.lap * Math.sin(from), 0, SET.lap * Math.cos(from));
      let heading = Math.atan2(Math.sin(from), Math.cos(from));
      const out = [];
      for (let s = 0; s < length; s += 0.002) {
        heading += s < before ? -0.002 / SET.lap : 0.002 * bend * smooth(0, 0.03, s - before) * (1 - smooth(RAMP + ROLL, RAMP + ROLL + 0.06, s - before));
        p.x += 0.002 * Math.cos(heading);
        p.z += 0.002 * Math.sin(heading);
        out.push(p.clone());
      }
      return out;
    };
    const cost = (bend) => lead(bend, RISE + ROLL).reduce((sum, p, i) => {
      if (i * 0.002 < before) return sum;
      const [x, z] = [p.x + foot.x, p.z + foot.z];
      const out = Math.max(0, SHEET.x[0] - x, x - SHEET.x[1], SHEET.z[0] - z, z - SHEET.z[1]);
      const near = Math.max(0, 0.074 - Math.hypot(p.x, p.z)) + others.reduce((a, o) => a + Math.max(0, 0.092 - Math.hypot(x - o.x, z - o.z)), 0)
        + KEEP_OFF.reduce((a, [ox, oz, r]) => a + Math.max(0, r - Math.hypot(x - ox, z - oz)), 0);
      return sum + 60 * out + 30 * near;
    }, Math.abs(bend) * 0.12);
    let bend = 0;
    for (let k = -18; k <= 18; k++) if (cost(k) < cost(bend)) bend = k;
    const slope = sign * climb;
    const points = lead(bend, 0.5 + before).map((p, i) => {
      const t = ((i + 1) * 0.002) / RISE;
      const s = t * t * (3 - 2 * t);
      p.y = t >= 1 ? flat : Math.max(flat, flat + (SET.zero - flat) * (1 - s) - slope * RISE * t * (1 - t) * (1 - t));
      return p;
    }).reverse();
    const join = points.length;

    const steps = Math.max(1, Math.ceil(laps * 220));
    const aside = sign > 0 ? sidestep(laps) : 0;
    for (let i = 0; i <= steps; i++) {
      const m = (laps * i) / steps;
      const angle = from + TAU * m;
      // A line laid in the air is never a perfect circle: it drifts by a millimetre and sags by
      // half of one, no two laps alike. All of that is gone well before the stretch that is read.
      const loose = smooth(0, 0.4, m) * smooth(0.28, 0.62, laps - m);
      const r = SET.lap + loose * (0.0014 * Math.sin(m * 4.1 + 0.6) + 0.0009 * Math.sin(m * 9.7) + 0.0004 * Math.sin(m * 21.3 + 2.0));
      const sag = loose * (0.00042 * Math.sin(m * 7.3 + 1.0) + 0.00030 * Math.sin(m * 15.1) + 0.00012 * Math.sin(m * 33.0 + 0.5));
      const step = aside * smooth(0, Math.max(0.12, Math.min(0.45, laps % 1)), m) * smooth(0.5, 0.92, laps - m);
      points.push(new Vector3(-r * Math.sin(angle), SET.zero + SET.minute * (sign * climbed(m, laps) + step) + sag, r * Math.cos(angle)));
    }
    // Past the reading the turn opens towards the reader, still level; further on the aircraft climbs away.
    const p = points.at(-1).clone();
    for (let s = 0; s < 1.4; s += 0.004) {
      const heading = Math.PI - 0.62 * smooth(0, 0.055, s);
      p.x += 0.004 * Math.cos(heading);
      p.z += 0.004 * Math.sin(heading);
      p.y += 0.004 * 0.30 * smooth(0.075, 0.5, s);
      points.push(p.clone());
    }
    this.points = points;
    this.at = new Float32Array(points.length);
    for (let i = 1; i < points.length; i++) this.at[i] = this.at[i - 1] + points[i].distanceTo(points[i - 1]);
    this.zeroAt = this.at[join];
    this.inkEnd = this.at[join + steps];
    this.inkStart = this.zeroAt - RISE - ROLL;
    this.start = this.inkStart - 0.05;
    this.parked = this.inkStart + RUNWAY + SET.wake; // where clear weather leaves the aircraft
    this.end = this.inkEnd + SET.wake; // at rest the tail cone stands at the end of the ink
  }

  /** Clear weather is the baseline: zero laps by definition, a straight line on the runway. */
  stopOnRunway() {
    this.inkEnd = this.inkStart + RUNWAY;
    this.end = this.inkEnd + SET.wake;
  }

  /** Point at `distance` along the route. */
  pointAt(distance, out = new Vector3()) {
    const { at, points } = this;
    const d = clamp(distance, 0, at.at(-1) - 1e-6);
    let lo = 0;
    let hi = at.length - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (at[mid] <= d) lo = mid; else hi = mid;
    }
    return out.lerpVectors(points[lo], points[hi], (d - at[lo]) / (at[hi] - at[lo] || 1));
  }
}
