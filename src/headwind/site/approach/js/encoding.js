// THE ENCODING. Everything that turns a measured number into geometry lives here.
//
//   extra minutes in the air  ->  laps of ink round the ruler (one lap = one minute)
//                                 and height on the ruler (each lap climbs one tick)
//   95% interval              ->  a caliper clamped on the ruler from ci_lo to ci_hi,
//                                 plus a dashed continuation of the coil up to ci_hi
//   busy or quiet months      ->  filled aircraft and ink, or hollow aircraft and ink
//   flight count              ->  small darts circling the ruler, `dartUnit` flights each
//
// No figure is written in this file: the axis range, the tick spacing and the dart
// unit are all derived from data.json.
import * as THREE from '../vendor/three.module.js';

export const WORLD = {
  lapRadius: 1.5, // radius of one lap round the ruler
  base: 1.2, // height of the lowest tick above the sheet
  span: 6, // height between the lowest and the highest tick
  headroom: 0.7, // ruler above the highest tick
  twinGap: 4.8, // distance from the busy ruler to the quiet ruler
  stationGap: 12, // distance between two weather stations along the sheet
  dropBack: 3, // the aircraft drops in from above: horizontal run
  dropUp: 4.5, // ... and height lost before the first lap
  runway: [1.9, 7.3], // along Z, from the ruler
  touchdownZ: 2.8,
  stopZ: 6,
  taxiHeight: 0.42,
  aircraftSize: 1.3, // height of the aircraft centre when its wheels are down
  speed: 10, // world units per second, so one lap takes about one second
  maxDarts: 28,
};

const TAU = Math.PI * 2;

/** Smallest of 1, 2, 5 x 10^k that is at least x. */
function niceCeil(x) {
  const power = 10 ** Math.floor(Math.log10(Math.max(x, 1e-9)));
  for (const step of [1, 2, 5, 10]) if (step * power >= x) return step * power;
  return 10 * power;
}

/**
 * The shared minute axis. Every ruler in the scene uses it, and the camera is
 * orthographic, so two coils can be compared by height anywhere on the sheet.
 */
export function makeScale(data) {
  const readings = [...data.classes, data.pooled]
    .flatMap((entry) => [entry.busy, entry.quiet])
    .filter(Boolean);
  const min = Math.floor(Math.min(0, ...readings.map((r) => r.ci_lo)));
  const max = Math.max(min + 1, Math.ceil(Math.max(0, ...readings.map((r) => r.ci_hi))));
  const unit = WORLD.span / (max - min); // world height of one minute
  const most = Math.max(1, ...readings.map((r) => r.n_flights));
  const dartUnit = Math.max(1, niceCeil(most / WORLD.maxDarts));
  return {
    min,
    max,
    unit,
    dartUnit,
    /** Height above the sheet of a value in minutes. */
    heightOf: (minutes) => WORLD.base + (minutes - min) * unit,
    top: WORLD.base + WORLD.span + WORLD.headroom,
    darts: (reading) => (reading.n_flights > 0 ? Math.max(1, Math.round(reading.n_flights / dartUnit)) : 0),
  };
}

/**
 * Point of the coil that stands for `minutes`. Going from the estimate down to
 * zero, the angle turns once per minute and the height drops one tick per minute.
 */
export function coilPoint(center, minutes, scale, out = new THREE.Vector3()) {
  const angle = -TAU * Math.abs(minutes);
  return out.set(
    center.x + WORLD.lapRadius * Math.cos(angle),
    scale.heightOf(minutes),
    center.z + WORLD.lapRadius * Math.sin(angle),
  );
}

/**
 * The route of one aircraft: drop in from above, wind |estimate| laps round the
 * ruler down to the zero tick, glide to the runway, roll out.
 * In clear weather the estimate is zero by definition, so there is no lap at all.
 */
