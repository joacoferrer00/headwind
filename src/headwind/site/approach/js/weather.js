// Weather, played by stationery. None of it carries data: it only says which kind
// of weather the station stands for.
//   thunderstorm    an angry pencil scribble that strikes the ruler
//   snow_ice        confetti falling from a sheet full of punched holes
//   low_visibility  tracing paper laid over the runway
//   strong_wind     loose sheets blown across the drawing
import * as THREE from '../vendor/three.module.js';
import { PALETTE, canvasTexture, edges, fill, flat } from './kit.js';
import { WORLD } from './encoding.js';

const dummy = new THREE.Object3D();

function thunderstorm({ scale, random, shadows, strikes = true }) {
  const group = new THREE.Group();
  const cloudY = scale.top + 1.9;
  const material = flat(PALETTE.ink);
  // Three versions of the same scribble, swapped a few times a second, the way
  // hand-drawn animation "boils".
  const frames = [0, 1, 2].map(() => {
    const points = [];
    for (let i = 0; i < 64; i++) {
      const a = random() * Math.PI * 2;
      const b = (random() - 0.5) * Math.PI;
      const r = 0.45 + random() * 0.55;
      points.push(new THREE.Vector3(
        Math.cos(a) * Math.cos(b) * 2.1 * r + 0.2,
        cloudY + Math.sin(b) * 0.8 * r,
        Math.sin(a) * Math.cos(b) * 1.5 * r - 0.3,
      ));
    }
    const curve = new THREE.CatmullRomCurve3(points, true, 'catmullrom', 0.7);
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 520, 0.035, 4, true), material);
    group.add(mesh);
    shadows.add(mesh);
    return mesh;
  });
  // The bolt lands on top of the ruler, which makes a fine lightning rod.
  const zigzag = [
    [0.5, cloudY - 0.5, -0.2], [-0.35, cloudY - 1.0, 0.1], [0.4, cloudY - 1.25, 0],
    [-0.25, scale.top + 0.5, 0.05], [0.2, scale.top + 0.36, 0], [0, scale.top, 0],
  ].map((p) => new THREE.Vector3(...p));
  const bolt = new THREE.Mesh(
    new THREE.TubeGeometry(new THREE.CatmullRomCurve3(zigzag, false, 'catmullrom', 0), 60, 0.07, 4),
    material,
  );
  if (strikes) group.add(bolt);
  return {
    group,
    update(time, still, shift) {
      bolt.position.x = -shift; // the cloud may drift, the bolt stays on its ruler
      const frame = still ? 0 : Math.floor(time * 8) % frames.length;
      frames.forEach((mesh, i) => { mesh.visible = i === frame; });
      const beat = time % 2.7;
      bolt.visible = still || beat < 0.1 || (beat > 0.18 && beat < 0.34);
    },
  };
}

