// What the surfaces are made of, beyond the maps of the glb files: the light that Cycles
// baked for the sheet and the desk, the pattern of the window in the sunlight, and the wear
// that keeps a surface from looking like a model of one (smudges, pores, dust, a label).
import {
  CanvasTexture, Color, Mesh, MeshBasicMaterial, MeshPhysicalMaterial, MeshStandardMaterial, PlaneGeometry, RepeatWrapping, ShaderChunk, SRGBColorSpace,
} from '../vendor/three.bundle.js';

// The window as the sun throws it on the desk: two glazing bars, one crossbar and the
// foliage outside, all far enough away to have soft edges. `p` is in metres across the sun.
// The mist of js/post.js reads the same function, so its shafts line up with the light below.
export const COOKIE = /* glsl */`
float windowPattern(vec2 p) {
  p.x += p.y * 0.10;
  vec2 bars = vec2(min(abs(p.x + 0.168), abs(p.x - 0.236)), abs(p.y + 0.088));
  float glass = smoothstep(0.004, 0.026, bars.x) * smoothstep(0.003, 0.022, bars.y);
  vec2 q = p * 21.0 + 1.7 * vec2(sin(p.y * 37.0 + 1.0), sin(p.x * 31.0 + 2.0));
  float leaves = sin(q.x + 1.3 * sin(q.y * 0.9)) * sin(q.y * 1.3 + 0.8 * sin(q.x * 1.7)) + 0.35 * sin(q.x * 2.9 + q.y * 2.3);
  leaves = smoothstep(0.10, 0.85, leaves) * smoothstep(-0.02, 0.16, abs(p.x + 0.03) + max(0.0, -p.y) * 0.5);
  leaves *= smoothstep(0.035, 0.085, length((p - vec2(0.140, 0.035)) * vec2(1.0, 0.7))); // clear sun where the resting aircraft throws its shadow
  return mix(0.20, 1.0, glass) * (1.0 - 0.52 * leaves);
}`;

/**
 * Light from the lamplit sheet: strongest underneath and close to the paper. What the sunlit
 * sheet sends back up is in the baked surroundings (probe.exr), the lamp is not.
 */
const BOUNCE = /* glsl */`
#if NUM_SPOT_LIGHTS > 0
  vec3 deskPoint = cameraPosition + geometryPosition * mat3( viewMatrix );
  float under = 0.5 - 0.5 * inverseTransformDirection( geometryNormal, viewMatrix ).y;
  vec2 off = max( abs( deskPoint.xz + vec2( 0.033, -0.02 ) ) - vec2( 0.297, 0.21 ), 0.0 );
  vec2 pool = deskPoint.xz - vec2( 0.03, 0.05 ); // where the lamp of js/stage.js shines brightest
  irradiance += spotLights[ 0 ].color * 6.5 * vec3( 0.74, 0.69, 0.60 ) * under * ( 0.10 + 0.90 / ( 1.0 + pow2( max( deskPoint.y, 0.0 ) / 0.075 ) ) ) * exp( -length( off ) * 14.0 ) / ( 1.0 + dot( pool, pool ) * 22.0 );
#endif`;

/**
 * The two things in the room that are too bright and too small for the panorama: the strip of
 * open sky above the blind, and the mouth of the desk lamp. Paint, brass and glass answer them
 * with a hard streak or a pinpoint, dull surfaces hardly at all. Directions, in the frame of the
 * lens; a rough surface spreads the same light over more of itself.
 */
