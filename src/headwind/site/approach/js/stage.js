// The studio: renderer, light, the photoreal assets and the set they are dressed on.
// Units are metres. assets/README.md documents every node and material used here.
import {
  BackSide, BasicShadowMap, CanvasTexture, Color, CylinderGeometry, DirectionalLight, DoubleSide, EquirectangularReflectionMapping, EXRLoader, GLSL3,
  GLTFLoader, Group, Mesh, MeshBasicMaterial, MeshoptDecoder, MeshPhysicalMaterial, MeshStandardMaterial, NoToneMapping, PerspectiveCamera, PlaneGeometry, PMREMGenerator,
  RawShaderMaterial, RepeatWrapping, Scene, ShaderChunk, SphereGeometry, SpotLight, SRGBColorSpace, Vector2, Vector3, Vector4,
  WebGLRenderer,
} from '../vendor/three.bundle.js';
import { makeBottle } from './bottle.js';
import { SET } from './encoding.js';
import { Film } from './post.js';
import { COOKIE, dressMaterial, dressOak, patchLights, setBake } from './surfaces.js';

// `taps` is how densely the bokeh is sampled, `occlusion` and `steps` how many looks the
// shade in the corners and the mist get. The film averages the rest over frames.
export const TIERS = {
  fine: { name: 'fine', scale: 1.3, bokeh: true, shadow: 2048, taps: 170, occlusion: 14, steps: 30 }, // only for screens of one pixel per point
  full: { name: 'full', scale: 1, bokeh: true, shadow: 2048, taps: 170, occlusion: 14, steps: 30 },
  medium: { name: 'medium', scale: 1, bokeh: true, shadow: 1024, taps: 56, occlusion: 7, steps: 20 }, // the same sharpness, cheaper light
  lean: { name: 'lean', scale: 0.8, bokeh: true, shadow: 1024, taps: 44, occlusion: 6, steps: 16 },
  light: { name: 'light', scale: 0.75, bokeh: false, shadow: 1024, taps: 56, occlusion: 7, steps: 20 },
};

/** Size of a picture element at one metre, for the least width of the ink. */
export const PIXEL = { value: 0.0004 };
const SHADOW = { near: 0.3, far: 1.7 };
const DESK_DEPTH = 3.2; // the desk of the model reaches this many times further towards the reader
const SUN = new Vector3(-0.72, 0.56, -0.31).normalize();
const ROOM_SEEN_FROM = new Vector3(0.44, 0.10, 0.97); // the lens of the opening view, where the room looks as Cycles has it
const LAMP = new Vector3(0.112, 0.200, 0.072); // low over the sheet, to the right of the coil
const SUN_SPREAD = 0.024; // tangent of the half angle of the window as a light source

