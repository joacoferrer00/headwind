// Weather, played by the things on a desk. None of it carries data: it only says which
// kind of weather a reading belongs to.
//   thunderstorm    the window goes dark, the desk lamp flickers, a spark jumps from the
//                   ruler to the aircraft
//   snow_ice        eraser crumbs fall and settle on the drawing
//   low_visibility  a breath of vapour lies on the paper
//   strong_wind     loose sheets blow across the desk and lift the corner of the drawing
import {
  BufferAttribute, BufferGeometry, Color, DoubleSide, DynamicDrawUsage, Group, InstancedMesh, Matrix4, Mesh, MeshStandardMaterial,
  Object3D, PlaneGeometry, RawShaderMaterial, Vector2, Vector3,
} from '../vendor/three.bundle.js';
import { SET, smooth } from './encoding.js';
import { RULER_TURN } from './flight.js';
import { rng } from './stage.js';
import { edit, notes } from './surfaces.js';

const tint = (r, g, b) => new Color().setRGB(r, g, b);
// A calm day is the light of the Cycles stills (blender/paths.py): sun 6 with its tint, the
// room as the bake has it (sky 1), 0.15 of a stop on the lens. The weather moves away from that.
const CLEAR = { sun: 6.0, sky: 1, window: 1, exposure: 1.11, mist: 0, sunTint: tint(1, 0.90, 0.78) };
const MOODS = {
  thunderstorm: { sun: 0.09, sky: 0.10, window: 1.3, exposure: 1.5, sunTint: tint(0.50, 0.66, 1) },
  snow_ice: { sun: 3.2, sky: 1, window: 1, exposure: 1.2, sunTint: tint(0.84, 0.92, 1) },
  low_visibility: { sun: 4.2, sky: 0.8, window: 1, exposure: 1.2, mist: 1, sunTint: tint(1, 0.94, 0.86) },
  strong_wind: { sun: 6.75, sky: 0.87, window: 1, exposure: 1.06, sunTint: tint(1, 0.92, 0.82) },
};

/** Seconds at which a frozen picture of each kind looks most like itself. */
export const MOMENT = { thunderstorm: 22.35, snow_ice: 7.3, low_visibility: 9, strong_wind: 11 };

/** A moment with the spark in the air, to warm its shaders up. */
export const STRIKE = 20.84;

const STORM = 5.2; // seconds between two discharges, slow enough to be safe to look at

/** The light of `key` at strength `w`, on top of a calm day. */
export function moodOf(key, w, time) {
  const to = MOODS[key];
  const mood = { ...CLEAR, sunTint: CLEAR.sunTint.clone(), lamp: 0, lampDown: 0, flash: 0 };
  if (!to || w <= 0) return mood;
  for (const name of ['sun', 'sky', 'window', 'exposure', 'mist']) mood[name] += ((to[name] || 0) - mood[name]) * w;
  mood.sunTint.lerp(to.sunTint, w);
  if (key === 'thunderstorm') {
    const beat = time % STORM;
    const flash = Math.exp(-beat * 7) * smooth(0, 0.04, beat) + (beat > 0.5 ? 0.55 * Math.exp(-(beat - 0.5) * 8) : 0);
    // A tungsten lamp on a bad supply: it sags with the strike and takes a second to recover.
    const sag = 1 - 0.75 * Math.exp(-beat * 1.9);
    mood.lamp = w * sag * (0.93 + 0.05 * Math.sin(time * 23) * Math.sin(time * 5.1));
    mood.lampDown = smooth(0, 0.8, w);
    mood.flash = flash * w;
    // The eye of the camera is caught open by the flash. The light itself comes from the spark.
    mood.exposure *= 1 + 0.35 * flash * w;
    mood.window += flash * 1.4 * w;
  } else if (key === 'strong_wind') {
    mood.sun *= 1 - 0.22 * w * (0.5 + 0.5 * Math.sin(time * 0.9)); // clouds crossing fast
  }
  return mood;
}

const dummy = new Object3D();

