// The ink bottle. Real transmission in three.js draws the whole scene again and still looks
// frosted, so this glass follows its own rays: into the wall, on to the ink or out through
// the far side, and from there to the paper or the room. The bottle is taken for a solid
// block of glass with a block of ink in it, which is close to what the model is.
import { Box3, Matrix4, MeshPhysicalMaterial, Vector3 } from '../vendor/three.bundle.js';
import { labelBottle } from './surfaces.js';

const GLASS = /* glsl */`
uniform vec3 blockLow, blockHigh, inkLow, inkHigh, sheet, sheetShade, sunAway;
uniform mat4 fromBottle;
varying vec3 vInside, vWall, vEye;

/** Distance along a ray to a box from inside (far side) or outside (near side), and the face. */
vec2 slab(vec3 p, vec3 d, vec3 low, vec3 high, out vec3 nearFace, out vec3 farFace) {
  vec3 a = (low - p) / d, b = (high - p) / d, lo = min(a, b), hi = max(a, b);
  float t0 = max(lo.x, max(lo.y, lo.z)), t1 = min(hi.x, min(hi.y, hi.z));
  nearFace = -sign(d) * step(vec3(t0), lo);
  farFace = sign(d) * step(hi, vec3(t1));
  return vec2(t0, t1);
}
vec3 room(vec3 d) { return textureLod(envMap, envMapRotation * normalize(mat3(fromBottle) * d), 0.0).rgb * envMapIntensity; }
vec3 outside(vec3 p, vec3 d) {
  vec3 seen = room(d);
  if (d.y > -0.01) return seen;
  vec2 q = (p + d * (-p.y / d.y)).xz;
  float along = dot(q, sunAway.xz), across = abs(dot(q, vec2(-sunAway.z, sunAway.x)));
  float shade = smoothstep(0.031, 0.026, across) * smoothstep(-0.012, 0.0, along) * smoothstep(0.085, 0.075, along);
  return mix(sheet, sheetShade, shade);
}
vec3 throughGlass(vec3 p, vec3 v, vec3 n) {
  vec3 near = vec3(0.0), far = vec3(0.0), seen = vec3(0.0);
  vec3 d = refract(v, n, 1.0 / 1.5) + vec3(1e-5);
  vec2 ink = slab(p, d, inkLow, inkHigh, near, far);
  if (ink.y > max(ink.x, 0.0)) {
    seen = vec3(0.0012, 0.0028, 0.0085);
    if (near.y > 0.5) {
      vec3 up = reflect(d, vec3(0.0, 1.0, 0.0)); // the surface of the ink is a mirror of the far wall
      vec3 q = p + d * ink.x;
      vec2 wall = slab(q, up, blockLow, blockHigh, near, far);
      seen += (0.05 + 0.55 * pow(1.0 - up.y, 4.0)) * outside(q + up * wall.y, up) * vec3(0.30, 0.33, 0.36);
    }
  } else {
    vec2 block = slab(p, d, blockLow, blockHigh, near, far);
    vec3 q = p + d * max(block.y, 0.0), o = refract(d, -far, 1.5);
    if (far.y < -0.5) seen = sheetShade * 0.75; // out through the foot, on to the paper under it
    else if (dot(o, o) > 0.01) seen = outside(q, o) * vec3(0.55, 0.60, 0.59); // two walls of thick glass
    else { // caught inside: one bounce, then out
      d = reflect(d, -far) + vec3(1e-5);
      ink = slab(q, d, inkLow, inkHigh, near, far);
      if (ink.y > max(ink.x, 0.0)) seen = vec3(0.003, 0.005, 0.012);
      else {
        block = slab(q - d * 1e-4, d, blockLow, blockHigh, near, far);
        o = refract(d, -far, 1.5);
        if (far.y < -0.5) seen = sheetShade * 0.5;
        else if (dot(o, o) < 0.01) seen = room(d) * 0.12;
        else seen = outside(q + d * max(block.y, 0.0), o) * vec3(0.72, 0.80, 0.78);
      }
    }
  }
  return seen;
}`;