export class ApproachPath {
  constructor(center, minutes, scale) {
    this.center = center;
    this.minutes = minutes;
    this.scale = scale;

    const lapLength = Math.hypot(TAU * WORLD.lapRadius, scale.unit);
    this.entry = coilPoint(center, minutes, scale);
    this.exit = coilPoint(center, 0, scale);
    const angle = -TAU * Math.abs(minutes);
    this.start = this.entry.clone().add(
      new THREE.Vector3(Math.sin(angle) * WORLD.dropBack, WORLD.dropUp, -Math.cos(angle) * WORLD.dropBack),
    );
    const runwayX = center.x + WORLD.lapRadius;
    this.touchdown = new THREE.Vector3(runwayX, WORLD.taxiHeight, center.z + WORLD.touchdownZ);
    this.stop = new THREE.Vector3(runwayX, WORLD.taxiHeight, center.z + WORLD.stopZ);

    this.lenDrop = this.start.distanceTo(this.entry);
    this.lenCoil = Math.abs(minutes) * lapLength; // ink length is proportional to minutes
    this.lenGlide = this.exit.distanceTo(this.touchdown);
    this.lenRoll = this.touchdown.distanceTo(this.stop);
    this.lenAir = this.lenDrop + this.lenCoil + this.lenGlide;
    this.length = this.lenAir + this.lenRoll;

    // The wait on screen grows with the minutes too: constant speed in the air,
    // then a rollout that brakes to a stop.
    this.timeAir = this.lenAir / WORLD.speed;
    this.timeRoll = (2 * this.lenRoll) / WORLD.speed;
    this.duration = this.timeAir + this.timeRoll;
  }

  /** Distance flown after `seconds`. */
  distanceAt(seconds) {
    if (seconds <= this.timeAir) return Math.max(0, seconds) * WORLD.speed;
    const k = Math.min(1, (seconds - this.timeAir) / this.timeRoll);
    return this.lenAir + this.lenRoll * (1 - (1 - k) ** 2);
  }

  pointAt(distance, out = new THREE.Vector3()) {
    let d = Math.min(Math.max(distance, 0), this.length);
    if (d < this.lenDrop) return out.lerpVectors(this.start, this.entry, d / this.lenDrop);
    d -= this.lenDrop;
    if (d < this.lenCoil) {
      return coilPoint(this.center, this.minutes * (1 - d / this.lenCoil), this.scale, out);
    }
    d -= this.lenCoil;
    if (d < this.lenGlide) return out.lerpVectors(this.exit, this.touchdown, d / this.lenGlide);
    d -= this.lenGlide;
    return out.lerpVectors(this.touchdown, this.stop, d / this.lenRoll);
  }

  isCoiling(distance) {
    return distance > this.lenDrop && distance < this.lenDrop + this.lenCoil;
  }

  /** Share of the inked part (coil and glide) drawn at `distance`. */
  inkShare(distance) {
    return Math.min(1, Math.max(0, (distance - this.lenDrop) / (this.lenCoil + this.lenGlide)));
  }

  /** Share of the rollout drawn at `distance`. */
  rollShare(distance) {
    return Math.min(1, Math.max(0, (distance - this.lenAir) / this.lenRoll));
  }
}

/** The inked part of a path as a three.js curve, parametrised by arc length. */
class InkCurve extends THREE.Curve {
  constructor(path) {
    super();
    this.path = path;
  }

  getPoint(t, target = new THREE.Vector3()) {
    const p = this.path;
    return p.pointAt(p.lenDrop + t * (p.lenCoil + p.lenGlide), target);
  }

  getPointAt(u, target) {
    return this.getPoint(u, target);
  }

  getTangentAt(u, target) {
    return this.getTangent(u, target);
  }
}

/**
 * Tube geometry for the ink trail. `setShare(0..1)` reveals it from the first lap
 * to touchdown, which is how the aircraft appears to draw it.
 */
export function inkTrail(path, radius) {
  const segments = Math.ceil(Math.abs(path.minutes) * 56) + 12;
  const radial = 6;
  const geometry = new THREE.TubeGeometry(new InkCurve(path), segments, radius, radial, false);
  geometry.setShare = (share) => geometry.setDrawRange(0, Math.floor(share * segments) * radial * 6);
  geometry.setShare(0);
  return geometry;
}

/** Dashed pencil line along the coil between the two ends of the interval. */
export function intervalCoil(center, reading, scale) {
  const steps = Math.max(8, Math.ceil((reading.ci_hi - reading.ci_lo) * 48));
  const points = [];
  for (let i = 0; i <= steps; i++) {
    const minutes = reading.ci_lo + ((reading.ci_hi - reading.ci_lo) * i) / steps;
    points.push(coilPoint(center, minutes, scale));
  }
  return new THREE.BufferGeometry().setFromPoints(points);
}