const HOT = /* glsl */`
#if defined( USE_ENVMAP ) && NUM_DIR_LIGHTS > 0
vec3 hotLight( const in vec3 viewDir, const in vec3 normal, const in vec3 at, const in float rough ) {
  vec3 r = reflect( - viewDir, normal ), w = inverseTransformDirection( r, viewMatrix ), light = vec3( 0.0 );
  #if NUM_SPOT_LIGHTS > 0
    // Under the lamp everything also sees the lamplit sheet, and a little of it on the ceiling.
    vec3 warm = spotLights[ 0 ].color * vec3( 0.74, 0.68, 0.58 );
    light += warm * ( 0.22 + 1.7 * smoothstep( 0.10, - 0.25, w.y ) );
  #endif
  float shine = smoothstep( 0.38, 0.20, rough );
  if ( shine <= 0.0 ) return light;
  float spread = 0.012 + 1.3 * rough * rough;
  float off = max( abs( atan( w.y, w.z ) - 1.02 ) - 0.03, 0.0 ) / spread;
  float panes = smoothstep( 0.93, 0.80, abs( w.x - 0.05 ) ) * smoothstep( 0.012, 0.035 + spread, abs( w.x + 0.30 ) );
  vec3 hot = directionalLights[ 0 ].color * 110.0 * exp( - off * off ) * panes * 0.03 / ( 0.03 + spread );
  #if NUM_SPOT_LIGHTS > 0
    vec3 to = spotLights[ 0 ].position - at;
    float size = 0.042 / length( to ), wide = size + spread, d = acos( clamp( dot( r, normalize( to ) ), - 1.0, 1.0 ) );
    hot += spotLights[ 0 ].color * 260.0 * pow2( size / wide ) * smoothstep( wide * 1.12, wide * 0.85 - spread * 0.5, d );
  #endif
  return light + hot * shine;
}
#endif`;

const baked = {};
/** The light maps of blender/bake.py, as the uniforms of js/stage.js `loadAssets`. Set before anything is dressed. */
export function setBake(light) { Object.assign(baked, light); }

/**
 * Gives a surface that never moves the light Cycles computed for it. The sun map holds what
 * a square metre of it receives per unit of sun, with the shadows of everything that stands
 * still; the sun of the page only adds the window pattern, the shadows of what moves, and
 * the tilt of the surface's own grain. The sky map takes the place of the surroundings.
 * Needs `onDesk` first.
 */
function bakeLight(shader, which) {
  const { tBakeSun, tBakeSky, bakeBox, bakePeak } = baked[which];
  Object.assign(shader.uniforms, { tBakeSun, tBakeSky, bakeBox, bakePeak });
  const sun = ShaderChunk.lights_fragment_begin.replace('getDirectionalLightInfo( directionalLight, directLight );', `$&
    directLight.color *= bakedLight( tBakeSun, bakePeak.x ) / max( dot( nonPerturbedNormal, directLight.direction ), 0.3 );`);
  // A dull level surface never mirrors the hot lights at a low lens, so it does not look for them.
  const sky = ShaderChunk.lights_fragment_maps.replace(/\w+ \+= hotLight[^;]+;/g, '').replace('irradiance += getIBLIrradiance( geometryNormal );', 'irradiance += bakedLight( tBakeSky, bakePeak.y ) * envMapIntensity;');
  if (sun === ShaderChunk.lights_fragment_begin || sky === ShaderChunk.lights_fragment_maps) throw new Error('three.js changed its light chunk');
  shader.fragmentShader = shader.fragmentShader
    .replace('uniform sampler2D tNoise;', `uniform sampler2D tNoise; uniform sampler2D tBakeSun, tBakeSky; uniform vec4 bakeBox; uniform vec2 bakePeak;
      vec3 bakedLight(sampler2D map, float peak) { // stored as a square root, far edge of the desk at the top
        vec2 at = (vDesk.xz - bakeBox.xy) / (bakeBox.zw - bakeBox.xy);
        vec3 s = texture2D(map, vec2(at.x, 1.0 - at.y)).rgb;
        return s * s * peak;
      }`)
    .replace('#include <lights_fragment_begin>', sun)
    .replace('#include <lights_fragment_maps>', sky);
}

