// The drafting table and its fixed furniture: sheet, grid, ruler towers, calipers,
// runways, lettering, stacked-paper hills, and the orthographic camera.
import * as THREE from '../vendor/three.module.js';
import { FONT, PALETTE, canvasTexture, edges, fill, flat, merge, outlined } from './kit.js';
import { WORLD } from './encoding.js';

const RULER_RADIUS = 0.62;
const FLAT = -Math.PI / 2; // lays an XY plane on the sheet, top edge away from the camera

/** Desk, drawing sheet with its frame, and a pencil grid. */
export function makeTable(x0, x1, z0, z1) {
  const group = new THREE.Group();
  const sheet = new THREE.Mesh(new THREE.PlaneGeometry(x1 - x0, z1 - z0), flat(PALETTE.sheet));
  sheet.rotation.x = FLAT;
  sheet.position.set((x0 + x1) / 2, 0, (z0 + z1) / 2);
  group.add(sheet);

  const fine = [];
  const coarse = [];
  for (let x = Math.ceil(x0); x <= x1; x++) {
    (x % 5 === 0 ? coarse : fine).push(x, 0.004, z0, x, 0.004, z1);
  }
  for (let z = Math.ceil(z0); z <= z1; z++) {
    (z % 5 === 0 ? coarse : fine).push(x0, 0.004, z, x1, 0.004, z);
  }
  const lines = (positions, color) => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    return new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color }));
  };
  group.add(lines(fine, PALETTE.grid), lines(coarse, PALETTE.pencil));
  const m = 0.6; // drawing frame, inset from the edge of the sheet
  const frame = [
    x0 + m, z0 + m, x1 - m, z0 + m, x1 - m, z0 + m, x1 - m, z1 - m,
    x1 - m, z1 - m, x0 + m, z1 - m, x0 + m, z1 - m, x0 + m, z0 + m,
  ];
  const framePositions = [];
  for (let i = 0; i < frame.length; i += 2) framePositions.push(frame[i], 0.006, frame[i + 1]);
  group.add(lines(framePositions, PALETTE.ink));
  return group;
}

/**
 * The control tower is a triangular scale ruler graduated in minutes. Tick values
 * come from the shared scale, so they follow the data range.
 */
export function makeRuler(scale, azimuth) {
  const height = scale.top;
  const faceWidth = 192; // pixels per face
  const ppu = faceWidth / (RULER_RADIUS * Math.sqrt(3));
  const texture = canvasTexture(faceWidth * 3, Math.round(height * ppu), (ctx, w, h) => {
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'right';
    const y = (minutes) => h - scale.heightOf(minutes) * ppu;
    const tenths = scale.unit * ppu >= 120; // room for a tick every tenth of a minute
    for (let face = 0; face < 3; face++) {
      const x = face * faceWidth;
      // The ruler is unlit so its numerals stay crisp; each face gets its own tone.
      ctx.fillStyle = ['#ffffff', '#e9e3d6', '#d8d1c2'][face];
      ctx.fillRect(x, 0, faceWidth, h);
      ctx.fillStyle = PALETTE.ink;
      for (let tick = scale.min * 10; tick <= scale.max * 10; tick++) {
        const whole = tick % 10 === 0;
        const half = tick % 5 === 0;
        if (!whole && !half && !tenths) continue;
        const length = whole ? 0.5 : half ? 0.3 : 0.16;
        const weight = tick === 0 ? 9 : whole ? 5 : 3;
        ctx.fillRect(x, y(tick / 10) - weight / 2, faceWidth * (tick === 0 ? 0.62 : length), weight);
        if (whole) {
          ctx.font = `700 78px ${FONT.sans}`;
          ctx.fillText(String(tick / 10), x + faceWidth - 14, y(tick / 10));
        }
      }
      ctx.font = `600 50px ${FONT.sans}`;
      ctx.fillText('min', x + faceWidth - 14, y(scale.max) - 78);
    }
  });
  const geometry = new THREE.CylinderGeometry(RULER_RADIUS, RULER_RADIUS, height, 3, 1);
  geometry.translate(0, height / 2, 0);
  const cap = fill(PALETTE.sheet);
  const ruler = new THREE.Mesh(geometry, [flat('#ffffff', { map: texture }), cap, cap]);
  ruler.add(edges(geometry, PALETTE.ink));
  // One face turned almost flat to the camera so the ticks read.
  ruler.rotation.y = azimuth - Math.PI / 3 + 0.22;
  return ruler;
}

/**
 * The 95% interval as a vernier caliper on the tick side of the ruler: one jaw at
 * ci_lo, one at ci_hi, and a slider whose tip points at the estimate. It stays off
 * the right half of the face, where the numerals are. Filled for busy months,
 * hollow for quiet.
 */