// Shadows whose edge widens with the distance to whatever casts them, as window light
// does. Every tap that finds a caster asks one thing: does this caster stand inside the
// cone from the shaded point to the light, and how much of the cone does it cover? That
// way a thread of ink keeps its shadow at any height. `shadowRadius` carries the spread
// in shadow-map widths per unit of depth; a negative value asks for a fixed kernel of
// that many texels (the desk lamp). The whole part of `shadowIntensity` counts frames, so
// the pattern moves and the film can average it. The sun also carries the pattern of the
// window (js/surfaces.js), and a light that is off (an intensity of 0) costs nothing.
const SOFT_SHADOW = /* glsl */`
${COOKIE}
float getShadow(sampler2D shadowMap, vec2 shadowMapSize, float shadowIntensity, float shadowBias, float shadowRadius, vec4 shadowCoord) {
  if (shadowIntensity < 0.5) return 1.0;
  vec3 c = shadowCoord.xyz / shadowCoord.w;
  vec3 cx = dFdx(c), cy = dFdy(c);
  float light = shadowRadius < 0.0 ? 1.0 : windowPattern((c.xy - 0.5) * (${(SUN_SPREAD * (SHADOW.far - SHADOW.near)).toFixed(5)} / shadowRadius));
  if (c.x < 0.0 || c.x > 1.0 || c.y < 0.0 || c.y > 1.0 || c.z > 1.0) return light;
  float det = cx.x * cy.y - cx.y * cy.x;
  vec2 slope = abs(det) < 1e-14 ? vec2(0.0) : vec2(cy.y * cx.z - cx.y * cy.z, cx.x * cy.z - cy.x * cx.z) / det;
  slope = clamp(slope, vec2(-1.6), vec2(1.6)); // depth change per map width along the receiver
  vec2 pixel = gl_FragCoord.xy + 5.588238 * floor(shadowIntensity);
  float noise = fract(52.9829189 * fract(dot(pixel, vec2(0.06711056, 0.00583715))));
  float phi = noise * 6.2831853, texel = 1.0 / shadowMapSize.x, dark = 0.0;
  if (shadowRadius < 0.0) {
    for (int i = 0; i < SHADOW_TAPS / 2; i++) {
      float a = phi + float(i) * 2.39996;
      vec2 o = vec2(cos(a), sin(a)) * sqrt((float(i) + 0.5) / float(SHADOW_TAPS / 2)) * -shadowRadius * texel;
      dark += step(textureLod(shadowMap, c.xy + o, 0.0).r, c.z + dot(o, slope) + shadowBias);
    }
    return 1.0 - dark / float(SHADOW_TAPS / 2);
  }
  int taps = shadowMapSize.x < 1500.0 ? 13 : SHADOW_TAPS; // the lighter tiers have a small map and take fewer looks
  // Taps are dense in the middle and sparse outside; each stands for the ring it covers.
  float widest = max(shadowRadius * SHADOW_REACH, 3.0 * texel), jitter = fract(noise * 7.31 + 0.5), inner = 0.0;
  for (int i = 0; i < SHADOW_TAPS; i++) {
    if (i >= taps) break;
    float edge = (float(i) + 1.0) / float(taps); edge = widest * edge * sqrt(edge);
    float r = mix(inner, edge, jitter), a = phi + float(i) * 2.39996;
    vec2 o = vec2(cos(a), sin(a)) * r;
    float gap = c.z + dot(o, slope) + shadowBias - textureLod(shadowMap, c.xy + o, 0.0).r;
    if (gap > 0.0) {
      float cone = max(shadowRadius * gap, 1.1 * texel);
      dark += clamp((cone * cone - inner * inner) / (edge * edge - inner * inner), 0.0, 1.0) * (edge * edge - inner * inner) / (cone * cone);
    }
    inner = edge;
  }
  return light * (1.0 - clamp(dark, 0.0, 1.0));
}`;