// The shutter stays open for a moment. A sheet is drawn at several moments of it, each on its
// own share of the pixels, and the film averages them. The last moment has half of the pixels, as when a flash ends the exposure: the edge that leads stays crisp and the others
// trail off behind it, along the way the sheet flies.
const MOMENTS = 6;
const SHUTTER = 1 / 75;

/** Places on the upper skin of the aircraft, in its own frame, for crumbs to lie on. */
function perches(aircraft, count, random) {
  const spots = [];
  const meshes = [];
  aircraft.traverse((node) => { if (node.isMesh && /Fuselage|Wings/.test(node.material.name)) meshes.push(node.geometry.attributes); });
  for (let tries = 0; spots.length < count && tries < 9000; tries++) {
    const { position, normal } = meshes[Math.floor(random() * meshes.length)];
    const i = Math.floor(random() * position.count);
    if (normal.getY(i) > 0.90) spots.push(new Vector3(position.getX(i), position.getY(i), position.getZ(i)));
  }
  return spots;
}

/**
 * Rubber crumbs: torn little bits of half a millimetre, no two alike, tumbling down.
 * Some have come to rest on the paper, on top of the ruler and on the aircraft.
 */
function crumbs(source, aircraft) {
  const group = new Group();
  const random = rng(8);
  const models = [];
  source.traverse((node) => { if (/^Crumb_\d$/.test(node.name)) models.push(node); });
  const material = models[0].material.clone();
  material.color.setRGB(0.90, 0.89, 0.87);
  const each = (parent, count, make) => models.map((model) => {
    const geometry = model.geometry.clone(); // torn: every point is pushed about
    const { position } = geometry.attributes;
    for (let i = 0; i < position.count; i++) {
      const [x, y, z] = [position.getX(i), position.getY(i), position.getZ(i)];
      const k = 1 + 0.34 * Math.sin(x * 5200 + z * 3900) * Math.cos(y * 4700 + x * 2100);
      position.setXYZ(i, x * k * 0.72, y * k, z * k * 1.15);
    }
    geometry.computeVertexNormals();
    const mesh = new InstancedMesh(geometry, material, count);
    Object.assign(mesh, { castShadow: true, receiveShadow: true, frustumCulled: false });
    mesh.instanceMatrix.setUsage(DynamicDrawUsage);
    parent.add(mesh);
    return { mesh, flakes: Array.from({ length: count }, make) };
  });
  // The crumbs of the assets are about 3 mm long, so 0.16 to 0.5 of that is 0.5 to 1.5 mm.
  const size = () => 0.16 + 0.34 * random() ** 1.8 + (random() < 0.08 ? 0.16 : 0);
  const shape = () => ({ size: size(), sx: 0.7 + random() * 0.7, sy: 0.5 + random() * 0.9, a: random() * 6.3, b: random() * 6.3 });
  const falling = each(group, 240, () => ({
    ...shape(), x: random() * 0.86 - 0.44, z: random() * 0.92 - 0.42, phase: random(), speed: 0.07 + random() * 0.07,
    spin: (random() - 0.5) * 7, sway: 0.002 + random() * 0.009,
  }));
  // A few pass close to the lens, where they blur into soft discs.
  falling.forEach(({ flakes }) => flakes.slice(0, 14).forEach((f) => { f.z = 0.24 + random() * 0.34; f.x = random() * 0.5 - 0.22; f.size = 0.42 + random() * 0.4; }));
  const resting = each(group, 250, () => {
    const onRuler = random() < 0.035;
    const heap = random() < 0.3; // they gather against the foot of the ruler
    const r = heap ? 0.024 + 0.030 * random() ** 2 : Math.sqrt(random());
    const a = random() * 6.3;
    return {
      ...shape(), at: random(), y: onRuler ? 0.3004 : SET.paper,
      x: onRuler ? (random() - 0.5) * 0.014 : heap ? r * Math.cos(a) : r * Math.cos(a) * 0.32 - 0.02,
      z: onRuler ? (random() - 0.6) * 0.012 : heap ? r * Math.sin(a) : r * Math.sin(a) * 0.22,
    };
  });
  resting.forEach(({ flakes }) => { // nothing lies inside the foot of the ruler
    for (const f of flakes) if (f.y < 0.1 && Math.hypot(f.x, f.z) < 0.023) f.x += 0.05;
  });
  const aboard = new Group();
  aircraft.add(aboard);
  const spots = perches(aircraft, 90, random);
  const riding = each(aboard, 18, () => { const p = spots.pop() || new Vector3(0, 0.0055, 0); return { ...shape(), at: random(), x: p.x, y: p.y, z: p.z }; });
  const lay = (list, w) => {
    for (const { mesh, flakes } of list) {
      flakes.forEach((f, i) => {
        const k = f.size * smooth(f.at * 0.85, f.at * 0.85 + 0.15, w);
        dummy.position.set(f.x, f.y, f.z);
        dummy.rotation.set(0, f.a, 0);
        dummy.scale.set(k * f.sx, k * f.sy, k);
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);
      });
      mesh.instanceMatrix.needsUpdate = true;
    }
  };
  return {
    group,
    update(w, time) {
      const top = 0.44;
      for (const { mesh, flakes } of falling) {
        flakes.forEach((f, i) => {
          const y = top * (1 - ((time * f.speed / top + f.phase) % 1));
          dummy.position.set(f.x + Math.sin(time * 1.7 + f.a) * f.sway, y, f.z + Math.cos(time * 1.3 + f.b) * f.sway);
          dummy.rotation.set(f.a + time * f.spin, f.b + time * f.spin * 0.4, time * f.spin * 0.7);
          const k = f.size * smooth(f.phase * 0.6, f.phase * 0.6 + 0.3, w);
          dummy.scale.set(k * f.sx, k * f.sy * 1.3, k);
          dummy.updateMatrix();
          mesh.setMatrixAt(i, dummy.matrix);
        });
        mesh.instanceMatrix.needsUpdate = true;
      }
      aboard.visible = w > 0.01;
      if (this.rested === w) return;
      this.rested = w;
      lay(resting, w);
      lay(riding, w);
    },
    off() { aboard.visible = false; },
  };
}