export function makeCaliper(reading, scale, tone, hollow, rulerRotation) {
  const group = new THREE.Group();
  const [face, line] = hollow ? [PALETTE.sheet, tone] : [tone, PALETTE.ink];
  const lo = scale.heightOf(reading.ci_lo);
  const hi = scale.heightOf(reading.ci_hi);
  const front = RULER_RADIUS / 2 + 0.08; // just off the face, in the face's own frame
  const edge = -RULER_RADIUS * 0.866;
  const add = (geometry, x, y) => {
    const part = outlined(geometry, face, line, 0.022);
    part.position.set(x, y, front);
    group.add(part);
  };
  const jaw = new THREE.BoxGeometry(0.62, 0.07, 0.1);
  add(jaw, edge + 0.12, lo);
  add(jaw, edge + 0.12, hi);
  add(new THREE.BoxGeometry(0.1, Math.max(hi - lo, 0.01), 0.1), edge - 0.2, (lo + hi) / 2);
  const estimate = scale.heightOf(reading.estimate);
  add(new THREE.BoxGeometry(0.3, 0.3, 0.16), edge - 0.24, estimate);
  add(new THREE.ConeGeometry(0.15, 0.36, 4).rotateZ(-Math.PI / 2), edge + 0.09, estimate);
  group.rotation.y = rulerRotation + Math.PI / 3; // local +Z is the face that reads
  return group;
}

/** A runway: an ochre wash on the sheet, because ochre is time on the ground. */
export function makeRunway(x, z0, z1) {
  const texture = canvasTexture(96, 512, (ctx, w, h) => {
    ctx.fillStyle = PALETTE.groundWash;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = PALETTE.ground;
    ctx.lineWidth = 5;
    ctx.strokeRect(2.5, 2.5, w - 5, h - 5);
    ctx.fillStyle = PALETTE.sheet;
    for (let i = 0; i < 6; i++) ctx.fillRect(14 + i * 12.5, h - 60, 6, 40); // threshold bars
    for (let yy = 80; yy < h - 110; yy += 64) ctx.fillRect(w / 2 - 3, yy, 6, 34); // centre line
  });
  const runway = new THREE.Mesh(new THREE.PlaneGeometry(1.1, z1 - z0), flat('#ffffff', { map: texture }));
  runway.rotation.x = FLAT;
  runway.position.set(x, 0.008, (z0 + z1) / 2);
  return runway;
}

/** The rollout: a strip of ochre ink that grows from touchdown to the stop. */
export function makeRollout(path, hollow) {
  const geometry = new THREE.BoxGeometry(0.22, 0.05, 1).translate(0, 0, 0.5);
  const strip = hollow
    ? outlined(geometry, PALETTE.sheet, PALETTE.ground, 0.03)
    : new THREE.Mesh(geometry, flat(PALETTE.ground));
  strip.position.set(path.touchdown.x, 0.05, path.touchdown.z);
  strip.visible = false;
  strip.setShare = (share) => {
    strip.visible = share > 0;
    strip.scale.z = Math.max(share * path.lenRoll, 0.001);
  };
  return strip;
}

/** Lettering drawn on the sheet itself. */
export function makeLettering(title, subtitle, width) {
  const ppu = 150;
  const height = 1.5;
  const texture = canvasTexture(width * ppu, height * ppu, (ctx, w, h) => {
    ctx.fillStyle = PALETTE.ink;
    ctx.textBaseline = 'alphabetic';
    ctx.font = `italic 400 112px ${FONT.serif}`;
    ctx.fillText(title, 6, h * 0.58, w - 12);
    ctx.font = `500 44px ${FONT.sans}`;
    ctx.fillStyle = PALETTE.pencil;
    ctx.letterSpacing = '4px';
    ctx.fillText(subtitle.toUpperCase(), 10, h * 0.92, w - 20);
  });
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    flat('#ffffff', { map: texture, transparent: true, depthWrite: false }),
  );
  mesh.rotation.x = FLAT;
  mesh.position.y = 0.01;
  return mesh;
}

/** Terrain as an architect would model it: sheets of paper cut along contours. */
export function makeHill(random, radius, layers) {
  const parts = [];
  const lobes = [random() * 6, random() * 6, 0.12 + random() * 0.14, 0.06 + random() * 0.08];
  const step = 0.24;
  for (let layer = 0; layer < layers; layer++) {
    const r = radius * (1 - (layer / layers) * 0.82);
    const shape = new THREE.Shape();
    for (let i = 0; i <= 28; i++) {
      const a = (i / 28) * Math.PI * 2;
      const wobble = 1 + lobes[2] * Math.sin(2 * a + lobes[0]) + lobes[3] * Math.sin(5 * a + lobes[1] + layer);
      const x = Math.cos(a) * r * wobble * 1.3;
      const y = Math.sin(a) * r * wobble * 0.8;
      if (i === 0) shape.moveTo(x, y);
      else shape.lineTo(x, y);
    }
    parts.push(
      new THREE.ExtrudeGeometry(shape, { depth: step, bevelEnabled: false })
        .rotateX(FLAT)
        .translate(0, layer * step, 0),
    );
  }
  const geometry = merge(parts);
  const hill = new THREE.Mesh(geometry, fill(PALETTE.sheet));
  hill.add(edges(geometry, PALETTE.pencil, 40));
  return hill;
}

