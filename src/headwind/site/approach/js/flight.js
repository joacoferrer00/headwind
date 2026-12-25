// One flight round one ruler: the ruler, the aircraft on its stand, the ink it lays and the
// brass caliper that marks the interval.
import {
  BufferAttribute, BufferGeometry, Color, CylinderGeometry, DoubleSide, DynamicDrawUsage, Group, Mesh, MeshBasicMaterial, MeshPhysicalMaterial,
  Shape, ExtrudeGeometry, SphereGeometry, Vector3, Matrix4,
} from '../vendor/three.bundle.js';
import { Route, SET, heightOf, smooth } from './encoding.js';
import { PIXEL, rng } from './stage.js';
import { edit, footShade } from './surfaces.js';

const UP = new Vector3(0, 1, 0);
const SIDES = 14;
export const RULER_TURN = (14 * Math.PI) / 180;
const TAIL = new Vector3(0, 0.0041, -0.0578); // the end of the tail cone, in the aircraft

// Linear colours. `busy` is the bottle of ink, `quiet` the same ink with water in it,
// `descriptive` the black one that stays out of the pooled estimate.
const INKS = {
  busy: { ink: [0.003, 0.040, 0.150], flute: null, livery: 0 },
  quiet: { ink: [0.13, 0.28, 0.52], flute: [0.42, 0.55, 0.68], livery: 0.62 },
  descriptive: { ink: [0.012, 0.012, 0.013], flute: null, livery: 0 },
};

const THREAD = 0.00105; // mean radius of the ink in the air, as in the Cycles stills
const FALL = 0.026; // length over which the ink rises to the tail cone

// The skin of the ink is stored as its centre line plus an offset, so that one shader can
// draw it out to a hair at either end: where it leaves the aircraft, and where it is being
// pulled off the ruler when the aircraft goes.
const INK_SHAPE = /* glsl */`
attribute vec3 around; attribute float along;
uniform vec2 ends; uniform vec3 tail; uniform float slim, pulled;
varying float vAlong;
float inkWidth() {
  float a = along - ends.x, b = ends.y - along;
  if (a < 0.0 || b < -0.0002) return 0.0;
  float free = mix(1.0, 0.10 + 0.90 * smoothstep(0.0, 0.09, a), pulled);
  return slim * free * (0.45 + 0.55 * smoothstep(0.0, 0.030, b));
}
vec3 inkCentre() {
  return position + tail * smoothstep(${FALL.toFixed(3)}, 0.0, ends.y - along);
}`;

const wetInk = ([r, g, b]) => new MeshPhysicalMaterial({
  color: new Color(r, g, b), roughness: 0.07, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.02, ior: 1.36, envMapIntensity: 1.0,
});

function inkMaterial(colour, uniforms) {
  const material = wetInk(colour);
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms, { pixel: PIXEL });
    // The far side of a lap is drawn a little finer, as ink that has run round towards the
    // reader leaves it. Nothing gets thinner than a pixel and a half on screen, or a distant
    // lap turns into dashes.
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>\nuniform float pixel;\n${INK_SHAPE}`)
      .replace('#include <begin_vertex>', `vec3 transformed = inkCentre();
        vAlong = along;
        float depth = -(modelViewMatrix * vec4(transformed, 1.0)).z, behind = depth + (modelViewMatrix * vec4(0.0, transformed.y, 0.0, 1.0)).z;
        float width = inkWidth() * (1.0 - 0.18 * smoothstep(-0.02, 0.07, behind));
        transformed += around * width + normal * step(0.001, width) * max(0.0, 0.75 * pixel * depth - length(around) * width);`);
    // The skin is not lacquer: along the thread it dries here and stays wet there, and it
    // ripples, so the light breaks up into long and short pieces.
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>
        varying float vAlong;
        float ripple(float d) { return 0.6 * sin(d * 83.0 + 1.1 * sin(d * 37.0)) + 0.4 * sin(d * 197.0 + 1.3 * sin(d * 61.0)); }`)
      .replace('#include <clearcoat_normal_fragment_maps>', `#include <clearcoat_normal_fragment_maps>
        float dry = smoothstep(-0.7, 1.0, sin(vAlong * 41.0 + 2.1 * sin(vAlong * 17.0)) * 0.7 + 0.3 * sin(vAlong * 97.0 + 1.0));
        vec3 rippled = normalize(normal + 0.10 * ripple(vAlong) * normalize(mat3(viewMatrix) * vec3(0.0, 1.0, 0.0)));
        normal = rippled; clearcoatNormal = rippled;`)
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        material.clearcoatRoughness = mix(0.04, 0.26, dry);
        material.clearcoat = mix(1.0, 0.55, dry);`);
  };
  material.customProgramCacheKey = () => 'ink';
  return material;
}

/** In the shadow map the thread is a little fatter, so that it never falls between texels. */
function inkShadow(uniforms) {
  const material = new MeshBasicMaterial({ side: DoubleSide });
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>\n${INK_SHAPE}`)
      .replace('#include <begin_vertex>', 'vAlong = along; float width = inkWidth(); vec3 transformed = inkCentre() + around * width + normalize(around) * 0.00036 * step(0.001, width);');
  };
  material.customProgramCacheKey = () => 'ink-shadow';
  return material;
}