/** Changes to chunks that every lit material shares. Throws when an upgrade moved them. */
export function patchLights() {
  const chunk = ShaderChunk.lights_fragment_begin;
  if (chunk.includes('deskPoint')) return;
  const ambient = /vec3 irradiance = getAmbientLightIrradiance\( ambientLightColor \);/;
  const spots = chunk.indexOf('SpotLight spotLight;');
  const after = chunk.indexOf('NUM_SUN_LIGHTS > 0 ) && defined( RE_Direct )');
  if (!ambient.test(chunk) || spots < 0 || after < spots) throw new Error('three.js changed its light chunk');
  // The desk lamp and the spark are always in the scene, so that the shaders never change.
  // While they are off they cost one comparison.
  const quick = chunk.slice(spots, after).replace(/RE_Direct\( directLight/, 'if ( directLight.visible ) RE_Direct( directLight');
  const maps = ShaderChunk.lights_fragment_maps;
  const lit = maps.replace('radiance += iblRadiance;', '$&\n#if NUM_DIR_LIGHTS > 0\nradiance += hotLight( geometryViewDir, geometryNormal, geometryPosition, material.roughness );\n#endif')
    .replace(/clearcoatRadiance \+= getIBLRadiance[^;]+;/, '$&\n#if NUM_DIR_LIGHTS > 0\nclearcoatRadiance += hotLight( geometryViewDir, geometryClearcoatNormal, geometryPosition, material.clearcoatRoughness );\n#endif');
  if (lit.split('hotLight').length !== 3) throw new Error('three.js changed its light chunk');
  ShaderChunk.lights_fragment_maps = lit;
  ShaderChunk.lights_pars_begin += HOT;
  ShaderChunk.lights_fragment_begin = (chunk.slice(0, spots) + quick + chunk.slice(after)).replace(ambient, `$&\n${BOUNCE}`);
}

/** One small tiling picture of noise: R soft clouds, G fine grain, B hairline scratches. */
let noise;
export function noiseTexture() {
  if (noise) return noise;
  const N = 256;
  let s = 7;
  const random = () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return (s >>> 8) / 16777216; };
  const cloud = new Float32Array(N * N);
  for (const [cells, weight] of [[4, 0.5], [8, 0.27], [16, 0.15], [32, 0.08]]) {
    const grid = Array.from({ length: cells * cells }, random);
    const at = (x, y) => grid[((y + cells) % cells) * cells + ((x + cells) % cells)];
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
      const [u, v] = [(x / N) * cells, (y / N) * cells];
      const [i, j] = [Math.floor(u), Math.floor(v)];
      const [a, b] = [u - i, v - j].map((t) => t * t * (3 - 2 * t));
      cloud[y * N + x] += weight * ((at(i, j) * (1 - a) + at(i + 1, j) * a) * (1 - b) + (at(i, j + 1) * (1 - a) + at(i + 1, j + 1) * a) * b);
    }
  }
  const scratches = new Float32Array(N * N);
  for (let k = 0; k < 90; k++) {
    let [x, y] = [random() * N, random() * N];
    const angle = (random() - 0.5) * 1.1 + Math.PI / 2;
    const depth = 0.25 + 0.75 * random() ** 2;
    for (let i = 0, n = 20 + random() * 130; i < n; i++) {
      x += Math.cos(angle);
      y += Math.sin(angle);
      scratches[((Math.floor(y) % N) + N) % N * N + ((Math.floor(x) % N) + N) % N] = depth;
    }
  }
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = N;
  const context = canvas.getContext('2d');
  const image = context.createImageData(N, N);
  for (let i = 0; i < N * N; i++) image.data.set([cloud[i] * 255, random() * 255, scratches[i] * 255, 255], i * 4);
  context.putImageData(image, 0, 0);
  noise = new CanvasTexture(canvas);
  noise.wrapS = noise.wrapT = RepeatWrapping;
  noise.anisotropy = 4;
  return noise;
}

/** Adds a shader edit to a material, after any that are already there. */
export function edit(material, key, change) {
  const before = material.onBeforeCompile;
  const keyBefore = Object.hasOwn(material, 'customProgramCacheKey') ? material.customProgramCacheKey() : '';
  material.onBeforeCompile = (shader, renderer) => { before.call(material, shader, renderer); change(shader); };
  material.customProgramCacheKey = () => `${keyBefore} ${key}`;
  return material;
}