/** Dresses the bottle of props.glb. `skyLight` is what the room gives the sheet. Call `light(stage)` before a frame. */
export function makeBottle(node, skyLight) {
  const parts = {};
  node.traverse((part) => { if (part.isMesh) parts[part.material.name] = part; });
  node.updateMatrixWorld(true);
  const box = (name) => new Box3().setFromObject(parts[name]);
  const glass = parts.Bottle_Glass;
  const block = box('Bottle_Glass');
  const ink = box('Bottle_Ink');
  const wall = 0.0016;
  const uniforms = {
    blockLow: { value: block.min }, blockHigh: { value: new Vector3(block.max.x, 0.031, block.max.z) },
    inkLow: { value: new Vector3(block.min.x + wall, block.min.y + 0.0026, block.min.z + wall) },
    inkHigh: { value: new Vector3(block.max.x - wall, Math.min(ink.max.y, 0.0225), block.max.z - wall) },
    sheet: { value: new Vector3() }, sheetShade: { value: new Vector3() }, sunAway: { value: new Vector3() },
    fromBottle: { value: new Matrix4() }, toBottle: { value: new Matrix4() },
  };
  // The shader draws what is inside.
  for (const name of ['Bottle_Ink', 'Bottle_InkSurface']) if (parts[name]) parts[name].visible = false;
  labelBottle(node, parts);
  const material = new MeshPhysicalMaterial({ color: 0x000000, roughness: 0.02, ior: 1.5 });
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nuniform mat4 toBottle; varying vec3 vInside, vWall, vEye;')
      .replace('#include <fog_vertex>', `mat4 toLocal = toBottle * modelMatrix;
        vInside = (toLocal * vec4(position, 1.0)).xyz;
        vWall = mat3(toBottle) * inverseTransformDirection(transformedNormal, viewMatrix);
        vEye = (toBottle * vec4(cameraPosition, 1.0)).xyz;`);
    shader.fragmentShader = shader.fragmentShader
      .replace('void main() {', `${GLASS}\nvoid main() {`)
      .replace('#include <opaque_fragment>', `
        vec3 into = normalize(vInside - vEye), wall = normalize(vWall);
        float facing = clamp(-dot(into, wall), 0.0, 1.0);
        outgoingLight += throughGlass(vInside, into, wall) * (0.96 - 0.96 * pow(1.0 - facing, 5.0));
        // What the block of the shader leaves out: the thick rounded shoulders and corners
        // gather the window into sharp streaks, and the foot carries a bright band.
        vec2 key = -normalize(sunAway.xz);
        float side = dot(normalize(wall.xz + vec2(1e-4)), key), high = vInside.y;
        float clear = smoothstep(inkHigh.y - 0.0004, inkHigh.y + 0.0004, high);
        float shoulder = smoothstep(0.10, 0.30, wall.y) * (1.0 - smoothstep(0.55, 0.85, wall.y));
        float corner = smoothstep(0.62, 0.97, 2.0 * abs(wall.x * wall.z)) * smoothstep(0.004, 0.007, high);
        float caught = shoulder * (smoothstep(0.55, 0.85, side) + 0.35 * smoothstep(0.70, 0.95, -side)) * 1.5 + corner * (0.10 + 0.75 * clear) * (0.35 + 0.65 * smoothstep(-0.2, 0.7, side));
        float foot = smoothstep(0.0004, 0.0010, high) * smoothstep(0.0036, 0.0024, high) * (0.75 + 0.25 * sin(vInside.x * 330.0 + vInside.z * 210.0));
        outgoingLight += sheet * vec3(0.92, 0.98, 1.0) * (caught + 0.55 * foot - 0.22 * clear * (1.0 - shoulder) * smoothstep(0.3, 1.0, sin(vInside.x * 190.0 + vInside.z * 160.0 + high * 500.0)));
        outgoingLight = max(outgoingLight, vec3(0.0));
        #include <opaque_fragment>`);
  };
  glass.material = material;
  glass.castShadow = true;
  const down = new Vector3();
  return {
    light(stage) {
      const { sun, scene } = stage;
      node.updateMatrixWorld();
      uniforms.fromBottle.value.copy(node.matrixWorld);
      uniforms.toBottle.value.copy(node.matrixWorld).invert();
      down.copy(sun.target.position).sub(sun.position).setY(0).transformDirection(uniforms.toBottle.value);
      uniforms.sunAway.value.copy(down);
      const albedo = [0.74, 0.71, 0.65];
      const sky = skyLight.map((k) => (k * scene.environmentIntensity) / Math.PI);
      const tint = [sun.color.r, sun.color.g, sun.color.b];
      uniforms.sheetShade.value.set(...albedo.map((k, i) => k * sky[i]));
      uniforms.sheet.value.set(...albedo.map((k, i) => k * (sky[i] + (sun.intensity * 0.58 * tint[i]) / Math.PI)));
    },
  };
}