function snow({ scale, random, shadows, punched = true }) {
  const group = new THREE.Group();
  const sheetY = scale.top + 1.4;
  const holes = canvasTexture(512, 384, (ctx, w, h) => {
    ctx.fillStyle = PALETTE.sheet;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = PALETTE.pencil;
    ctx.lineWidth = 6;
    ctx.strokeRect(3, 3, w - 6, h - 6);
    ctx.globalCompositeOperation = 'destination-out';
    for (let y = 48; y < h; y += 58) {
      for (let x = 44 + ((y / 58) % 2) * 28; x < w - 20; x += 56) {
        ctx.beginPath();
        ctx.arc(x, y, 15, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  });
  const sheet = new THREE.Mesh(
    new THREE.PlaneGeometry(4.6, 3.4),
    fill('#ffffff', { map: holes, alphaTest: 0.5, side: THREE.DoubleSide }),
  );
  sheet.rotation.set(-Math.PI / 2 + 0.08, 0, 0.06);
  sheet.position.set(0.1, sheetY, 0.2);
  if (punched) {
    group.add(sheet);
    shadows.add(sheet);
  }

  const disc = canvasTexture(64, 64, (ctx) => {
    ctx.fillStyle = PALETTE.sheet;
    ctx.strokeStyle = PALETTE.ink;
    ctx.lineWidth = 7;
    ctx.beginPath();
    ctx.arc(32, 32, 25, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  });
  const falling = 150;
  const landed = 90;
  const confetti = new THREE.InstancedMesh(
    new THREE.PlaneGeometry(0.2, 0.2),
    flat('#ffffff', { map: disc, alphaTest: 0.5, side: THREE.DoubleSide }),
    falling + landed,
  );
  confetti.frustumCulled = false;
  const flakes = Array.from({ length: falling }, () => ({
    x: 0.1 + (random() - 0.5) * 4.2,
    z: 0.2 + (random() - 0.5) * 3,
    speed: 0.5 + random() * 0.7,
    phase: random() * 20,
    spin: 1 + random() * 3,
  }));
  for (let i = 0; i < landed; i++) {
    const a = random() * Math.PI * 2;
    const r = Math.sqrt(random()) * 3.6;
    dummy.position.set(0.1 + Math.cos(a) * r, 0.02 + i * 0.0004, 0.6 + Math.sin(a) * r);
    dummy.rotation.set(-Math.PI / 2, 0, 0);
    dummy.updateMatrix();
    confetti.setMatrixAt(falling + i, dummy.matrix);
  }
  group.add(confetti);
  return {
    group,
    update(time) {
      flakes.forEach((flake, i) => {
        const fall = (time * flake.speed + flake.phase) % sheetY;
        dummy.position.set(
          flake.x + Math.sin(time * 0.9 + flake.phase) * 0.18,
          sheetY - fall,
          flake.z + Math.cos(time * 0.7 + flake.phase) * 0.18,
        );
        dummy.rotation.set(time * flake.spin + flake.phase, flake.phase, time * 0.6);
        dummy.updateMatrix();
        confetti.setMatrixAt(i, dummy.matrix);
      });
      confetti.instanceMatrix.needsUpdate = true;
    },
  };
}

function fog() {
  const group = new THREE.Group();
  const geometry = new THREE.PlaneGeometry(7.6, 5.4).rotateX(-Math.PI / 2);
  const vellum = flat('#ffffff', {
    transparent: true, opacity: 0.44, depthWrite: false, side: THREE.DoubleSide,
  });
  const sheets = [
    [0.6, 0.1, 0.6, 4.3], [1.0, -0.16, 1.3, 3.5], [1.45, 0.24, 0.3, 4.8], [1.95, -0.06, 1.1, 3.1],
  ].map(([y, turn, x, z], i) => {
    const sheet = new THREE.Mesh(geometry, vellum);
    sheet.add(edges(geometry, PALETTE.pencil));
    sheet.position.set(x, y, z);
    sheet.rotation.y = turn;
    sheet.renderOrder = 2 + i;
    group.add(sheet);
    return { sheet, x, z };
  });
  return {
    group,
    update(time) {
      sheets.forEach(({ sheet, x, z }, i) => {
        sheet.position.x = x + Math.sin(time * 0.35 + i * 1.7) * 0.45;
        sheet.position.z = z + Math.cos(time * 0.28 + i * 2.3) * 0.3;
      });
    },
  };
}

function wind({ scale, random }) {
  const group = new THREE.Group();
  const page = canvasTexture(128, 96, (ctx, w, h) => {
    ctx.fillStyle = PALETTE.sheet;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = PALETTE.ink;
    ctx.lineWidth = 4;
    ctx.strokeRect(2, 2, w - 4, h - 4);
    ctx.fillStyle = PALETTE.pencil;
    for (let y = 22; y < h - 14; y += 14) ctx.fillRect(14, y, w - 28 - ((y * 7) % 40), 3);
  });
  const count = 18;
  const span = WORLD.twinGap + 12;
  const pages = new THREE.InstancedMesh(
    new THREE.PlaneGeometry(0.95, 0.7),
    flat('#ffffff', { map: page, side: THREE.DoubleSide }),
    count,
  );
  pages.frustumCulled = false;
  const loose = Array.from({ length: count }, () => ({
    y: 0.6 + random() * (scale.top + 1),
    z: -1.5 + random() * 8,
    speed: 2.2 + random() * 2.4,
    phase: random() * span,
    spin: 1.5 + random() * 3,
  }));
  group.add(pages);
  return {
    group,
    update(time) {
      loose.forEach((sheet, i) => {
        const run = (time * sheet.speed + sheet.phase) % span;
        dummy.position.set(-WORLD.twinGap - 4 + run, sheet.y + Math.sin(time * 1.3 + sheet.phase) * 0.35, sheet.z);
        dummy.rotation.set(time * sheet.spin + sheet.phase, sheet.phase, time * sheet.spin * 0.4);
        dummy.updateMatrix();
        pages.setMatrixAt(i, dummy.matrix);
      });
      pages.instanceMatrix.needsUpdate = true;
    },
  };
}

/** The pooled reading: the scribble sheds the confetti. */
function pooled(context) {
  const parts = [thunderstorm({ ...context, strikes: false }), snow({ ...context, punched: false })];
  const group = new THREE.Group();
  group.add(...parts.map((part) => part.group));
  return { group, update: (...args) => parts.forEach((part) => part.update(...args)) };
}

const PROPS = { thunderstorm, snow_ice: snow, low_visibility: fog, strong_wind: wind, pooled };

/** One line of deadpan caption per kind of weather, shown on its sheet. */
export const CAPTIONS = {
  thunderstorm: 'Weather drawn as an angry pencil scribble.',
  snow_ice: 'Weather supplied by a hole punch.',
  low_visibility: 'Weather drawn on tracing paper.',
  strong_wind: 'Weather blowing the drawings off the desk.',
};

/** Returns `{ group, update(time, still, shift) }`, or null for a kind with no prop. */
export function makeWeather(key, context) {
  return PROPS[key] ? PROPS[key](context) : null;
}