/** Gives fragments their place on the desk, and the noise. */
function onDesk(shader) {
  shader.uniforms.tNoise = { value: noiseTexture() };
  shader.vertexShader = shader.vertexShader
    .replace('#include <common>', '#include <common>\nvarying vec3 vDesk;')
    .replace('#include <fog_vertex>', '#include <fog_vertex>\nvDesk = (modelMatrix * vec4(transformed, 1.0)).xyz;');
  shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec3 vDesk; uniform sampler2D tNoise;');
}

/** Reads the colour map a little sharper than the mip chain would. */
const crisp = (shader, bias) => {
  shader.fragmentShader = shader.fragmentShader.replace('#include <map_fragment>', `#ifdef USE_MAP
    diffuseColor *= texture2D( map, vMapUv, ${bias.toFixed(2)} );
  #endif`);
};

// The sheet has been on this desk for a while: it cockles towards its edges, and somebody
// rubbed things out. The height is zero where anything stands on it.
const COCKLE = /* glsl */`
float cockle(vec2 p) {
  vec2 e = min(p - vec2(-0.330, -0.190), vec2(0.264, 0.230) - p);
  float edge = smoothstep(0.062, 0.0, min(e.x, e.y));
  return edge * edge * 0.0008 * (0.5 + 0.3 * sin(p.x * 34.0 + 1.0) * cos(p.y * 11.0) + 0.3 * sin(p.y * 41.0 + 2.0) * cos(p.x * 9.0));
}`;

function dressPaper(material) {
  material.roughness = 0.80;
  material.normalScale.multiplyScalar(1.25);
  edit(material, 'paper', (shader) => {
    onDesk(shader);
    bakeLight(shader, 'paper');
    crisp(shader, -0.9);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>\n${COCKLE}`)
      .replace('#include <begin_vertex>', '#include <begin_vertex>\ntransformed.y += cockle(position.xz);');
    shader.fragmentShader = shader.fragmentShader
      .replace('uniform sampler2D tNoise;', `uniform sampler2D tNoise;\n${COCKLE}
        float swell(vec2 p) { return cockle(p) + 0.00030 * (sin(p.x * 23.0 + 1.6 * sin(p.y * 17.0)) + sin(p.y * 29.0 + 1.3 * sin(p.x * 13.0 + 2.0))) + 0.0016 * (texture2D(tNoise, p * 3.1).r - 0.5); }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        vec4 wide = texture2D(tNoise, vDesk.xz * 2.3), near = texture2D(tNoise, vDesk.xz * 9.0 + 0.37), fibre = texture2D(tNoise, vDesk.xz * 78.0);
        // the pencil lines, drawn with a softer, darker lead than the map has them
        diffuseColor.rgb *= mix(1.0, clamp(dot(diffuseColor.rgb, vec3(0.34)) / 0.76, 0.0, 1.0), 0.85);
        // graphite dragged by a hand, and paler patches where a rubber went over it
        float smudge = smoothstep(0.52, 0.78, near.r) * smoothstep(0.50, 0.66, wide.r);
        vec2 r = (vDesk.xz - vec2(-0.165, 0.118)) * mat2(0.94, -0.34, 0.34, 0.94);
        float rubbed = smoothstep(0.060, 0.028, abs(r.x)) * smoothstep(0.022, 0.008, abs(r.y + 0.006 * sin(r.x * 90.0)));
        diffuseColor.rgb *= 1.0 - 0.13 * smudge - 0.045 * (wide.r - 0.45) - 0.075 * (fibre.g - 0.5) * (fibre.r + 0.4);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.80, 0.785, 0.73), 0.38 * rubbed);
        diffuseColor.rgb *= 1.0 - 0.10 * rubbed * smoothstep(0.52, 0.7, near.r);`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        float h0 = swell(vDesk.xz);
        normal = normalize(normal + mat3(viewMatrix) * vec3(h0 - swell(vDesk.xz + vec2(0.003, 0.0)), 0.0, h0 - swell(vDesk.xz + vec2(0.0, 0.003))) / 0.003 * (gl_FrontFacing ? 1.0 : -1.0));`);
  });
}

