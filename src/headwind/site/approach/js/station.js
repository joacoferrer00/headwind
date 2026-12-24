// One weather station on the sheet: a ruler tower and runway for busy months, a
// twin for quiet months, and the flights that wind their readings round them.
import * as THREE from '../vendor/three.module.js';
import { PALETTE, flat, outlined } from './kit.js';
import { ApproachPath, WORLD, inkTrail, intervalCoil } from './encoding.js';
import { DartSwarm, makeAircraft } from './aircraft.js';
import { makeWeather } from './weather.js';
import { makeCaliper, makeLettering, makeRollout, makeRuler, makeRunway } from './world.js';

const pose = new THREE.Object3D();
const ahead = new THREE.Vector3();
const easeOut = (t) => 1 - (1 - t) ** 3;
const approach = (value, target, by) => (value < target ? Math.min(target, value + by) : Math.max(target, value - by));

/** One aircraft flying one reading. With no reading it flies the clear baseline. */
class Flight {
  constructor({ center, reading, scale, tone, hollow, shadows, random }) {
    this.reading = reading;
    this.hollow = hollow;
    this.group = new THREE.Group();
    // Clear weather is the reference of every estimate: zero laps by definition.
    this.path = new ApproachPath(center, reading ? reading.estimate : 0, scale);
    this.time = 0;
    this.started = false;
    this.done = false;
    this.fittings = []; // caliper and interval line: they appear when the flight starts

    this.plane = makeAircraft(tone, hollow);
    this.group.add(this.plane);
    shadows.add(this.plane);

    // Ink in the air: solid for busy months, an outlined (hollow) line for quiet ones.
    this.ink = inkTrail(this.path, hollow ? 0.07 : 0.085);
    const trail = hollow
      ? outlined(this.ink, PALETTE.sheet, tone, 0.035)
      : new THREE.Mesh(this.ink, flat(tone));
    trail.frustumCulled = false;
    this.group.add(trail);
    shadows.add(trail);

    this.rollout = makeRollout(this.path, hollow);
    this.group.add(this.rollout);

    if (reading) {
      const dashed = new THREE.Line(
        intervalCoil(center, reading, scale),
        new THREE.LineDashedMaterial({ color: tone, dashSize: 0.16, gapSize: 0.12 }),
      );
      dashed.computeLineDistances();
      this.swarm = new DartSwarm(center, reading, scale, tone, hollow, random);
      this.group.add(dashed, this.swarm.object);
      this.fittings.push(dashed);
    }
  }

  start() {
    if (this.started) return;
    this.started = true;
    this.plane.visible = true;
    for (const fitting of this.fittings) fitting.visible = true;
  }

  /** Back to an empty sheet, ready to be flown again. */
  reset() {
    this.time = 0;
    this.place(1);
    this.started = false;
    this.done = false;
    this.plane.visible = false;
    for (const fitting of this.fittings) fitting.visible = false;
  }

  finish() {
    this.start();
    this.time = this.path.duration;
    this.place(1);
    this.done = true;
  }

  update(dt, time) {
    if (this.swarm) this.swarm.update(time);
    if (!this.started || this.done) return;
    this.time += dt;
    this.place(1 - Math.exp(-dt * 12));
    this.done = this.time >= this.path.duration;
  }

  place(ease) {
    const path = this.path;
    const distance = path.distanceAt(this.time);
    path.pointAt(distance, pose.position);
    if (distance < path.length - 0.05) path.pointAt(distance + 0.05, ahead);
    else ahead.copy(pose.position).setZ(pose.position.z + 1);
    pose.lookAt(ahead);
    if (path.isCoiling(distance)) pose.rotateZ(0.5); // bank into the lap
    this.plane.position.copy(pose.position);
    this.plane.quaternion.slerp(pose.quaternion, ease);
    this.plane.scale.setScalar(WORLD.aircraftSize * Math.min(1, 0.2 + this.time / 0.3));
    this.ink.setShare(path.inkShare(distance));
    this.rollout.setShare(path.rollShare(distance));
    if (this.swarm) this.swarm.show(distance / path.length);
  }
}