function looseSheets(sheet) {
  const group = new Group();
  const random = rng(31);
  const paper = sheet.material.normalMap;
  const written = notes();
  const frames = { value: 0 };
  const looks = [[0.80, 0.775, 0.705], [0.78, 0.76, 0.70], [0.80, 0.74, 0.56], [0.74, 0.77, 0.80]].map(([r, g, b]) =>
    edit(new MeshStandardMaterial({ color: tint(r, g, b), map: written, roughness: 0.86, normalMap: paper, normalScale: new Vector2(0.22, 0.22), side: DoubleSide }), 'sheet', (shader) => {
      shader.uniforms.frames = frames;
      shader.vertexShader = shader.vertexShader.replace('#include <common>', '#include <common>\nattribute float moment; varying float vMoment;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvMoment = moment;');
      shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform float frames; varying float vMoment;').replace('#include <map_fragment>', `
        vec2 cell = gl_FragCoord.xy + 5.588238 * frames;
        float share = fract(52.9829189 * fract(dot(cell, vec2(0.06711056, 0.00583715))));
        if (abs(floor(max(0.0, share - 0.50) / 0.50 * ${MOMENTS - 1}.0 + step(0.50, share)) - vMoment) > 0.5) discard;
        #include <map_fragment>`);
      // Thin paper: a fifth of the sun that falls on its back comes through, warm, and so does
      // the window behind it. The side that faces the room is the darker one.
      shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
        vec3 through = inverseTransformDirection(-geometryViewDir, viewMatrix), back = inverseTransformDirection(-normal, viewMatrix);
        float seen = dot(textureLod(envMap, envMapRotation * through, roughnessToMip(0.55)).rgb, vec3(0.33)), shaded = dot(textureLod(envMap, envMapRotation * back, roughnessToMip(1.0)).rgb, vec3(0.33));
        outgoingLight *= 0.34 + 0.36 * smoothstep(-0.5, 0.95, inverseTransformDirection(normal, viewMatrix).y);
        float edge = 1.0 - abs(dot(normal, geometryViewDir)); // seen along the sheet there is more paper to go through
        outgoingLight += diffuseColor.rgb * vec3(1.0, 0.95, 0.86) * envMapIntensity * (0.36 * min(seen, 5.0) + 0.20 * shaded) * (1.0 - 0.55 * edge * edge * edge);
        outgoingLight += diffuseColor.rgb * vec3(1.0, 0.92, 0.78) * directionalLights[0].color * saturate(-dot(normal, directionalLights[0].direction)) * 0.20;
        // The cut edge of the sheet: a tenth of a millimetre of bare fibre that takes light from everywhere.
        vec2 rim = min(vMapUv, 1.0 - vMapUv) / max(fwidth(vMapUv), vec2(1e-5));
        outgoingLight += smoothstep(0.9, 0.2, min(rim.x, rim.y)) * vec3(1.0, 0.98, 0.93) * (0.04 * directionalLights[0].color + 0.06 * envMapIntensity * (0.4 + shaded));
        #include <opaque_fragment>`);
    }));
  const sheets = [
    // [size x, size y, height, depth, phase, speed, look]
    [0.105, 0.074, 0.100, -0.14, 0.02, 0.21, 0], [0.074, 0.074, 0.145, -0.12, 0.36, 0.25, 2], [0.148, 0.105, 0.05, -0.33, 0.62, 0.18, 1],
    [0.082, 0.058, 0.150, -0.13, 0.17, 0.22, 0], [0.105, 0.074, 0.12, -0.42, 0.50, 0.2, 1], [0.074, 0.052, 0.160, -0.16, 0.74, 0.27, 3], [0.09, 0.064, 0.028, 0.27, 0.50, 0.23, 0], [0.05, 0.05, 0.13, -0.36, 0.86, 0.24, 2],
  ].map(([sx, sy, height, depth, phase, speed, look]) => {
    const flat = new PlaneGeometry(sx, sy, 22, 10).rotateX(-Math.PI / 2);
    const { position, uv } = flat.attributes;
    const many = position.count * MOMENTS;
    const geometry = new BufferGeometry();
    geometry.setAttribute('position', new BufferAttribute(new Float32Array(many * 3), 3));
    geometry.setAttribute('normal', new BufferAttribute(new Float32Array(many * 3), 3));
    geometry.setAttribute('uv', new BufferAttribute(new Float32Array(many * 2).map((_, i) => uv.array[i % uv.array.length]), 2));
    geometry.setAttribute('moment', new BufferAttribute(new Float32Array(many).map((_, i) => Math.floor(i / position.count)), 1));
    geometry.setIndex(Array.from({ length: flat.index.count * MOMENTS }, (_, i) => flat.index.array[i % flat.index.count] + Math.floor(i / flat.index.count) * position.count));
    const mesh = new Mesh(geometry, looks[look]);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    group.add(mesh);
    return { mesh, rest: position.array, points: position.count, sx, sy, height, depth, phase, speed, a: random() * 6.3, b: random() * 6.3 };
  });
  const flutter = { value: 0 };
  const clock = { value: 0 };
  const at = new Vector3();
  edit(sheet.material, 'flutter', (shader) => {
    Object.assign(shader.uniforms, { flutter, clock });
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nuniform float flutter, clock;')
      .replace('#include <begin_vertex>', `#include <begin_vertex>
        float corner = smoothstep(0.10, 0.27, position.x) * smoothstep(-0.02, -0.19, position.z);
        transformed.y += flutter * corner * (0.030 + 0.012 * sin(clock * 8.0 + position.x * 46.0) + 0.006 * sin(clock * 13.0 - position.z * 60.0));`);
  });
  return {
    group,
    update(w, time) {
      flutter.value = w;
      clock.value = time;
      group.visible = w > 0.01;
      if (!group.visible) return;
      frames.value = (frames.value + 1) % 64;
      for (const s of sheets) {
        const { mesh } = s;
        const { position } = mesh.geometry.attributes;
        const now = (time * s.speed * 0.55 + s.phase) % 1;
        mesh.visible = w > s.phase * 0.5 && now > 0.004;
        if (!mesh.visible) continue;
        for (let k = 0; k < MOMENTS; k++) {
          const t = time - (k / (MOMENTS - 1)) * SHUTTER;
          const run = now + (t - time) * s.speed * 0.55;
          dummy.position.set(-0.55 + run * 1.15, s.height + 0.035 * Math.sin(run * 9 + s.a) + 0.02, s.depth + 0.04 * Math.sin(run * 6 + s.b));
          dummy.rotation.set(0.5 * Math.sin(t * 1.9 + s.a), s.b + t * 0.35, 0.65 * Math.sin(t * 1.55 + s.b) - 0.25);
          dummy.scale.setScalar(1);
          dummy.updateMatrix();
          for (let i = 0; i < s.points; i++) {
            const x = s.rest[i * 3] / s.sx;
            const z = s.rest[i * 3 + 2] / s.sy;
            at.set(s.rest[i * 3] * (1 - 0.22 * Math.abs(x)), s.sx * (0.42 * (x * x - 0.08) + 0.055 * Math.sin(x * 7 - t * 9 + s.a) + 0.10 * x * z), s.rest[i * 3 + 2]);
            at.applyMatrix4(dummy.matrix).toArray(position.array, (k * s.points + i) * 3);
          }
        }
        position.needsUpdate = true;
        mesh.geometry.computeVertexNormals();
      }
    },
  };
}