/**
 * Oak under a thin oil finish: open pores along the grain, wear in the sheen, dust. The
 * wood is laid out by its place on the desk (one repeat every 0.62 m, as blender/paths.py
 * has it), so the desk can be as deep as the page needs.
 */
function dressOak(material) {
  edit(material, 'oak', (shader) => {
    onDesk(shader);
    bakeLight(shader, 'desk');
    crisp(shader, -0.6);
    shader.vertexShader = shader.vertexShader.replace('#include <uv_vertex>', `#include <uv_vertex>
      vec3 oakAt = (modelMatrix * vec4(position, 1.0)).xyz;
      vec2 oakUv = vec2(-oakAt.z, oakAt.x) / 0.62 + vec2(0.11, 0.36);
      #ifdef USE_MAP
        vMapUv = oakUv;
      #endif
      #ifdef USE_NORMALMAP
        vNormalMapUv = oakUv;
      #endif
      #ifdef USE_ROUGHNESSMAP
        vRoughnessMapUv = oakUv;
      #endif`);
    shader.fragmentShader = shader.fragmentShader
      .replace('uniform sampler2D tNoise;', `uniform sampler2D tNoise;
        float pores(vec2 p) { return smoothstep(0.60, 0.80, texture2D(tNoise, p * vec2(1.9, 62.0)).r) * smoothstep(0.42, 0.62, texture2D(tNoise, p * vec2(7.0, 21.0) + 0.31).r); }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        float pore = pores(vDesk.xz);
        float dust = smoothstep(0.90, 0.99, texture2D(tNoise, vDesk.xz * 5.3).g) * smoothstep(0.48, 0.70, texture2D(tNoise, vDesk.xz * 1.3 + 0.2).r);
        diffuseColor.rgb *= 1.0 - 0.42 * pore;
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.62, 0.60, 0.56), 0.45 * dust);`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        roughnessFactor = clamp(roughnessFactor * 0.78 + 0.34 * pore + 0.26 * (texture2D(tNoise, vDesk.xz * 3.7).r - 0.5) + 0.3 * dust, 0.22, 1.0);`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
        normal = normalize(normal + mat3(viewMatrix) * vec3(0.0, 0.0, 0.30 * (pores(vDesk.xz + vec2(0.0, 0.0004)) - pore)));`);
  });
}

/** A copy of a glTF material with the extra layers of the physical one. */
function physical(material, extra) {
  const { name, color, map, normalMap, roughnessMap, metalnessMap, roughness, metalness, side } = material;
  const out = new MeshPhysicalMaterial({ name, color, map, normalMap, roughnessMap, metalnessMap, roughness, metalness, side, ...extra });
  if (normalMap) out.normalScale.copy(material.normalScale);
  return out;
}

/**
 * Light along a thing that stands: the window is high and the sheet is wide, so a face gets
 * lighter towards its top and loses the sky towards its foot. `worn` is where a corner has been
 * knocked, by the distance to the arris in metres.
 */
const UPRIGHT = /* glsl */`
float upright(float y) { return (0.86 + 0.17 * smoothstep(0.0, 0.27, y)) * (1.0 - 0.20 * exp(-max(y, 0.0) / 0.009)) * (1.0 + 0.022 * sin(y * 47.0 + 1.0) + 0.014 * sin(y * 121.0)); }
float worn(float off) { float bite = texture2D(tNoise, vec2(0.17, vDesk.y * 7.3)).r; return smoothstep(0.0011 * smoothstep(0.60, 0.78, bite) + 0.00022 * bite, 0.0, off - 0.0001); }`;

/**
 * The anodised flute: a hollow brushed along its length. The window stands in it as one bright
 * line from top to bottom, with a fainter one beside it, and the hollow is dark on its near wall.
 */