export class Station {
  /**
   * @param entry   a class or the pooled entry of data.json, or null for clear weather
   * @param kind    weather prop to play, see weather.js
   * @param origin  position of the busy ruler on the sheet
   * @param title   lettering on the sheet, left out when null
   */
  constructor({ entry, kind, title, subtitle, origin, scale, azimuth, shadows, random }) {
    this.entry = entry;
    this.origin = origin;
    this.scale = scale;
    this.group = new THREE.Group();
    this.flights = { busy: null, quiet: null };
    this.quietGroup = new THREE.Group();
    this.quietGroup.visible = false;
    this.quietRise = 0; // 0 folded into the sheet, 1 standing
    this.quietTarget = 0;
    this.quietDelay = 0;
    this.presence = 0; // stations shrink into the sheet while another one is read
    this.present = false;
    this.missing = []; // bands with too few flights to draw
    const descriptive = entry && entry.role === 'descriptive';
    const tone = descriptive ? PALETTE.descriptive : PALETTE.air;

    const build = (band, hollow, parent) => {
      const reading = entry ? entry[band] : null;
      const center = origin.clone();
      if (hollow) center.x -= WORLD.twinGap;
      if (entry && !reading) { // not estimable: no tower is drawn for it
        this.missing.push({ hollow, foot: center.setY(WORLD.base) });
        return;
      }
      const ruler = makeRuler(scale, azimuth);
      ruler.position.copy(center);
      shadows.add(ruler);
      parent.add(ruler, makeRunway(center.x + WORLD.lapRadius, center.z + WORLD.runway[0], center.z + WORLD.runway[1]));
      const caliper = reading ? makeCaliper(reading, scale, tone, hollow, ruler.rotation.y) : null;
      if (caliper) {
        caliper.position.copy(center);
        parent.add(caliper);
      }
      const flight = new Flight({ center, reading, scale, tone, hollow, shadows, random });
      if (caliper) flight.fittings.push(caliper);
      for (const fitting of flight.fittings) fitting.visible = false;
      flight.ruler = ruler;
      flight.foot = new THREE.Vector3(center.x + WORLD.lapRadius, 0, center.z + 11.5);
      flight.level = center.clone().setY(scale.heightOf(reading ? reading.estimate : 0));
      parent.add(flight.group);
      this.flights[band] = flight;
    };
    build('busy', false, this.group);
    if (entry) build('quiet', true, this.quietGroup);
    this.group.add(this.quietGroup);

    if (title) {
      const width = this.flights.quiet ? 8.6 : 5.4;
      const lettering = makeLettering(title, subtitle, width);
      lettering.position.set(origin.x + 2.3 - width / 2, 0.01, origin.z + 8.4);
      this.group.add(lettering);
    }
    this.weather = kind ? makeWeather(kind, { scale, random, shadows }) : null;
    if (this.weather) {
      this.weather.group.position.copy(origin);
      this.group.add(this.weather.group);
    }
    this.group.visible = false;
  }

  /** Shows the station or folds it away. `now` skips the animation. */
  setPresent(present, now = false) {
    this.present = present;
    if (now) this.presence = present ? 1 : 0;
  }

  /** World box to frame: the busy tower alone, or the pair. */
  box(withQuiet) {
    const o = this.origin;
    const left = withQuiet && this.flights.quiet ? WORLD.twinGap + WORLD.lapRadius + 1.1 : WORLD.lapRadius + 1.1;
    return new THREE.Box3(
      new THREE.Vector3(o.x - left, 0, o.z - 2.2),
      new THREE.Vector3(o.x + WORLD.lapRadius + 1.3, this.scale.top + 2.9, o.z + 9),
    );
  }

  startBusy() {
    if (this.flights.busy) this.flights.busy.start();
  }

  /** The quiet twin rises out of the sheet, then its hollow aircraft flies. */
  startQuiet(delay = 0) {
    const flight = this.flights.quiet;
    if (!flight || this.quietTarget === 1) return;
    this.quietTarget = 1;
    this.quietDelay = delay;
  }

  hideQuiet() {
    this.quietTarget = 0;
  }

  reset() {
    for (const flight of Object.values(this.flights)) if (flight) flight.reset();
    this.quietTarget = 0;
    this.quietRise = 0;
  }

  finish() {
    for (const flight of Object.values(this.flights)) if (flight) flight.finish();
    if (this.flights.quiet) {
      this.quietTarget = 1;
      this.quietRise = 1;
    }
  }

  finishBusy() {
    if (this.flights.busy) this.flights.busy.finish();
  }

  /** True when `flight` is landed and standing at full size, so its tag can show. */
  isRead(flight) {
    return flight.done && this.presence === 1 && (!flight.hollow || this.quietRise === 1);
  }

  update(dt, time, still = false) {
    this.presence = approach(this.presence, this.present ? 1 : 0, dt / 0.55);
    this.group.visible = this.presence > 0;
    if (!this.group.visible) return;
    const size = easeOut(this.presence);
    this.group.scale.setScalar(size);
    this.group.position.copy(this.origin).multiplyScalar(1 - size);

    const { busy, quiet } = this.flights;
    if (busy) busy.update(dt, time);
    if (quiet) {
      if (this.quietDelay > 0) this.quietDelay -= dt;
      else this.quietRise = approach(this.quietRise, this.quietTarget, dt / 0.6);
      this.quietGroup.visible = this.quietRise > 0;
      this.quietGroup.scale.y = Math.max(0.001, easeOut(this.quietRise));
      if (this.quietRise === 1) quiet.start();
      quiet.update(dt, time);
    }
    if (this.weather) {
      // Both readings of a pair are the same bad weather, so the prop centres over
      // them when the quiet twin rises.
      const shift = (-WORLD.twinGap / 2) * easeOut(this.quietRise);
      this.weather.group.position.x = this.origin.x + shift;
      this.weather.update(still ? 1.3 : time, still, shift);
    }
  }
}