const FIN = [0.0226, -0.0545]; // the top of the tail fin, in the aircraft: height and length

/** A discharge from the aluminium edge of the ruler to the top of the tail fin. */
const SEGMENTS = 28;
function discharge(stage) {
  const group = new Group();
  const random = rng(77);
  // Glowing air has no surface, so nothing is modelled: a card that faces the lens carries the
  // channel as a broken line, and every pixel takes its light from the distance to that line,
  // in metres. The core burns out over three or four pixels, and the air round it glows violet.
  // The card adds to what is behind it and takes the blur off there (alpha 0, which js/post.js
  // takes as `leave this alone`).
  const channel = Array.from({ length: SEGMENTS + 1 }, () => new Vector3()); // x, y, strength of the piece that starts here
  const air = new RawShaderMaterial({
    uniforms: { channel: { value: channel }, gap: { value: 1 } },
    vertexShader: 'precision highp float; attribute vec3 position; uniform mat4 modelViewMatrix, projectionMatrix; varying vec2 at; void main() { at = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `precision highp float; uniform vec3 channel[${SEGMENTS + 1}]; uniform float gap; varying vec2 at;
      void main() {
        float core = 0.0, halo = 0.0, near = 0.0;
        for (int i = 0; i < ${SEGMENTS}; i++) {
          vec3 a = channel[i], b = channel[i + 1];
          if (a.z <= 0.0) continue;
          vec2 l = b.xy - a.xy;
          float t = clamp(dot(at - a.xy, l) / dot(l, l), 0.0, 1.0), d = length(at - a.xy - l * t) * gap, k = mix(a.z, max(b.z, a.z * 0.5), t);
          core = max(core, k * exp(-d * d / (0.00042 * 0.00042 * (0.25 + 0.75 * k))));
          halo = max(halo, k * exp(-d / 0.00065));
          near = max(near, exp(-d * d / 0.0000030));
        }
        float ends = exp(-length(at) * gap / 0.0007) + 0.8 * exp(-length(at - vec2(1.0, 0.0)) * gap / 0.0007); // where it touches metal
        gl_FragColor = vec4(vec3(90.0, 95.0, 110.0) * core + vec3(1.5, 1.6, 4.6) * halo + vec3(9.0, 9.5, 14.0) * ends, min(1.0, near * 1.6));
      }`,
    transparent: true, depthWrite: false, blending: 5, blendSrc: 201, blendDst: 201, blendSrcAlpha: 200, blendDstAlpha: 205, side: DoubleSide,
  });
  const card = new Mesh(new PlaneGeometry(1.7, 1.3).translate(0.5, 0, 0), air);
  card.frustumCulled = false;
  group.add(card);
  /** A broken line: the middle of every piece is pushed aside, by less at every scale. */
  const broken = (from, to, push, levels) => {
    let points = [from, to];
    for (let level = 0; level < levels; level++, push *= 0.54) {
      points = points.flatMap((p, i) => {
        if (i === points.length - 1) return [p];
        const middle = p.clone().lerp(points[i + 1], 0.38 + random() * 0.24);
        return [p, middle.add(new Vector3((random() - 0.5) * push * 0.4, (random() - 0.5) * push, (random() - 0.5) * push))];
      });
    }
    return points;
  };
  const bolts = Array.from({ length: 6 }, () => { // a short gap: a few soft kinks and no branch, which would end in mid air
    const main = broken(new Vector3(0, 0, 1), new Vector3(1, 0, 1), 0.24, 4);
    const bow = 0.10 + random() * 0.10; // hot air rises and takes the channel with it (y of the card points down)
    const out = main.map((p, i) => new Vector3(p.x, p.y - bow * 4 * p.x * (1 - p.x), i === main.length - 1 ? 0 : 1));
    return out;
  });
  const [tip, edge, other, turned] = Array.from({ length: 4 }, () => new Vector3());
  const basis = new Matrix4();
  return {
    group,
    off() { group.visible = false; stage.spark.intensity = 0; },
    update(w, time, aircraft) {
      const beat = time % STORM;
      const on = w > 0.6 && aircraft.visible && (beat < 0.09 || (beat > 0.17 && beat < 0.22) || (beat > 0.5 && beat < 0.57));
      group.visible = on;
      stage.spark.intensity = on ? 0.060 : 0;
      if (!on) return;
      const frame = Math.floor(time * 24) % bolts.length;
      channel.forEach((p, i) => (bolts[frame][i] ? p.copy(bolts[frame][i]) : p.set(0, 0, 0)));
      aircraft.updateMatrixWorld();
      tip.set(0, FIN[0], FIN[1]).applyMatrix4(aircraft.matrixWorld);
      let best = Infinity;
      for (const [x, z] of [[0.0169, 0.0105], [-0.0169, 0.0105], [0, -0.0193]]) {
        other.set(x, 0, z).applyAxisAngle(new Vector3(0, 1, 0), RULER_TURN);
        other.y = tip.y + 0.004;
        if (other.distanceTo(tip) < best) { best = other.distanceTo(tip); edge.copy(other); }
      }
      group.position.copy(edge);
      other.subVectors(tip, edge).normalize(); // the card holds both ends and turns about them to face the lens
      turned.subVectors(stage.camera.position, edge).addScaledVector(other, -turned.dot(other)).normalize();
      group.quaternion.setFromRotationMatrix(basis.makeBasis(other, new Vector3().crossVectors(turned, other), turned));
      group.scale.setScalar(best);
      air.uniforms.gap.value = best;
      // The light hangs in front of the tail fin and a little ahead of it, or the lacquer of the ruler would mirror it over the numerals, so the fin, the ruler and the sheet all catch it.
      stage.spark.position.copy(tip).add(turned.set(-0.014, 0.020, 0.050));
      stage.spark.target.position.lerpVectors(edge, tip, 0.5).add(turned.set(0, -0.035, 0));
    },
  };
}

/** Builds the props of the weather kinds that the data asks for. */
export function makeWeather(stage, keys, aircraft) {
  const kinds = {};
  if (keys.includes('snow_ice') && stage.assets.props) kinds.snow_ice = crumbs(stage.assets.props, aircraft);
  if (keys.includes('strong_wind')) kinds.strong_wind = looseSheets(stage.sheet);
  if (keys.includes('thunderstorm')) kinds.thunderstorm = discharge(stage);
  for (const kind of Object.values(kinds)) stage.scene.add(kind.group);
  return {
    kinds,
    update(key, w, time, aircraft) {
      const mood = moodOf(key, w, time);
      stage.light(mood);
      for (const [name, kind] of Object.entries(kinds)) {
        const strength = name === key ? w : 0;
        kind.group.visible = strength > 0.01;
        if (strength > 0.01 || kind.active) kind.update(strength, time, aircraft);
        if (strength <= 0.01 && kind.off) kind.off();
        kind.active = strength > 0.01;
      }
      return mood;
    },
  };
}