function dressFlute(material) {
  return edit(material, 'flute', (shader) => {
    onDesk(shader);
    shader.fragmentShader = shader.fragmentShader
      .replace('uniform sampler2D tNoise;', `uniform sampler2D tNoise;\n${UPRIGHT}`)
      .replace('#include <opaque_fragment>', `
        vec3 facing = inverseTransformDirection(normal, viewMatrix), looking = inverseTransformDirection(geometryViewDir, viewMatrix);
        vec2 across = normalize(facing.xz), half2 = normalize(normalize(looking.xz) + normalize(vec2(-0.90, 0.44)));
        float turned = across.x * half2.y - across.y * half2.x + 0.035 * (texture2D(tNoise, vec2(vDesk.y * 1.9, 0.63)).r - 0.5);
        float brushed = 0.72 + 0.56 * texture2D(tNoise, vec2((vDesk.x + vDesk.z) * 38.0, vDesk.y * 1.1)).g * texture2D(tNoise, vec2(0.31, vDesk.y * 3.1)).r * 2.0;
        vec3 window = getIBLIrradiance(normalize(mat3(viewMatrix) * vec3(-0.7, 0.3, 0.6)));
        outgoingLight += (exp(-turned * turned / 0.0045) * 0.42 + exp(-turned * turned / 0.09) * 0.09) * brushed * window * (diffuseColor.rgb * 1.6 + 0.10);
        outgoingLight *= upright(vDesk.y);
        #include <opaque_fragment>`);
  });
}

/** The printed strips: laminate with a gloss coat that has been handled for years. */
function dressStrip(material) {
  const strip = physical(material, { clearcoat: 0.55, clearcoatRoughness: 0.16 });
  strip.color.setScalar(1.13);
  strip.normalScale.multiplyScalar(2.6);
  return edit(strip, 'strip', (shader) => {
    crisp(shader, -0.75);
    onDesk(shader);
    shader.fragmentShader = shader.fragmentShader
      .replace('uniform sampler2D tNoise;', `uniform sampler2D tNoise;\n${UPRIGHT}`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
        vec4 wear = texture2D(tNoise, vMapUv * vec2(1.7, 9.0)), hand = texture2D(tNoise, vMapUv * vec2(0.8, 4.3) + 0.4);
        roughnessFactor = clamp(roughnessFactor + 0.35 * wear.b + 0.30 * (hand.r - 0.5), 0.12, 1.0);
        diffuseColor.rgb *= mix(1.0, clamp(dot(diffuseColor.rgb, vec3(0.34)) / 0.62, 0.0, 1.0), 0.7); // printing ink is near black
        diffuseColor.rgb *= 1.0 - 0.10 * wear.b - 0.09 * smoothstep(0.50, 0.75, hand.r) * wear.r;
        diffuseColor.rgb *= 1.035 - 0.07 * smoothstep(0.42, 0.58, vMapUv.x); // the strip nearer the window is the lighter one
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.40, 0.38, 0.35), worn(min(vMapUv.x, 1.0 - vMapUv.x) * 0.036)); // chipped down to the core`)
      .replace('#include <clearcoat_normal_fragment_maps>', `#include <clearcoat_normal_fragment_maps>
        clearcoatNormal = normalize(mix(clearcoatNormal, normal, 0.6));`)
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        material.clearcoatRoughness = clamp(material.clearcoatRoughness + 0.5 * wear.b + 0.25 * (hand.r - 0.45), 0.06, 1.0);`)
      .replace('#include <opaque_fragment>', `
        // The laminate is cut at a bevel: a hairline along both arrises catches the window.
        float arris = smoothstep(0.016, 0.005, min(vMapUv.x, 1.0 - vMapUv.x));
        outgoingLight += arris * (0.45 + 1.3 * hand.g * wear.r) * 0.50 * (directionalLights[0].color * 0.16 + getIBLIrradiance(normal) * 0.22);
        outgoingLight += wear.b * smoothstep(0.36, 0.60, hand.r) * 0.085 * getIBLIrradiance(normal); // and so do the scratches
        outgoingLight *= upright(vDesk.y);
        #include <opaque_fragment>`);
  });
}

const dressed = new WeakMap(); // the parts of a model share their materials

