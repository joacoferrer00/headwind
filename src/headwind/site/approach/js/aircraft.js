// The aircraft, built from code: a lathed fuselage, extruded wings and tail, two
// engines. Nose points along +Z, wings along X. Deliberately chubby and far too
// large for its runway.
import * as THREE from '../vendor/three.module.js';
import { PALETTE, merge, outlined } from './kit.js';
import { WORLD } from './encoding.js';

let cached = null;

function planform(points, thickness) {
  const shape = new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)));
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: thickness, bevelEnabled: false });
  geometry.translate(0, 0, -thickness / 2);
  return geometry;
}

function aircraftGeometry() {
  if (cached) return cached;
  // Fuselage profile: radius against length, tail to nose.
  const profile = [
    [0.0, -1.2], [0.07, -1.12], [0.15, -0.8], [0.25, -0.3], [0.27, 0.2],
    [0.27, 0.62], [0.23, 0.88], [0.14, 1.06], [0.0, 1.14],
  ].map(([r, y]) => new THREE.Vector2(r, y));
  const fuselage = new THREE.LatheGeometry(profile, 18).rotateX(Math.PI / 2);

  const wings = planform(
    [[0, 0.46], [1.3, -0.22], [1.3, -0.46], [0.24, -0.1], [-0.24, -0.1], [-1.3, -0.46], [-1.3, -0.22]],
    0.06,
  ).rotateX(Math.PI / 2).translate(0, -0.06, 0.08);

  const tailplane = planform(
    [[0, -0.72], [0.52, -1.06], [0.52, -1.2], [0, -1.08], [-0.52, -1.2], [-0.52, -1.06]],
    0.05,
  ).rotateX(Math.PI / 2).translate(0, 0.06, 0);

  const fin = planform([[-0.62, 0.1], [-1.02, 0.62], [-1.2, 0.62], [-1.1, 0.1]], 0.05)
    .rotateY(-Math.PI / 2);

  const engine = (side) =>
    new THREE.CylinderGeometry(0.11, 0.1, 0.4, 12)
      .rotateX(Math.PI / 2)
      .translate(side * 0.56, -0.2, 0.16);

  cached = merge([fuselage, wings, tailplane, fin, engine(1), engine(-1)]);
  return cached;
}

/**
 * Filled marks mean busy months and hollow marks mean quiet months, as on the
 * finding page. `tone` is the data colour (blue, or grey for descriptive classes).
 */
export function makeAircraft(tone, hollow) {
  const mesh = hollow
    ? outlined(aircraftGeometry(), PALETTE.sheet, tone, 0.035)
    : outlined(aircraftGeometry(), tone, PALETTE.ink, 0.022);
  mesh.visible = false;
  return mesh;
}

/**
 * The crowd in the stack: one dart for every `scale.dartUnit` flights in the
 * estimate. Filled triangles for busy months, outlined ones for quiet months.
 */
export class DartSwarm {
  constructor(center, reading, scale, tone, hollow, random) {
    this.count = scale.darts(reading);
    this.center = center;
    const low = scale.heightOf(Math.min(0, reading.estimate)) - 0.25;
    const high = scale.heightOf(Math.max(0, reading.estimate)) + 0.25;
    this.darts = Array.from({ length: this.count }, (_, i) => ({
      radius: WORLD.lapRadius + 0.4 + random() * 0.5,
      height: low + ((i + random()) / this.count) * (high - low),
      phase: random() * Math.PI * 2,
      speed: 0.5 + random() * 0.5,
    }));
    this.hollow = hollow;
    const vertices = hollow ? 6 : 3;
    this.positions = new Float32Array(this.count * vertices * 3);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(this.positions, 3));
    this.object = hollow
      ? new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: tone }))
      : new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: tone, side: THREE.DoubleSide }));
    this.object.frustumCulled = false;
    this.show(0);
    this.update(0);
  }

  /** `share` (0..1) of the crowd is shown; the rest joins as the flight goes on. */
  show(share) {
    this.shown = Math.round(share * this.count);
    const vertices = this.hollow ? 6 : 3;
    this.object.geometry.setDrawRange(0, this.shown * vertices);
  }

  update(time) {
    const p = this.positions;
    let o = 0;
    const put = (x, y, z) => {
      p[o++] = x;
      p[o++] = y;
      p[o++] = z;
    };
    for (const dart of this.darts) {
      const a = dart.phase + time * dart.speed;
      const cos = Math.cos(a);
      const sin = Math.sin(a);
      const cx = this.center.x + dart.radius * cos;
      const cz = this.center.z + dart.radius * sin;
      // Nose along the direction of travel, wing tips banked into the turn.
      const nose = [cx - sin * 0.3, dart.height, cz + cos * 0.3];
      const inner = [cx + sin * 0.2 - cos * 0.15, dart.height - 0.08, cz - cos * 0.2 - sin * 0.15];
      const outer = [cx + sin * 0.2 + cos * 0.15, dart.height + 0.08, cz - cos * 0.2 + sin * 0.15];
      if (this.hollow) {
        for (const [from, to] of [[nose, inner], [inner, outer], [outer, nose]]) {
          put(...from);
          put(...to);
        }
      } else {
        put(...nose);
        put(...inner);
        put(...outer);
      }
    }
    this.object.geometry.attributes.position.needsUpdate = true;
  }
}