/** Hills along the back of the sheet, from x0 to x1. */
export function addHills(scene, shadows, random, x0, x1) {
  for (let x = x0; x < x1; x += 7 + random() * 4) {
    const hill = makeHill(random, 2.4 + random() * 2.2, 3 + Math.floor(random() * 4));
    hill.position.set(x, 0, -16.5 - random() * 4.5);
    scene.add(hill);
    shadows.add(hill);
  }
}

/** A pencil left on the desk, at desk scale, to say how small the airport is. */
export function makePencil(length) {
  const radius = 0.55;
  const along = (geometry, x) => geometry.rotateZ(-Math.PI / 2).translate(x, radius, 0);
  const body = along(new THREE.CylinderGeometry(radius, radius, length, 6), 0);
  const wood = along(new THREE.CylinderGeometry(0.16, radius, 1.5, 6), length / 2 + 0.75);
  const lead = along(new THREE.CylinderGeometry(0.01, 0.16, 0.44, 6), length / 2 + 1.72);
  const pencil = new THREE.Mesh(body, fill(PALETTE.ink));
  pencil.add(new THREE.Mesh(wood, fill(PALETTE.sheet)), new THREE.Mesh(lead, fill(PALETTE.ink)));
  pencil.add(edges(body, PALETTE.pencil), edges(wood, PALETTE.ink));
  return pencil;
}

/**
 * Orthographic camera. With no perspective, a tick is the same height everywhere
 * on screen, which is what lets two coils be compared across the sheet.
 */
export class CameraRig {
  constructor() {
    this.camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 1, 900);
    this.view = { center: new THREE.Vector3(), zoom: 30, azimuth: 0.7, elevation: 0.5 };
    this.viewport = { width: 1, height: 1 };
  }

  static basis(azimuth, elevation) {
    const toCamera = new THREE.Vector3(
      Math.sin(azimuth) * Math.cos(elevation),
      Math.sin(elevation),
      Math.cos(azimuth) * Math.cos(elevation),
    );
    const right = new THREE.Vector3(Math.cos(azimuth), 0, -Math.sin(azimuth));
    const up = new THREE.Vector3().crossVectors(toCamera, right);
    return { toCamera, right, up };
  }

  /** The view that fits `box` inside the `stage` rectangle (CSS pixels). */
  fit(box, stage, azimuth, elevation) {
    const { right, up } = CameraRig.basis(azimuth, elevation);
    let r0 = Infinity, r1 = -Infinity, u0 = Infinity, u1 = -Infinity;
    const corner = new THREE.Vector3();
    for (let i = 0; i < 8; i++) {
      corner.set(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z);
      const r = corner.dot(right);
      const u = corner.dot(up);
      r0 = Math.min(r0, r); r1 = Math.max(r1, r);
      u0 = Math.min(u0, u); u1 = Math.max(u1, u);
    }
    const zoom = Math.min(stage.width / (r1 - r0), stage.height / (u1 - u0));
    const { width, height } = this.viewport;
    const centerRight = (r0 + r1) / 2 - (stage.x + stage.width / 2 - width / 2) / zoom;
    const centerUp = (u0 + u1) / 2 + (stage.y + stage.height / 2 - height / 2) / zoom;
    const center = right.clone().multiplyScalar(centerRight).addScaledVector(up, centerUp);
    return { center, zoom, azimuth, elevation };
  }

  static mix(a, b, t) {
    return {
      center: a.center.clone().lerp(b.center, t),
      zoom: Math.exp(Math.log(a.zoom) * (1 - t) + Math.log(b.zoom) * t),
      azimuth: a.azimuth + (b.azimuth - a.azimuth) * t,
      elevation: a.elevation + (b.elevation - a.elevation) * t,
    };
  }

  apply(view) {
    this.view = view;
    const { width, height } = this.viewport;
    const { toCamera } = CameraRig.basis(view.azimuth, view.elevation);
    const c = this.camera;
    c.left = -width / 2 / view.zoom;
    c.right = width / 2 / view.zoom;
    c.top = height / 2 / view.zoom;
    c.bottom = -height / 2 / view.zoom;
    c.position.copy(view.center).addScaledVector(toCamera, 400);
    c.lookAt(view.center);
    c.updateProjectionMatrix();
    c.updateMatrixWorld();
  }

  /** World point to CSS pixels. */
  project(point, out = new THREE.Vector3()) {
    out.copy(point).project(this.camera);
    out.x = (out.x * 0.5 + 0.5) * this.viewport.width;
    out.y = (-out.y * 0.5 + 0.5) * this.viewport.height;
    return out;
  }
}