/** Paint, metal and wear for every material of the glb files. Returns the material to use. */
export function dressMaterial(material) {
  const { name } = material;
  if (dressed.has(material)) return dressed.get(material);
  let out = material;
  if (name === 'Airliner_Fuselage') {
    Object.assign(material, { clearcoat: 1, clearcoatRoughness: 0.10, envMapIntensity: 1.25, aoMapIntensity: 1.4 });
    material.color.setScalar(0.76);
    edit(material, 'paint', (shader) => crisp(shader, -1.0)); // cabin windows are three pixels wide
  } else if (name === 'Airliner_Wings') {
    out = physical(material, { clearcoat: 1, clearcoatRoughness: 0.12, envMapIntensity: 1.15, aoMap: material.aoMap, aoMapIntensity: 1.25 });
    out.color.setScalar(0.76);
  } else if (name === 'Airliner_WhitePaint') {
    out = physical(material, { clearcoat: 1, clearcoatRoughness: 0.12, envMapIntensity: 1.2 });
    out.color.multiplyScalar(0.84);
  }
  else if (name === 'Airliner_Duct') material.color.setScalar(0.10);
  else if (name === 'Ruler_Face') out = dressStrip(material);
  else if (name === 'Sharpener_Alloy') { // satin, with a grain too fine to sparkle once the lens blurs it
    material.roughness = 0.42; // times the brushed map
    material.normalScale.multiplyScalar(0.35);
  } else if (name === 'Ruler_Flute') dressFlute(material);
  else if (name === 'Ruler_Aluminium') Object.assign(material, { envMapIntensity: 1.5 });
  else if (name === 'Paper_Sheet') dressPaper(material);
  else if (name === 'Desk_Oak') dressOak(material);
  else if (name === 'Pencil_Lacquer') { // red, so that nothing but the ink is blue
    material.color.setRGB(0.40, 0.050, 0.022);
    material.roughness = 0.42;
    if (material.clearcoat) material.clearcoatRoughness = 0.42; // six narrow facets: a harder gloss breaks into dashes
  }
  dressed.set(material, out).set(out, out);
  return out;
}

export { dressOak };

const drawn = (width, height, draw) => {
  const canvas = document.createElement('canvas');
  Object.assign(canvas, { width, height });
  draw(canvas.getContext('2d'));
  const map = new CanvasTexture(canvas);
  map.colorSpace = SRGBColorSpace;
  map.anisotropy = 16;
  return map;
};

/** What is on the loose sheets: a squared pad with somebody's pencil notes, no readable word or figure. */
export const notes = () => drawn(1536, 1080, (c) => {
  c.scale(3, 3);
  c.fillStyle = '#fbf9f2';
  c.fillRect(0, 0, 512, 360);
  c.strokeStyle = 'rgba(70,110,160,0.30)';
  for (let x = 14; x < 512; x += 18) { c.beginPath(); c.moveTo(x, 0); c.lineTo(x, 360); c.stroke(); }
  for (let y = 12; y < 360; y += 18) { c.beginPath(); c.moveTo(0, y); c.lineTo(512, y); c.stroke(); }
  c.strokeStyle = 'rgba(34,36,46,0.92)';
  c.lineWidth = 1.5;
  c.lineJoin = c.lineCap = 'round';
  for (let row = 0; row < 9; row++) {
    c.beginPath();
    for (let x = 40; x < 250 + ((row * 67) % 190); x += 0.7) {
      const gap = Math.sin(x * 0.13 + row * 2.1) + 0.5 * Math.sin(x * 0.31 + row) > 0.95;
      const y = 44 + row * 27 + 3.6 * Math.sin(x * 0.95 + row) * (0.55 + 0.45 * Math.sin(x * 0.37 + row * 3)) - 6 * Math.max(0, Math.sin(x * 0.29 + row * 5)) ** 6 + 5 * Math.max(0, Math.sin(x * 0.21 + row * 2)) ** 9;
      if (gap) c.moveTo(x, y); else c.lineTo(x, y);
    }
    c.stroke();
  }
  c.lineWidth = 1.8;
  c.beginPath();
  c.ellipse(408, 262, 62, 40, -0.2, 0.3, 6.9);
  c.stroke();
});