function patchShadows() {
  const chunk = ShaderChunk.shadowmap_pars_fragment;
  if (chunk.includes('SHADOW_REACH')) return;
  const from = chunk.search(/#else\s+float getShadow\( sampler2D shadowMap/);
  const to = from + chunk.slice(from).search(/#endif\s+#if NUM_SUN_LIGHT_SHADOWS > 0/);
  if (from < 0 || to <= from) throw new Error('three.js changed its shadow chunk');
  ShaderChunk.shadowmap_pars_fragment = `#ifndef SHADOW_TAPS\n#define SHADOW_TAPS 26\n#define SHADOW_REACH 0.22\n#endif\n${chunk.slice(0, from)}#else\n${SOFT_SHADOW}\n${chunk.slice(to)}`;
}

const url = (name) => new URL(`../assets/${name}`, import.meta.url).href;

async function picture(name) {
  let image;
  for (let tries = 2; ; tries--) { // a decoder short of memory, or a dropped connection, gets a second chance
    image = new Image();
    image.src = url(name);
    try { await image.decode(); break; } catch (error) {
      if (!tries) throw error;
      await new Promise((done) => setTimeout(done, 250));
    }
  }
  const map = new CanvasTexture(image);
  map.anisotropy = 4;
  return map;
}

/**
 * Loads the named glb files and the light that Cycles baked for this set (blender/bake.py):
 * what an object sees around it, what falls on the sheet and on the desk, and the room behind.
 * `bake.json` says how each file is to be read. `small` takes the sheet and the surroundings at
 * half size, for the landing page. `onPart(k, n)` is told about every file that arrives.
 */
export async function loadAssets(names, { small = false, onPart = () => {} } = {}) {
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  const bake = await (await fetch(url('bake.json'))).json();
  const maps = ['paper_sun', 'paper_sky', 'desk_sun', 'desk_sky', 'backdrop'];
  let [arrived, awaited] = [0, 0];
  const part = (promise) => { awaited += 1; return promise.then((file) => { onPart(arrived += 1, awaited); return file; }); };
  const [environment, pictures, ...files] = await Promise.all([
    part(new EXRLoader().loadAsync(url(small ? bake.probe_small.file : bake.probe.file))),
    Promise.all(maps.map((key) => part(picture(bake[key].file)))),
    ...names.map((name) => part(name === 'oak' ? picture('oak.webp') : loader.loadAsync(url(`${small && name === 'paper' ? 'paper_small' : name}.glb`)))),
  ]);
  environment.mapping = EquirectangularReflectionMapping;
  const light = {};
  for (const [k, name] of ['paper', 'desk'].entries()) {
    const [sun, sky] = [bake[`${name}_sun`], bake[`${name}_sky`]];
    light[name] = {
      tBakeSun: { value: pictures[k * 2] }, tBakeSky: { value: pictures[k * 2 + 1] },
      bakeBox: { value: new Vector4(...sun.box) }, bakePeak: { value: new Vector2(sun.peak, sky.peak) }, skyMean: sky.mean,
    };
  }
  return {
    environment, light, backdrop: { ...bake.backdrop, map: pictures[4] },
    ...Object.fromEntries(names.map((name, i) => [name, files[i].scene || files[i]])),
  };
}

// The room behind the set: a cut of the panorama, eight bits on a logarithmic scale. It is
// drawn at any distance, so the lens blurs it as it blurs the far end of the desk. Where
// the film has no bokeh (the light tier) this shader spreads it over the same disc itself.
const ROOM = {
  vertex: /* glsl */`
precision highp float;
in vec3 position; uniform mat4 viewMatrix, projectionMatrix; out vec3 vDir;
void main() {
  vDir = position;
  gl_Position = projectionMatrix * vec4(mat3(viewMatrix) * position, 1.0);
  gl_Position.z = gl_Position.w * 0.99999;
}`,
  fragment: /* glsl */`
precision highp float;
precision highp sampler2D;
in vec3 vDir; out vec4 color;
uniform sampler2D tRoom; uniform vec4 span; uniform vec2 range; uniform float gain, blur, seed; uniform vec3 eye;
// The panorama was taken from one point. A lens that stands elsewhere sees what is near move
// against what is far: the plants on the sill and the curtain stand nearer than the window. The window is a flat wall, so its bars stay straight from anywhere.
vec2 place(vec3 d) { return (vec2(atan(d.x, -d.z), asin(d.y)) - span.xy) * span.zw; }
const vec3 WALL = vec3(-0.410, 0.0, -0.912); // the window wall is flat and square to the lens of the opening view
vec2 seen(vec3 d, float far) { return place(normalize(eye + d * (far - dot(eye, WALL)) / max(dot(d, WALL), 0.06))); }
float plants(vec2 at) { vec2 p = (at - vec2(0.745, 0.60)) / vec2(0.155, 0.36); return smoothstep(1.0, 0.1, max(abs(p.x), abs(p.y))); }
vec3 room(vec2 at, float level) {
  vec3 c = range.x * exp2(textureLod(tRoom, at, level).rgb * range.y);
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  // Blurred at this size a dark glazing bar takes in more of the sky beside it than it does in
  // Cycles, so the darkest things start a little darker; and a hole in the branches a little brighter.
  return c * mix(0.45, 1.0, smoothstep(0.02, 0.13, l)) * (1.0 + 0.5 * smoothstep(1.6, 5.0, l));
}
void main() {
  vec3 d = normalize(vDir);
  vec2 at = seen(d, 3.4);
  at = seen(d, mix(3.4, 2.5, plants(seen(d, 2.5))));
  vec3 sum = room(at, 0.0);
  if (blur > 0.0) {
    vec2 pixel = gl_FragCoord.xy + 5.588238 * seed;
    float turn = 6.2831853 * fract(52.9829189 * fract(dot(pixel, vec2(0.06711056, 0.00583715))));
    float level = log2(1.0 + blur * span.z * float(textureSize(tRoom, 0).x) * 0.35);
    sum = vec3(0.0);
    for (int i = 0; i < 12; i++) {
      float a = turn + float(i) * 2.39996;
      sum += room(at + vec2(cos(a), sin(a)) * sqrt((float(i) + 0.5) / 12.0) * blur * span.zw, level);
    }
    sum /= 12.0;
  }
  color = vec4(sum * gain, 1.0);
}`,
};

/** For a thing whose sun shadow is baked: it stays out of the shadow map of the sun, the one light with parallel rays. */
const lampShadowOnly = () => new RawShaderMaterial({
  vertexShader: /* glsl */`
precision highp float;
attribute vec3 position; uniform mat4 modelViewMatrix, projectionMatrix;
void main() { gl_Position = projectionMatrix[3][3] > 0.5 ? vec4(2.0, 2.0, 2.0, 1.0) : projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
  fragmentShader: 'void main() { gl_FragColor = vec4(1.0); }',
});

/** Deterministic random numbers, so two visits and two screenshots match. */
export function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** The oak of desk.glb as one flat plane, for the hero, which leaves the model out of its download. */
function plainDesk(map) {
  map.colorSpace = SRGBColorSpace;
  map.wrapS = map.wrapT = RepeatWrapping;
  map.anisotropy = 8;
  const desk = new Mesh(new PlaneGeometry(1.7, 1.01), new MeshStandardMaterial({ map, roughness: 0.5 }));
  desk.geometry.rotateX(-Math.PI / 2);
  dressOak(desk.material);
  desk.position.set(-0.03, 0, 0);
  return desk;
}

/** Everything both pages share: renderer, film, light rig, desk, paper. */
export class Stage {
  constructor(canvas, tier, { keep = false } = {}) {
    patchShadows();
    patchLights();
    this.renderer = new WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'high-performance', stencil: false, preserveDrawingBuffer: keep });
    this.renderer.toneMapping = NoToneMapping; // the film develops the picture
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = BasicShadowMap; // raw depth, filtered by SOFT_SHADOW
    this.renderer.autoClear = true;
    this.scene = new Scene();
    this.camera = new PerspectiveCamera(20, 1, 0.03, 40);
    this.film = new Film(this.renderer, tier);
    this.tier = tier;

    // The one light of the page that is not baked: the sun, from where the sun of the bake stands.
    this.sun = new DirectionalLight(0xffe6c7, 6);
    this.sun.castShadow = true;
    this.sun.shadow.bias = -0.0006;
    this.sun.shadow.normalBias = 0.0003;
    this.sun.shadow.camera.near = SHADOW.near;
    this.sun.shadow.camera.far = SHADOW.far;
    this.sun.target.position.set(0.023, 0.016, -0.023);
    this.sun.position.copy(SUN).add(this.sun.target.position);
    this.aimSun();
    this.scene.add(this.sun, this.sun.target);
    this.setTier(tier);
  }

  /**
   * Fits the sun's shadow map to a square of `width` metres. Seen from the sun, both
   * rulers, their coils, the props and the lifted corner of the sheet fit in half a metre.
   * There a texel is 0.24 mm, an eighth of the thread of ink.
   */
  aimSun(width = 0.5) {
    const { sun } = this;
    if (this.sunWidth === width) return;
    this.sunWidth = width;
    const box = sun.shadow.camera;
    Object.assign(box, { left: -width / 2, right: width / 2, top: width / 2, bottom: -width / 2 });
    box.updateProjectionMatrix();
    sun.shadow.radius = (SUN_SPREAD * (SHADOW.far - SHADOW.near)) / width;
  }

  setTier(tier) {
    this.tier = tier;
    this.film.tier = tier;
    this.sun.shadow.mapSize.set(tier.shadow, tier.shadow);
    if (this.sun.shadow.map) {
      this.sun.shadow.map.dispose();
      this.sun.shadow.map = null;
    }
  }

  dress(assets) {
    this.assets = assets;
    const { scene, renderer } = this;
    setBake(assets.light);
    // What a thing on this desk sees around it, as Cycles rendered it from the middle of the
    // set: the room, the white card, the sunlit sheet below. It lights whatever moves.
    const pmrem = new PMREMGenerator(renderer);
    this.reflections = pmrem.fromEquirectangular(assets.environment);
    pmrem.dispose();
    scene.environment = this.reflections.texture;
    const { map, yaw, pitch, range } = assets.backdrop;
    const rad = Math.PI / 180;
    this.room = new Mesh(new SphereGeometry(1, 24, 12), new RawShaderMaterial({
      glslVersion: GLSL3, vertexShader: ROOM.vertex, fragmentShader: ROOM.fragment, side: BackSide, depthWrite: false,
      uniforms: {
        tRoom: { value: map }, gain: { value: 1 }, blur: { value: 0 }, seed: { value: 0 }, eye: { value: new Vector3() },
        span: { value: new Vector4(yaw[0] * rad, pitch[0] * rad, 1 / ((yaw[1] - yaw[0]) * rad), 1 / ((pitch[1] - pitch[0]) * rad)) },
        range: { value: new Vector2(range[0], Math.log2(range[1] / range[0])) },
      },
    }));
    this.room.frustumCulled = false;
    this.room.renderOrder = 1; // after the set, so that nothing is computed behind it
    scene.add(this.room);

    this.desk = assets.desk || plainDesk(assets.oak);
    // Deeper than the model, towards the reader, so that no view looks over its front edge.
    this.desk.scale.z = DESK_DEPTH;
    this.desk.position.z += 0.505 * DESK_DEPTH - 0.526;
    this.paper = assets.paper;
    scene.add(this.desk, this.paper);
    const anisotropy = Math.min(16, renderer.capabilities.getMaxAnisotropy());
    for (const [name, asset] of Object.entries(assets)) {
      if (!asset.traverse) continue; // the panorama and the oak
      asset.traverse((node) => {
        if (!node.isMesh) return;
        node.castShadow = true;
        node.receiveShadow = true;
        node.material = dressMaterial(node.material);
        for (const map of [node.material.map, node.material.normalMap, node.material.roughnessMap]) if (map) map.anisotropy = asset === assets.desk ? 4 : anisotropy; // the desk is never in focus
      });
    }
    this.desk.traverse((node) => { node.receiveShadow = true; node.castShadow = false; });
    this.paper.traverse((node) => { if (node.isMesh) { this.sheet = node; node.material.side = DoubleSide; } });
    if (assets.props) this.bottle = this.layProps(assets.props);
  }

  /**
   * The things that lie about on the desk, where SET.props has them. Their shadows in the
   * sun are part of the baked light, so they only throw one in the light of the lamp.
   */
  layProps(props) {
    const lampOnly = lampShadowOnly();
    const put = (name, [x, z, turn]) => {
      const prop = props.getObjectByName(name);
      prop.position.set(x, SET.paper, z);
      prop.rotation.y = (turn * Math.PI) / 180;
      this.scene.add(prop);
    };
    const bottle = makeBottle(props.getObjectByName('InkBottle'), this.assets.light.paper.skyMean);
    for (const [name, place] of Object.entries(SET.props)) put(name, place);
    const crumbs = [];
    props.traverse((node) => {
      if (/^Crumb_\d$/.test(node.name)) crumbs.push(node);
      if (node.isMesh) node.customDepthMaterial = lampOnly;
    });
    const random = rng(4); // blender/render.py draws the same numbers for the bake
    const bell = () => (random() + random() + random() + random()) / 2 - 1;
    for (let i = 0; i < 40; i++) {
      const crumb = crumbs[i % crumbs.length].clone();
      crumb.position.set(SET.crumbs[0] + bell() * 0.075, SET.paper, SET.crumbs[1] + bell() * 0.030);
      crumb.rotation.y = random() * 6.3;
      crumb.scale.set(0.2 + random() * 0.5, 0.2 + random() * 0.35, 0.25 + random() * 0.4);
      this.scene.add(crumb);
    }
    return bottle;
  }

  /**
   * A desk lamp and the light of the spark, only on the page. Both stay in the scene all the
   * time, at zero, because three.js compiles every shader again when the number of lights
   * changes. A light at zero draws no shadow map either.
   */
  addLamp() {
    const lamp = new SpotLight(0xffd3a0, 0, 0, 1.0, 0.55, 2);
    lamp.position.copy(LAMP);
    lamp.target.position.set(-0.01, 0.03, 0.015);
    lamp.shadow.mapSize.set(1024, 1024);
    lamp.shadow.radius = -3.4;
    lamp.shadow.bias = -0.0012;
    lamp.shadow.normalBias = 0.0013;
    Object.assign(lamp.shadow.camera, { near: 0.05, far: 1.2 });
    // The discharge: a bare point of light a few centimetres from the wing, with hard shadows.
    const spark = new SpotLight(0xb4ccff, 0, 0, 1.38, 0.8, 2);
    spark.shadow.mapSize.set(1024, 1024);
    spark.shadow.radius = -1.2;
    spark.shadow.bias = -0.004;
    spark.shadow.normalBias = 0.0008;
    Object.assign(spark.shadow.camera, { near: 0.006, far: 0.9 });
    for (const light of [lamp, spark]) {
      light.castShadow = true;
      light.shadow.autoUpdate = false;
      light.shadow.needsUpdate = true;
      this.scene.add(light, light.target);
    }
    Object.assign(this, { lamp, spark, lampHead: this.makeLampHead(lamp) });
  }

  /** The head of the desk lamp: a spun shade on a jointed arm that leaves the picture. */
  makeLampHead(lamp) {
    const enamel = new MeshPhysicalMaterial({ color: new Color(0.055, 0.105, 0.085), roughness: 0.38, clearcoat: 1, clearcoatRoughness: 0.12, side: DoubleSide });
    const steel = new MeshStandardMaterial({ color: new Color(0.60, 0.59, 0.57), metalness: 1, roughness: 0.26 });
    this.lampGlow = [[30, 21, 12.5], [150, 112, 72], [7, 4.6, 2.5]].map((rgb) => Object.assign(new MeshBasicMaterial({ color: 0x000000 }), { full: new Color(...rgb) }));
    const [inside, bulb, lip] = this.lampGlow;
    inside.side = BackSide;
    const head = new Group();
    const add = (geometry, material, z) => { // everything is turned about the axis of the light, +z
      const mesh = new Mesh(geometry.rotateX(Math.PI / 2), material);
      mesh.position.z = z;
      mesh.receiveShadow = false;
      head.add(mesh);
      return mesh;
    };
    add(new CylinderGeometry(0.040, 0.019, 0.040, 64, 1, true), enamel, 0.006);
    add(new CylinderGeometry(0.0393, 0.0183, 0.040, 64, 1, true), inside, 0.006);
    add(new CylinderGeometry(0.0408, 0.0405, 0.0016, 64, 1, true), enamel, 0.0258); // the rolled rim, and the lit lip inside it
    add(new CylinderGeometry(0.0404, 0.0407, 0.0005, 64, 1, true), lip, 0.0269);
    add(new CylinderGeometry(0.019, 0.013, 0.012, 48), enamel, -0.020);
    add(new CylinderGeometry(0.011, 0.011, 0.018, 32), steel, -0.034);
    add(new SphereGeometry(0.012, 24, 16), bulb, 0.0);
    head.position.copy(lamp.position);
    head.lookAt(lamp.target.position);
    const arm = new Mesh(new CylinderGeometry(0.0032, 0.0032, 0.5, 20), steel);
    const joint = new Mesh(new CylinderGeometry(0.0062, 0.0062, 0.013, 28).rotateX(Math.PI / 2), steel);
    const group = new Group();
    joint.position.set(0, 0, -0.038).applyQuaternion(head.quaternion).add(head.position);
    arm.rotation.z = -0.62;
    arm.position.copy(joint.position).add(new Vector3(0.25 * Math.sin(0.62), 0.25 * Math.cos(0.62), 0));
    group.add(head, arm, joint);
    group.visible = false;
    this.scene.add(group);
    return group;
  }

  /** Light for this frame. `mood` comes from the weather, see js/weather.js. */
  light(mood) {
    this.sun.intensity = mood.sun;
    this.sun.color.copy(mood.sunTint);
    this.scene.environmentIntensity = mood.sky;
    this.room.material.uniforms.gain.value = mood.sky * (mood.window || 1);
    this.film.look.exposure = mood.exposure;
    if (!this.lamp) return;
    this.lamp.intensity = 0.36 * mood.lamp;
    this.lampHead.visible = mood.lampDown > 0.01;
    this.lampHead.position.y = 0.30 * (1 - mood.lampDown); // somebody pulls it down over the sheet
    for (const glow of this.lampGlow) glow.color.copy(glow.full).multiplyScalar(mood.lamp);
  }

  resize(width, height) {
    this.view = { width, height };
    // The ratio is capped at 1.5, or at 2 where the page is so small that this still is no
    // more than 1.6 million pixels (a phone). The lighter tiers draw a part of that.
    const most = Math.min(2, Math.max(1.5, Math.sqrt(1.6e6 / (width * height))));
    const screen = window.devicePixelRatio || 1;
    const dpr = Math.min(Math.min(screen, most) * this.tier.scale, most);
    this.film.look.sharpen = 0.24 - 0.23 * Math.min(0.5, Math.max(0, screen / dpr - 1)); // drawn small and shown large, every ring would show
    this.renderer.setPixelRatio(dpr);
    this.renderer.setSize(width, height, false);
    this.pixels = Math.round(height * dpr);
    this.film.setSize(Math.round(width * dpr), Math.round(height * dpr));
  }

  /**
   * Compiles whatever is visible now, and the film with `film`, away from the main thread. The
   * programs depend on where they draw to, so the target of the film is set while they are named.
   */
  async warm(film = false) {
    const list = film ? this.film.quads() : [];
    this.scene.traverseVisible((node) => { if (node.isMesh) list.push(node); });
    const visit = (each) => list.forEach(each);
    this.renderer.setRenderTarget(this.film.scene);
    const done = this.renderer.compileAsync({ traverse: visit, traverseVisible: visit }, this.camera, this.scene);
    this.renderer.setRenderTarget(null);
    await done;
  }

  render(lens) {
    this.scene.updateMatrixWorld();
    PIXEL.value = (2 * Math.tan((this.camera.fov * Math.PI) / 360)) / this.pixels;
    const tick = 1 + (this.film.frame % 64); // see SOFT_SHADOW
    this.sun.shadow.intensity = tick;
    for (const light of [this.lamp, this.spark]) {
      if (!light) continue;
      const on = light.intensity > 0;
      light.shadow.intensity = on ? tick : 0;
      if (on) light.shadow.needsUpdate = true;
    }
    this.film.look.glow = this.spark?.intensity > 0 ? 0.05 : 0.22; // the flash lights the print, it does not fog it
    const room = this.room.material.uniforms;
    room.seed.value = tick;
    room.eye.value.copy(this.camera.position).sub(ROOM_SEEN_FROM);
    room.blur.value = this.tier.bokeh ? 0 : lens.room / lens.focus / 2; // radians, see ROOM
    if (this.bottle) this.bottle.light(this);
    this.film.render(this.scene, this.camera, { ...lens, sun: this.sun });
  }

  dispose() {
    this.scene.traverse((node) => {
      if (node.geometry) node.geometry.dispose();
      for (const material of [node.material].flat()) {
        if (!material) continue;
        for (const value of Object.values(material)) if (value && value.isTexture) value.dispose();
        material.dispose();
      }
      if (node.isLight && node.shadow) node.dispose();
    });
    if (this.reflections) this.reflections.dispose();
    if (this.assets) {
      const { environment, backdrop, light } = this.assets;
      for (const map of [environment, backdrop.map, ...Object.values(light).flatMap((l) => [l.tBakeSun.value, l.tBakeSky.value])]) map.dispose();
    }
    this.film.dispose();
    this.renderer.dispose();
  }
}