/**
 * The trail as one skin: a round wet thread in the air, never quite the same width twice,
 * that spreads into a flat bead only where it touches the paper.
 */
function inkGeometry(route, seed, thin) {
  const start = route.inkStart;
  const length = Math.min(route.inkEnd + 1.1, route.at.at(-1)) - start; // past the reading too, for the way out
  const step = 0.0014;
  const rings = Math.ceil(length / step);
  const position = new Float32Array((rings + 1) * SIDES * 3);
  const around = new Float32Array((rings + 1) * SIDES * 3);
  const normal = new Float32Array((rings + 1) * SIDES * 3);
  const along = new Float32Array((rings + 1) * SIDES);
  const index = new Uint32Array(rings * SIDES * 6);
  const random = rng(seed);
  // Never quite the same width twice, and within a tenth of the mean (the stills say so too).
  const [p1, p2] = [random() * 6, random() * 6];
  const radius = (d) => THREAD * thin * (1 + 0.055 * Math.sin(d * 31 + p1) + 0.03 * Math.sin(d * 73 + p2) + 0.015 * Math.sin(d * 187 + seed));
  const p = new Vector3();
  const q = new Vector3();
  const t = new Vector3();
  const right = new Vector3();
  const up = new Vector3();
  for (let i = 0; i <= rings; i++) {
    const d = start + (length * i) / rings;
    route.pointAt(d, p);
    route.pointAt(d + 0.004, q);
    route.pointAt(d - 0.004, t);
    t.subVectors(q, t).normalize();
    // The route never points up or down, so a frame hung from the vertical cannot twist.
    right.crossVectors(t, UP).normalize();
    up.crossVectors(right, t);
    const paper = 1 - smooth(SET.paper + 0.0002, SET.paper + 0.0022, p.y);
    const taper = Math.min(1, Math.sqrt(Math.max(0, d - start) / 0.004 + 0.02));
    const r = radius(d) * taper;
    const flare = ((radius(d + 0.0008) - radius(d - 0.0008)) / 0.0016) * (1 - paper);
    // On the paper the line spreads, and its two edges wander on their own.
    const edge = 0.16 * Math.sin(d * 160) + 0.08 * Math.sin(d * 420) + 0.05 * Math.sin(d * 1130 + 1);
    const edge2 = 0.14 * Math.sin(d * 131 + 3) + 0.08 * Math.sin(d * 387 + 2) + 0.05 * Math.sin(d * 1010 + 4);
    for (let j = 0; j < SIDES; j++) {
      const a = (j / SIDES) * Math.PI * 2;
      const c = Math.cos(a);
      const s = Math.sin(a);
      const x = c * (r + (0.00150 * thin * taper * (1 + (c > 0 ? edge : edge2)) - r) * paper);
      const y = s * (r + (0.00026 * taper - r) * paper);
      const k = (i * SIDES + j) * 3;
      const flatten = (0.00026 * taper + (r - 0.00026 * taper) * (1 - paper)) / (r + (0.00150 * thin * taper - r) * paper); // height over width
      const [nx, ny] = [c * flatten, s];
      q.copy(right).multiplyScalar(x).addScaledVector(up, y).toArray(around, k);
      q.copy(right).multiplyScalar(nx).addScaledVector(up, ny).normalize().addScaledVector(t, -flare).normalize().toArray(normal, k);
      p.toArray(position, k);
      along[i * SIDES + j] = d;
      if (i < rings) {
        const a0 = i * SIDES + j;
        const a1 = i * SIDES + ((j + 1) % SIDES);
        index.set([a0, a0 + SIDES, a1, a1, a0 + SIDES, a1 + SIDES], (i * SIDES + j) * 6);
      }
    }
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute('position', new BufferAttribute(position, 3));
  geometry.setAttribute('normal', new BufferAttribute(normal, 3));
  geometry.setAttribute('around', new BufferAttribute(around, 3));
  geometry.setAttribute('along', new BufferAttribute(along, 1));
  geometry.setIndex(new BufferAttribute(index, 1).setUsage(DynamicDrawUsage));
  /** Draws only the rings between two distances along the route. */
  geometry.reveal = (from, to) => {
    const ring = (d) => Math.min(1, Math.max(0, (d - start) / length)) * rings;
    const a = Math.floor(ring(from));
    geometry.setDrawRange(a * SIDES * 6, Math.max(0, Math.ceil(ring(to)) - a) * SIDES * 6);
  };
  return geometry;
}

/** A drop of ink lying on the paper: a low dome with an edge that ran a little. */
function blot(radius, seed, height = 0.3) {
  const geometry = new SphereGeometry(radius, 36, 10, 0, Math.PI * 2, 0, Math.PI / 2);
  const { position } = geometry.attributes;
  for (let i = 0; i < position.count; i++) {
    const [x, z] = [position.getX(i), position.getZ(i)];
    const a = Math.atan2(z, x);
    const k = 1 + 0.07 * Math.sin(a * 3 + seed) + 0.05 * Math.sin(a * 5 + seed * 2) + 0.03 * Math.sin(a * 11 + seed * 3);
    position.setXYZ(i, x * k, position.getY(i) * height, z * k);
  }
  geometry.computeVertexNormals();
  return geometry;
}

/** A drop that hangs from a thread of radius `thread`: its rim lies along the thread (x), then a waist, then the bulb. */
function pendant(radius, thread) {
  const geometry = new SphereGeometry(1, 26, 30);
  const { position } = geometry.attributes;
  // height below the middle of the thread, half width across it, half width along it
  const shape = [[-0.55 * thread, 0.45 * thread, 3.6 * thread], [0.45 * thread, 0.92 * thread, 2.5 * thread], [1.25 * thread, 0.78 * radius, 0.98 * radius],
    [1.25 * thread + 0.75 * radius, 0.84 * radius, 0.85 * radius], [1.25 * thread + 1.6 * radius, 0.97 * radius, 0.97 * radius], [1.25 * thread + 2.2 * radius, 0.86 * radius, 0.86 * radius], [1.25 * thread + 2.72 * radius, 0, 0]];
  for (let i = 0; i < position.count; i++) {
    const [x, y, z] = [position.getX(i), position.getY(i), position.getZ(i)];
    const round = Math.hypot(x, z) || 1;
    const down = (Math.acos(Math.max(-1, Math.min(1, y))) / Math.PI) * (shape.length - 1);
    const k = Math.min(shape.length - 2, Math.floor(down));
    const at = (n, column) => shape[Math.max(0, Math.min(shape.length - 1, n))][column];
    const t = down - k;
    const curve = (c) => { // Catmull-Rom through the table
      const [a, b, d, e] = [at(k - 1, c), at(k, c), at(k + 1, c), at(k + 2, c)];
      return b + 0.5 * t * (d - a + t * (2 * a - 5 * b + 4 * d - e + t * (3 * (b - d) + e - a)));
    };
    // The bottom closes like a ball, and the top like the ridge of a saddle.
    const close = k === shape.length - 2 ? Math.sqrt(Math.max(0, 1 - t * t)) * at(k, 1) : null;
    const [across, long] = close === null ? [Math.max(0, curve(1)), Math.max(0, curve(2))] : [close, close];
    const open = y > 0.9999 ? 0 : 1;
    position.setXYZ(i, (x / round) * long * open, -curve(0), (z / round) * across * open);
  }
  geometry.computeVertexNormals();
  return geometry;
}

/** What ink does when it is wet: a blot on the sheet below the coil, a few splashes where the nib touched. */
function drips(route, colour, seed, thin) {
  const material = wetInk(colour);
  const group = new Group();
  const list = [];
  const put = (geometry, at, x, y, z) => {
    const mesh = new Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = y > 0.002;
    mesh.receiveShadow = true;
    group.add(mesh);
    list.push({ mesh, at });
  };
  const random = rng(seed + 40);
  const p = new Vector3();
  const q = new Vector3();
  const d = route.inkEnd - Math.PI * 2 * SET.lap * 0.17; // in front of the coil, clear of the scale
  if (d > route.zeroAt + 0.02) {
    route.pointAt(d, p);
    put(blot(0.0031 * thin, seed, 0.13), d, p.x, SET.paper, p.z);
    for (let k = 0; k < 5; k++) {
      const a = random() * 6.3;
      const far = 0.0042 + random() * 0.0050;
      put(blot(0.00028 + random() * 0.0005, k, 0.3), d, p.x + far * Math.cos(a), SET.paper, p.z + far * Math.sin(a));
    }
  }
  // And the next ones: drops that hang from the lower laps and have not let go yet. Each grows
  // out of the thread through a neck with a curved rim, and none hangs near the scale.
  const lap = Math.PI * 2 * SET.lap;
  const laps = Math.round(Math.abs(route.minutes) * 1000) / 1000;
  for (const [level, turned, size] of [[1, 0.845, 1], [2, 0.17, 0.78], [3, 0.80, 0.62]]) {
    const hang = route.zeroAt + ((laps % 1) + level - 1 + turned - (laps % 1 ? 1 : 0)) * lap;
    if (hang < route.zeroAt + 0.03 || hang > route.inkEnd - 0.7 * lap) continue;
    route.pointAt(hang, p);
    route.pointAt(hang + 0.002, q);
    put(pendant(0.00150 * size * thin, THREAD * thin), hang, p.x, p.y, p.z);
    list.at(-1).mesh.rotation.y = -Math.atan2(q.z - p.z, q.x - p.x);
  }
  const first = route.pointAt(route.inkStart, new Vector3());
  for (const [x, z, r] of [[0.011, -0.007, 1.5], [0.0155, -0.002, 0.7], [0.007, 0.0065, 0.95], [-0.026, -0.01, 0.55], [0.019, 0.004, 0.4]]) {
    put(blot(r / 1000, r * 9, 0.26), route.inkStart + 0.02, first.x + x, SET.paper, first.z + z);
  }
  return { group, list };
}

/**
 * The caliper: two slim brass clips folded round the edge of the ruler, joined by a rod, and a
 * needle. Each clip carries a blackened steel blade that lies across the ticks. The
 * blade ends exactly on an end of the interval.
 */
function makeCaliper(reading, ink) {
  const brass = new MeshPhysicalMaterial({ color: new Color(0.78, 0.53, 0.21), metalness: 1, roughness: 0.27, clearcoat: 0.2, clearcoatRoughness: 0.3, envMapIntensity: 1.2 });
  const steel = new MeshPhysicalMaterial({ color: new Color(0.62, 0.62, 0.64), metalness: 1, roughness: 0.22 });
  const black = new MeshPhysicalMaterial({ color: new Color(0.018, 0.017, 0.016), metalness: 0.4, roughness: 0.42 });
  const paint = new MeshPhysicalMaterial({ color: new Color(Math.min(0.03, ink[0] * 1.6), Math.min(0.10, ink[1] * 2.2), Math.min(0.32, ink[2] * 2.2)), roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.08 });
  const group = new Group();
  const FACE = 0.0106; // the printed face, in the frame of the ruler
  const corner = [0.018, FACE];
  // Round the edge: `s` metres back along the hidden face, `out` metres away from it.
  const behind = (s, out) => [corner[0] - 0.5 * s + 0.866 * out, corner[1] - 0.866 * s - 0.5 * out];
  const flat = (points, height, material, bevel = 0.00018) => {
    const shape = new Shape();
    points.forEach(([x, z], i) => (i ? shape.lineTo(x, -z) : shape.moveTo(x, -z)));
    shape.closePath();
    const geometry = new ExtrudeGeometry(shape, { depth: height - bevel * 2, bevelEnabled: true, bevelSize: bevel, bevelOffset: -bevel, bevelThickness: bevel, bevelSegments: 2 });
    geometry.translate(0, 0, bevel);
    geometry.rotateX(-Math.PI / 2); // the outline lies flat, its thickness goes up from 0
    return new Mesh(geometry, material);
  };
  const clip = (height, thick, reach, material) => flat([
    [reach, FACE], [reach + 0.0008, FACE + thick], [0.0184, FACE + thick], behind(-0.0002, thick),
    behind(0.0078, thick), behind(0.0086, 0.0001), behind(0.0024, 0.0001), [0.0162, FACE],
  ], height, material);
  const cylinder = (r1, r2, h, sides, material) => new Mesh(new CylinderGeometry(r1, r2, h, sides), material);
  const rodAt = behind(-0.0022, 0.0024);

  const jaw = (flip) => {
    const part = new Group();
    const body = clip(0.0024, 0.0013, 0.0128, brass);
    body.position.y = 0.0004; // the blade reaches past the clip, so the line that measures stands free
    // The blade: a dark knife edge over the ticks, flush with the end of the interval.
    const blade = flat([[0.0072, FACE], [0.0072, FACE + 0.00035], [0.0176, FACE + 0.00035], [0.0176, FACE]], 0.00062, black, 0.00005);
    // The knurled screw that presses the clip on to the face.
    const outline = new Shape();
    for (let i = 0; i <= 48; i++) {
      const a = (i / 48) * Math.PI * 2;
      const r = 0.00112 + (i % 2 ? 0.00010 : 0);
      if (i) outline.lineTo(r * Math.cos(a), r * Math.sin(a)); else outline.moveTo(r, 0);
    }
    const knob = new Mesh(new ExtrudeGeometry(outline, { depth: 0.0013, bevelEnabled: true, bevelSize: 0.00016, bevelThickness: 0.00016, bevelSegments: 2 }), brass);
    knob.position.set(0.0154, 0.0016, FACE + 0.0014);
    const slot = new Mesh(new CylinderGeometry(0.0005, 0.0005, 0.0002, 18), steel);
    slot.rotation.x = Math.PI / 2;
    slot.position.set(0.0154, 0.0016, FACE + 0.0029);
    const eye = cylinder(0.0015, 0.0015, 0.0024, 24, brass);
    eye.position.set(rodAt[0], 0.0016, rodAt[1]);
    part.add(body, blade, knob, slot, eye);
    part.scale.y = flip;
    group.add(part);
    return part;
  };
  const [upper, lower] = [jaw(1), jaw(-1)];
  const rod = cylinder(0.00075, 0.00075, 1, 18, steel);
  const caps = [1, -1].map(() => new Mesh(new SphereGeometry(0.0011, 18, 12), brass));
  group.add(rod, ...caps);

  // The needle at the estimate. The ink ends in front of the ruler, so from above its end
  // seems lower than it is; the point of the needle touches the graduation itself.
  const needle = new Group();
  const slider = clip(0.0020, 0.0009, 0.0150, brass);
  slider.position.y = -0.0010;
  const arrow = new Shape();
  // On the outer edge of the face, and tall enough to show above and below the thread of ink.
  arrow.moveTo(0.0122, 0);
  arrow.lineTo(0.0172, 0.0024);
  arrow.lineTo(0.0172, -0.0024);
  arrow.closePath();
  const point = new Mesh(new ExtrudeGeometry(arrow, { depth: 0.0003, bevelEnabled: true, bevelSize: 0.0001, bevelThickness: 0.0001, bevelSegments: 1 }), paint);
  point.position.z = FACE + 0.0003;
  const ring = cylinder(0.0015, 0.0015, 0.0020, 24, brass);
  ring.position.set(rodAt[0], 0, rodAt[1]);
  needle.add(slider, point, ring);
  group.add(needle);
  group.traverse((node) => { if (node.isMesh) node.castShadow = node.receiveShadow = true; });

  const [lo, hi, at] = [reading.ci_lo, reading.ci_hi, reading.estimate].map(heightOf);
  needle.position.y = at;
  /** The clips slide on to the edge together (first half), then open out to the interval. */
  group.close = (k) => {
    const on = smooth(0, 0.5, k);
    const open = smooth(0.4, 1, k);
    group.position.set(0.045 * (1 - on), 0, 0.026 * (1 - on)).applyAxisAngle(UP, RULER_TURN);
    group.position.y = SET.paper;
    const top = at + 0.0012 + (hi - at - 0.0012) * open;
    const bottom = at - 0.0012 + (lo - at + 0.0012) * open;
    upper.position.y = top;
    lower.position.y = bottom;
    rod.scale.y = top - bottom + 0.0080;
    rod.position.set(rodAt[0], (top + bottom) / 2, rodAt[1]);
    caps[0].position.set(rodAt[0], top + 0.0044, rodAt[1]);
    caps[1].position.set(rodAt[0], bottom - 0.0044, rodAt[1]);
  };
  return group;
}

/** Fades the blue of the livery, for the aircraft of the quiet months. */
function fadeLivery(material, amount) {
  if (!material.map) return material;
  const faded = material.clone();
  faded.onBeforeCompile = material.onBeforeCompile;
  faded.customProgramCacheKey = material.customProgramCacheKey;
  return edit(faded, `livery${amount}`, (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace('#include <color_fragment>', `#include <color_fragment>
      float blueness = smoothstep(0.02, 0.14, diffuseColor.b - diffuseColor.r);
      diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.36, 0.50, 0.66), blueness * ${amount.toFixed(3)});`);
  });
}

/**
 * What the model stands on: a brushed steel rod on a turned steel foot. It stretches with the
 * height of the aircraft and slides over the paper with it.
 */
function makeStand() {
  const steel = new MeshPhysicalMaterial({ color: new Color(0.66, 0.655, 0.64), metalness: 1, roughness: 0.30, envMapIntensity: 1.15 });
  const turned = new MeshPhysicalMaterial({ color: new Color(0.60, 0.595, 0.585), metalness: 1, roughness: 0.34, envMapIntensity: 1.1 });
  // Fine rings from the lathe, seen as a fan of light that turns with the lens.
  turned.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vTurned;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvTurned = position;');
    shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec3 vTurned;').replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
      float ring = length(vTurned.xz);
      normal = normalize(normal + mat3(viewMatrix) * vec3(vTurned.x, 0.0, vTurned.z) / max(ring, 0.0001) * 0.16 * sin(ring * 21000.0) * smoothstep(0.0009, 0.0002, fwidth(ring)));`);
  };
  turned.customProgramCacheKey = () => 'turned';
  const group = new Group();
  const [foot, bevel] = [[0.0118, 0.0121, 0.0022, 0.0011], [0.0110, 0.0118, 0.0006, 0.0025]].map(([top, bottom, height, y]) => {
    const mesh = new Mesh(new CylinderGeometry(top, bottom, height, 72), turned);
    mesh.position.y = SET.paper + y;
    return mesh;
  });
  const rod = new Mesh(new CylinderGeometry(0.00095, 0.00095, 1, 28), steel);
  const pin = new Mesh(new CylinderGeometry(0.00055, 0.00095, 0.0022, 18), steel); // into the belly
  const collar = new Mesh(new CylinderGeometry(0.0018, 0.0022, 0.0022, 32), steel);
  collar.position.y = SET.paper + 0.0038;
  for (const mesh of [foot, bevel, rod, pin, collar]) {
    mesh.castShadow = true;
    mesh.receiveShadow = mesh !== rod;
    group.add(mesh);
  }
  const shade = footShade(0.034, 0.034, 0.62);
  shade.position.y = SET.paper + 0.0001;
  group.add(shade);
  group.under = (position) => {
    const top = position.y - 0.0062;
    const bottom = SET.paper + 0.0030;
    group.visible = top - bottom > 0.004;
    group.position.set(position.x, 0, position.z);
    rod.scale.y = Math.max(0.0001, top - bottom);
    rod.position.y = (top + bottom) / 2;
    pin.position.y = top + 0.0002;
  };
  return group;
}

export class Aircraft {
  constructor(source, livery = 0) {
    this.object = source.clone(true);
    this.fans = [];
    this.object.traverse((node) => {
      if (/^Airliner_Fan_[LR]$/.test(node.name)) this.fans.push(node);
      if (node.name === 'Airliner_Gear') this.gear = node;
      if (node.isMesh && livery) node.material = fadeLivery(node.material, livery);
    });
    for (const [x, z, w, d] of [[0, 0.0345, 0.0042, 0.0052], [0.0118, -0.0012, 0.0058, 0.0066], [-0.0118, -0.0012, 0.0058, 0.0066]]) {
      const shade = footShade(w, d, 0.85);
      shade.position.set(x, -SET.wheels + 0.0001, z);
      this.gear.add(shade);
    }
    this.matrix = new Matrix4();
    this.v = Array.from({ length: 6 }, () => new Vector3());
  }

  /** Puts the aircraft `distance` along its route, its tail cone on the route a wake behind. */
  place(route, distance, time, gust = 0) {
    const { object } = this;
    const [tail, ahead, q, r, forward, left] = this.v;
    route.pointAt(distance - SET.wake, tail);
    route.pointAt(distance, ahead);
    const low = SET.paper + SET.wheels;
    const lift = (y) => { const h = y + 0.0012 - low; return low + (h + Math.sqrt(h * h + 0.000004)) / 2; };
    const rise = lift(route.pointAt(distance + 0.012, q).y) - lift(route.pointAt(distance - 0.024, r).y);
    forward.subVectors(ahead, tail).setY(0).normalize().setY(rise / 0.036).normalize();
    const flying = smooth(route.zeroAt - 0.05, route.zeroAt + 0.09, distance);
    const bank = flying * (0.28 - 0.20 * smooth(route.inkEnd - 0.04, route.end, distance) + 0.02 * Math.sin(time * 0.9)) + gust * 0.12 * Math.sin(time * 5.3) * Math.sin(time * 1.7);
    // Inward is to the right hand of the turn.
    left.crossVectors(UP, forward).normalize();
    const tilted = new Vector3().crossVectors(forward, left).multiplyScalar(Math.cos(bank)).addScaledVector(left, -Math.sin(bank)).normalize();
    left.crossVectors(tilted, forward).normalize();
    this.matrix.makeBasis(left, tilted, forward);
    object.quaternion.setFromRotationMatrix(this.matrix);
    q.copy(TAIL).applyQuaternion(object.quaternion);
    object.position.subVectors(tail, q);
    object.position.y = Math.max(object.position.y, lift(tail.y - q.y - 0.0004));
    object.position.y += flying * gust * 0.0012 * Math.sin(time * 4.1);
    this.gear.visible = distance < route.zeroAt - 0.03;
  }

  /** Where the ink comes out, in the frame of the ruler. */
  spout(out) {
    return out.copy(TAIL).applyQuaternion(this.object.quaternion).add(this.object.position);
  }

  spin(time) {
    this.fans.forEach((fan, i) => { fan.rotation.z = 0.3 + (i ? -1 : 1) * time * 31; });
  }
}

export class Flight {
  constructor(parts, band, seed = 1, twin = SET.twin) {
    this.style = INKS[band];
    this.group = new Group();
    this.seed = seed;
    this.twin = band === 'quiet';
    this.ruler = parts.ruler.clone(true);
    this.ruler.rotation.y = RULER_TURN;
    this.ruler.position.y = SET.paper;
    if (this.style.flute) {
      this.ruler.traverse((node) => {
        if (node.isMesh && node.material.name === 'Ruler_Flute') {
          const pale = node.material.clone();
          pale.onBeforeCompile = node.material.onBeforeCompile;
          pale.customProgramCacheKey = node.material.customProgramCacheKey;
          pale.color.setRGB(...this.style.flute);
          node.material = pale;
        }
      });
    }
    const shade = footShade(0.060, 0.056, 0.62);
    shade.position.set(0.001, 0.00012, -0.002);
    this.ruler.add(shade);
    this.aircraft = new Aircraft(parts.airliner, this.style.livery);
    this.stand = makeStand();
    this.group.add(this.ruler, this.aircraft.object, this.stand);
    if (this.twin) this.group.position.copy(twin);
    this.other = this.twin ? new Vector3() : twin.clone();
    this.trails = new Map();
  }

  /** Builds the ink and the caliper of one reading, or of clear weather when null. */
  prepare(key, reading, descriptive = false) {
    const route = new Route(reading ? reading.estimate : 0, { foot: this.group.position, others: reading ? [this.other] : [] });
    if (!reading) route.stopOnRunway();
    const colour = descriptive ? INKS.descriptive.ink : this.style.ink;
    const seed = this.seed + this.trails.size * 13;
    const thin = this.twin ? 0.94 : 1;
    const uniforms = { ends: { value: { x: 0, y: 0 } }, tail: { value: new Vector3() }, slim: { value: 1 }, pulled: { value: 0 } };
    const ink = new Mesh(inkGeometry(route, seed, thin), inkMaterial(colour, uniforms));
    ink.castShadow = true;
    ink.customDepthMaterial = inkShadow(uniforms);
    ink.receiveShadow = false; // a thread this thin only collects its own shadow as noise
    ink.frustumCulled = false;
    const wet = drips(route, colour, seed, thin);
    const group = new Group();
    group.add(ink, wet.group);
    let caliper = null;
    if (reading) {
      caliper = makeCaliper(reading, colour);
      caliper.rotation.y = RULER_TURN;
      group.add(caliper);
    }
    group.visible = false;
    this.group.add(group);
    this.trails.set(key, { route, ink, uniforms, wet, group, caliper, reading });
  }

  /**
   * Sets the whole flight as a function of its parameters: which reading, how far it has
   * flown (0 to 1), how far the caliper has closed and how far it has left (0 to 1). On the
   * way out the aircraft pulls its ink off the ruler, from the paper end, like a thread.
   */
  pose(key, { flown, clamp = 0, enter = 1, leave = 0, time = 0, gust = 0 }) {
    for (const [name, trail] of this.trails) trail.group.visible = name === key;
    const trail = this.trails.get(key);
    this.aircraft.object.visible = this.stand.visible = Boolean(trail);
    if (!trail) return;
    this.current = trail;
    const { route, ink, uniforms, caliper, wet } = trail;
    const away = leave * leave * 0.95;
    // A flight that has a reading to wind starts from where clear weather left the aircraft.
    const from0 = trail.reading ? route.start + (route.parked - route.start) * enter : route.start;
    const distance = from0 + (route.end - from0) * flown + away;
    this.aircraft.place(route, distance, time, gust);
    this.aircraft.spin(time);
    const plane = this.aircraft.object;
    plane.visible = leave < 0.99;
    this.stand.under(plane.position);
    this.stand.visible = this.stand.visible && plane.visible;

    const to = distance - SET.wake;
    const from = leave > 0 ? route.inkStart + (route.inkEnd + 1.0 - route.inkStart) * smooth(0, 1, leave) ** 1.15 : route.inkStart - 1;
    ink.visible = to > route.inkStart && to - from > 0.002;
    if (ink.visible) {
      ink.geometry.reveal(from, to);
      Object.assign(uniforms.ends.value, { x: from, y: to });
      // While the wheels are down the ink is a wet line on the runway, not a thread in the air.
      const under = route.pointAt(to);
      this.aircraft.spout(uniforms.tail.value).sub(under).multiplyScalar(smooth(0.0006, 0.012, under.y - SET.paper));
      uniforms.pulled.value = smooth(0, 0.12, leave);
      uniforms.slim.value = 1 - 0.35 * leave;
    }
    for (const { mesh, at } of wet.list) {
      const wetness = smooth(at, at + 0.05, to) * (leave > 0 ? smooth(at + 0.01, at - 0.03, from) : 1);
      mesh.visible = wetness > 0.02;
      mesh.scale.setScalar(Math.max(0.02, wetness));
    }
    if (caliper) {
      const closed = clamp * (1 - smooth(0, 0.35, leave));
      caliper.visible = closed > 0.002;
      if (caliper.visible) caliper.close(closed);
    }
  }

  /** The middle of the printed face as `camera` sees it: a function from a height of the picture to [x, y, z, minutes]. */
  scaleSeen(camera) {
    const [lo, hi] = SET.axis;
    const p = new Vector3();
    const scale = []; // graduation by graduation
    for (let m = lo; m <= hi + 1e-6; m += 0.02) {
      p.set(0, SET.zero + SET.minute * m, 0.0106).applyAxisAngle(UP, RULER_TURN).add(this.group.position).project(camera);
      scale.push([p.x, p.y, p.z, m]);
    }
    return (y) => {
      for (let i = 1; i < scale.length; i++) {
        const [a, b] = [scale[i - 1], scale[i]];
        if ((a[1] - y) * (b[1] - y) > 0) continue;
        const t = (y - a[1]) / (b[1] - a[1] || 1);
        return a.map((value, k) => value + (b[k] - value) * t);
      }
      return null;
    };
  }

  /**
   * What the coil says, measured the way a reader does it: the graduation behind the point
   * where the last lap of ink passes in front of the middle of the scale, as `camera` sees
   * it. Null when no lap crosses. It follows the planned route, so it checks the view (is
   * there parallax?). Whether the ink is drawn where the route says is what `&check` finds
   * out from the pixels, see js/scene.js. Nothing in the scene depends on either.
   */
  readOff(camera) {
    const trail = this.current;
    if (!trail || !trail.reading) return null;
    const { route } = trail;
    const p = new Vector3();
    const behind = this.scaleSeen(camera);
    const lap = Math.PI * 2 * SET.lap;
    const from = Math.max(route.zeroAt, route.inkEnd - lap * 0.999);
    let last = null;
    let found = null;
    for (let d = route.inkEnd; d >= from; d -= 0.0004) {
      route.pointAt(d, p).add(this.group.position).project(camera);
      const at = behind(p.y);
      const side = at && p.z < at[2] ? p.x - at[0] : null; // only ink that is nearer than the scale
      if (side !== null && last !== null && side * last.side <= 0) {
        const t = last.side / (last.side - side || 1);
        found = last.minutes + (at[3] - last.minutes) * t;
        break;
      }
      last = side === null ? null : { side, minutes: at[3] };
    }
    return found;
  }

  /**
   * World point just past the right-hand end of the top lap as `camera` sees it. The lap is
   * level there, so a tag at this point stands at the height of the estimate and the line of
   * ink itself leads from the graduation to the tag.
   */
  lapEnd(camera, out = new Vector3()) {
    const { reading } = this.current;
    const e = camera.matrixWorld.elements;
    out.set(e[0], 0, e[2]).normalize().multiplyScalar(SET.lap + 0.008);
    out.y = heightOf(reading ? reading.estimate : 0);
    return out.add(this.group.position);
  }

  /** World point beside the right-hand edge of the ruler, at `minutes` on its scale. */
  readingPoint(out = new Vector3(), which = 'estimate', beside = 0.0225) {
    const { reading } = this.current;
    out.set(beside, heightOf(reading ? reading[which] : 0), 0.0112).applyAxisAngle(UP, RULER_TURN);
    return out.add(this.group.position);
  }
}