/**
 * The last bit of shade under a thing that stands on the paper, as a soft dark patch. The
 * screen-space occlusion of js/post.js works at half size and misses what is this small.
 */
let patch;
export function footShade(width, depth, strength) {
  patch ||= drawn(64, 64, (c) => {
    const fade = c.createRadialGradient(32, 32, 0, 32, 32, 32);
    for (const [at, alpha] of [[0, 1], [0.35, 0.82], [0.6, 0.36], [0.82, 0.09], [1, 0]]) fade.addColorStop(at, `rgba(26,22,20,${alpha})`);
    c.fillStyle = fade;
    c.fillRect(0, 0, 64, 64);
  });
  const mesh = new Mesh(new PlaneGeometry(width, depth), new MeshBasicMaterial({ map: patch, transparent: true, opacity: strength, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -8 }));
  mesh.rotation.x = -Math.PI / 2;
  return mesh;
}

/** The paper label of the ink bottle, and a fingerprint on its shoulder. */
export function labelBottle(node, parts) {
  const map = drawn(512, 300, (c) => {
    c.fillStyle = '#e9e1cb';
    c.fillRect(0, 0, 512, 300);
    for (let i = 0; i < 900; i++) { // foxing
      c.fillStyle = `rgba(120,86,40,${(0.03 + 0.05 * ((i * 37) % 11) / 11).toFixed(3)})`;
      const r = 1 + ((i * 53) % 9);
      c.fillRect((i * 197) % 512, (i * 131) % 300, r, r * 0.8);
    }
    c.strokeStyle = '#1d2f56';
    c.lineWidth = 5;
    c.strokeRect(17, 17, 478, 266);
    c.lineWidth = 1.5;
    c.strokeRect(27, 27, 458, 246);
    c.fillStyle = '#1d2f56';
    c.textAlign = 'center';
    c.font = '600 74px Georgia, serif';
    c.fillText('Blue black', 256, 126);
    c.font = '30px Georgia, serif';
    c.fillText('WRITING  INK', 256, 184);
    c.fillRect(196, 204, 120, 2.5);
    c.font = 'italic 27px Georgia, serif';
    c.fillText('for ruling pens', 256, 246);
    const wash = c.createLinearGradient(0, 0, 512, 300); // where ink ran down once
    wash.addColorStop(0.80, 'rgba(20,34,80,0)');
    wash.addColorStop(0.97, 'rgba(20,34,80,0.45)');
    c.fillStyle = wash;
    c.fillRect(0, 0, 512, 300);
  });
  const label = new Mesh(new PlaneGeometry(0.029, 0.017), new MeshStandardMaterial({ map, roughness: 0.72, polygonOffset: true, polygonOffsetFactor: -6, polygonOffsetUnits: -60 }));
  label.position.set(0, 0.0165, 0.02316);
  label.receiveShadow = true;
  for (const name of ['Bottle_Label', 'Bottle_LabelRule']) if (parts[name]) parts[name].visible = false;
  const print = drawn(128, 160, (c) => {
    c.clearRect(0, 0, 128, 160);
    c.translate(64, 84);
    c.rotate(0.35);
    c.lineWidth = 2.6;
    for (let k = 1; k < 13; k++) {
      c.strokeStyle = `rgba(255,255,255,${(0.75 - k * 0.045).toFixed(2)})`;
      c.setLineDash([9 + (k * 7) % 13, 2 + (k % 3)]);
      c.beginPath();
      c.ellipse(k * 0.6, k * 0.9, k * 3.9, k * 5.2, 0, k * 0.4, k * 0.4 + 5.4);
      c.stroke();
    }
  });
  const smear = new Mesh(new PlaneGeometry(0.0085, 0.011), new MeshStandardMaterial({ map: print, color: new Color(0.8, 0.82, 0.85), roughness: 0.6, transparent: true, opacity: 0.22, depthWrite: false }));
  smear.position.set(0.0135, 0.0302, 0.02318);
  node.add(label, smear);
}
