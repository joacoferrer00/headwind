// Shared drawing kit: palette (read from the CSS tokens), paper and ink materials,
// the hatched shadow, and two small geometry helpers.
import * as THREE from '../vendor/three.module.js';

// approach.css holds the tokens. A page that mounts only the hero does not load it,
// so the same values stand here as defaults. All or nothing: a host page that happens
// to define some of these names must not recolour half of the drawing.
const DEFAULTS = {
  '--desk': '#efe8da',
  '--sheet': '#faf6ec',
  '--ink': '#1b1a17',
  '--pencil': '#a59e90',
  '--grid': '#e6dfd0',
  '--air': '#1b4f8f',
  '--ground': '#8f5d0e',
  '--ground-wash': '#ecdcb4',
  '--descriptive': '#6b6760',
  '--serif': '"Iowan Old Style", "Palatino Linotype", Palatino, "Book Antiqua", Georgia, serif',
  '--sans': 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
};
const css = getComputedStyle(document.documentElement);
const styled = Object.keys(DEFAULTS).every((name) => css.getPropertyValue(name).trim());
const token = (name) => (styled ? css.getPropertyValue(name).trim() : DEFAULTS[name]);

export const PALETTE = {
  desk: token('--desk'),
  sheet: token('--sheet'),
  ink: token('--ink'),
  pencil: token('--pencil'),
  grid: token('--grid'),
  air: token('--air'), // blue: minutes in the air
  ground: token('--ground'), // ochre: minutes on the ground
  groundWash: token('--ground-wash'),
  descriptive: token('--descriptive'), // grey: classes outside the pooled estimate
};

export const FONT = {
  serif: token('--serif'),
  sans: token('--sans'),
};

// Light travels down, back and slightly right, so shadows fall behind the objects.
export const LIGHT_DIR = new THREE.Vector3(0.28, -1, -0.5).normalize();

/** Deterministic random numbers, so a reload draws the same sheet. */
export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const fill = (color, extra = {}) =>
  new THREE.MeshLambertMaterial({ color, ...extra });

export const flat = (color, extra = {}) =>
  new THREE.MeshBasicMaterial({ color, ...extra });

/** Ink outline: the same geometry pushed out along its normals, back faces only. */
function hullMaterial(color, thickness) {
  return new THREE.ShaderMaterial({
    uniforms: { color: { value: new THREE.Color(color) }, t: { value: thickness } },
    vertexShader: `
      uniform float t;
      void main() {
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position + normal * t, 1.0);
      }`,
    fragmentShader: `
      uniform vec3 color;
      void main() {
        gl_FragColor = vec4(color, 1.0);
        #include <colorspace_fragment>
      }`,
    side: THREE.BackSide,
  });
}

/** A mesh with a filled face and an ink outline. Hollow marks use a paper fill. */
export function outlined(geometry, fillColor, lineColor, thickness = 0.03) {
  const mesh = new THREE.Mesh(geometry, fill(fillColor));
  const hull = new THREE.Mesh(geometry, hullMaterial(lineColor, thickness));
  mesh.add(hull);
  return mesh;
}

export function edges(geometry, color, angle = 25) {
  return new THREE.LineSegments(
    new THREE.EdgesGeometry(geometry, angle),
    new THREE.LineBasicMaterial({ color }),
  );
}

/**
 * Shadows are drawn the way a draughtsman would: diagonal hatching, in screen
 * space. Each caster gets a copy flattened onto the sheet along the light direction.
 */
export class HatchShadows {
  constructor(dpr) {
    this.group = new THREE.Group();
    this.casters = [];
    this.material = new THREE.ShaderMaterial({
      uniforms: {
        color: { value: new THREE.Color(PALETTE.pencil) },
        dpr: { value: dpr },
      },
      vertexShader: `
        void main() {
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: `
        uniform vec3 color;
        uniform float dpr;
        void main() {
          if (mod(gl_FragCoord.x + gl_FragCoord.y, 5.0 * dpr) > 1.0 * dpr) discard;
          gl_FragColor = vec4(color, 1.0);
          #include <colorspace_fragment>
        }`,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    const l = LIGHT_DIR;
    // Projects any point onto y = 0.012 along the light direction.
    this.projection = new THREE.Matrix4().set(
      1, -l.x / l.y, 0, 0,
      0, 0, 0, 0.012,
      0, -l.z / l.y, 1, 0,
      0, 0, 0, 1,
    );
  }

  add(mesh) {
    const shadow = new THREE.Mesh(mesh.geometry, this.material);
    shadow.matrixAutoUpdate = false;
    shadow.frustumCulled = false;
    shadow.renderOrder = 1;
    this.group.add(shadow);
    this.casters.push([mesh, shadow]);
  }

  update() {
    for (const [mesh, shadow] of this.casters) {
      let visible = mesh.visible;
      for (let p = mesh.parent; visible && p; p = p.parent) visible = p.visible;
      shadow.visible = visible;
      if (!visible) continue;
      shadow.matrix.multiplyMatrices(this.projection, mesh.matrixWorld);
      shadow.matrixWorldNeedsUpdate = true;
    }
  }
}

/** An empty scene with the light and the hatched shadows of the drawing. */
export function makeScene(dpr) {
  const scene = new THREE.Scene();
  const shadows = new HatchShadows(dpr);
  const sun = new THREE.DirectionalLight('#ffffff', 1.25);
  sun.position.copy(LIGHT_DIR).multiplyScalar(-10);
  scene.add(new THREE.AmbientLight('#ffffff', 2.25), sun, shadows.group);
  return { scene, shadows };
}

/** Concatenates geometries into one (positions and normals only). */
export function merge(geometries) {
  const parts = geometries.map((g) => (g.index ? g.toNonIndexed() : g));
  const count = parts.reduce((n, g) => n + g.attributes.position.count, 0);
  const position = new Float32Array(count * 3);
  const normal = new Float32Array(count * 3);
  let offset = 0;
  for (const g of parts) {
    position.set(g.attributes.position.array, offset);
    normal.set(g.attributes.normal.array, offset);
    offset += g.attributes.position.count * 3;
  }
  const merged = new THREE.BufferGeometry();
  merged.setAttribute('position', new THREE.BufferAttribute(position, 3));
  merged.setAttribute('normal', new THREE.BufferAttribute(normal, 3));
  return merged;
}

/** A canvas texture drawn by `draw(ctx, width, height)`. */
export function canvasTexture(width, height, draw, anisotropy = 8) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  draw(canvas.getContext('2d'), width, height);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = anisotropy;
  return texture;
}
