// The camera's film side: what happens between the lit scene and the screen.
//   scene (HDR) -> occlusion and mist at half size -> bokeh at half size, background and
//   foreground apart -> glow, AgX with its medium high contrast look
//   -> accumulation over frames -> sharpening, the errors of a real lens, grain
// The camera moves by a fraction of a pixel every frame, and every noise pattern moves with
// it. The accumulation turns that into smooth edges, soft shadows and a clean bokeh.
import {
  ClampToEdgeWrapping, DepthTexture, GLSL3, HalfFloatType, LinearFilter, Matrix4, Mesh, NearestFilter, NoBlending,
  OrthographicCamera, PlaneGeometry, RawShaderMaterial, RGBAFormat, Scene, ShaderChunk, UnsignedIntType, Vector2, Vector3, Vector4,
  WebGLRenderTarget,
} from '../vendor/three.bundle.js';
import { COOKIE, noiseTexture } from './surfaces.js';

const VERTEX = /* glsl */`
precision highp float;
in vec3 position; in vec2 uv; out vec2 vUv;
void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const HEAD = /* glsl */`
precision highp float;
precision highp sampler2D;
in vec2 vUv; out vec4 color;
uniform float seed; // counts frames
float ign(vec2 p) { p += 5.588238 * mod(seed, 64.0); return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
`;

const DEPTH = /* glsl */`
uniform sampler2D tDepth; uniform mat4 unproject; uniform vec2 clip;
float eyeZ(vec2 uv) { // distance in front of the lens, along the axis
  float z = textureLod(tDepth, uv, 0.0).r;
  return clip.x * clip.y / (clip.y - z * (clip.y - clip.x));
}
vec3 eyePos(vec2 uv) {
  vec4 p = unproject * vec4(uv * 2.0 - 1.0, textureLod(tDepth, uv, 0.0).r * 2.0 - 1.0, 1.0);
  return p.xyz / p.w;
}`;

// Occlusion at two scales, a hand's breadth of the model and the last two millimetres, and a
// short march towards the sun: together they are what makes one thing touch another.
// The depth goes along in green, so that nothing is spread across an outline later.
const OCCLUSION = `${HEAD}${DEPTH}
uniform vec2 texel; uniform float scale, sunlit; uniform int taps; uniform mat4 project; uniform vec3 toSun;
const float RADIUS = 0.015, TIGHT = 0.0028;
void main() {
  vec3 p = eyePos(vUv);
  if (-p.z > 4.0) { color = vec4(1.0, -p.z, 0.0, 1.0); return; }
  vec3 l = eyePos(vUv - vec2(texel.x, 0.0)), r = eyePos(vUv + vec2(texel.x, 0.0));
  vec3 d = eyePos(vUv - vec2(0.0, texel.y)), u = eyePos(vUv + vec2(0.0, texel.y));
  vec3 dx = abs(l.z - p.z) < abs(r.z - p.z) ? p - l : r - p;
  vec3 dy = abs(d.z - p.z) < abs(u.z - p.z) ? p - d : u - p;
  vec3 n = normalize(cross(dx, dy));
  float noise = ign(gl_FragCoord.xy), spin = noise * 6.2832, sum = 0.0, tight = 0.0;
  float reach = min(scale * RADIUS / -p.z, 0.12);
  for (int i = 0; i < 14; i++) {
    if (i >= taps) break;
    float f = (float(i) + 0.5) / float(taps);
    float a = spin + float(i) * 2.39996;
    vec3 v = eyePos(vUv + vec2(cos(a) * texel.x / texel.y, sin(a)) * reach * f) - p;
    float vv = dot(v, v), vn = dot(v, n) - 0.0003 + p.z * 0.0003;
    float k = max(RADIUS * RADIUS - vv, 0.0) / (RADIUS * RADIUS);
    sum += k * k * k * max(vn / (sqrt(vv) + 0.0006), 0.0);
    float a2 = spin * 1.7 + float(i) * 2.39996;
    v = eyePos(vUv + vec2(cos(a2) * texel.x / texel.y, sin(a2)) * max(reach * TIGHT / RADIUS * f, 2.0 * texel.y * f)) - p;
    vv = dot(v, v); k = max(4.0 * TIGHT * TIGHT - vv, 0.0) / (4.0 * TIGHT * TIGHT);
    tight += k * k * max((dot(v, n) - 0.00012 + p.z * 0.00012) / (sqrt(vv) + 0.0002), 0.0);
  }
  float open = max(0.0, 1.0 - 5.6 * sum / float(taps)) * max(0.25, 1.0 - 2.6 * tight / float(taps));
  float facing = dot(n, toSun);
  if (sunlit > 0.01 && facing > 0.05) {
    float shade = 0.0;
    for (int i = 0; i < 9; i++) {
      float d = 0.0095 * pow((float(i) + noise) / 9.0, 1.5) + 0.0002;
      vec3 q = p + n * 0.00018 + toSun * d;
      vec4 h = project * vec4(q, 1.0);
      float gap = eyePos(h.xy / h.w * 0.5 + 0.5).z - q.z; // positive: something stands nearer the lens
      if (gap > 0.00012 && gap < 0.0045) shade = max(shade, 1.0 - d / 0.0095);
    }
    open *= 1.0 - 0.62 * sunlit * sqrt(shade) * smoothstep(0.05, 0.3, facing);
  }
  color = vec4(open, -p.z, 0.0, 1.0);
}`;

// Mist lying on the paper, two or three centimetres deep: banks and holes that drift, with
// a torn upper edge. The sun reaches it through the window pattern and round whatever
// stands in it, which is what draws the shafts. Above the layer the air is clear.
const MIST = `${HEAD}${DEPTH}${COOKIE}
uniform mat4 world, shadowMatrix; uniform sampler2D tShadow, tNoise; uniform vec3 eye, tint, glow, toSun; uniform float mist, time, sunBox; uniform int steps;
const float TOP = 0.052;
void main() {
  color = vec4(0.0, 0.0, 0.0, 1.0);
  if (mist < 0.001) return;
  vec4 far = world * unproject * vec4(vUv * 2.0 - 1.0, 1.0, 1.0);
  vec3 dir = normalize(far.xyz / far.w - eye);
  if (dir.y > -0.01) return;
  float solid = length(eyePos(vUv));
  float t0 = max(0.0, (TOP - eye.y) / dir.y), t1 = min(-eye.y / dir.y, solid);
  if (t1 <= t0) return;
  float stride = (t1 - t0) / float(steps), t = t0 + stride * ign(gl_FragCoord.xy), through = 1.0;
  float ahead = pow(max(dot(dir, toSun), 0.0), 2.0);
  vec3 light = vec3(0.0);
  for (int i = 0; i < 30; i++) {
    if (i >= steps) break;
    vec3 p = eye + dir * t; t += stride;
    vec2 drift = vec2(time * 0.012, time * 0.004);
    float bank = textureLod(tNoise, p.xz * 1.15 + drift * 0.5, 1.0).r;
    vec2 torn = p.xz * 3.1 + drift * 1.3 + vec2(p.y * 1.7, p.y * -2.0) + bank * 0.8;
    float curl = textureLod(tNoise, torn, 1.0).r, fine = textureLod(tNoise, torn * 2.7 + 0.4 + drift * 2.0, 1.0).r;
    float n = bank * 0.42 + curl * 0.42 + fine * 0.16;
    float foot = exp(-pow(max(length(p.xz) - 0.022, 0.0) / 0.040, 2.0)); // it gathers round the ruler, as cold vapour does
    n += 0.16 * foot;
    float crest = 0.004 + (0.040 + 0.010 * foot) * smoothstep(0.38, 0.74, n) * (0.30 + 1.2 * curl); // height of the layer here
    float body = pow(smoothstep(crest, 0.0, p.y), 1.3) * smoothstep(0.35, 0.62, n);
    vec2 rim = min(p.xz - vec2(-0.360, -0.215), vec2(0.290, 0.250) - p.xz); // and runs thin where the sheet ends
    body *= smoothstep(-0.02, 0.13, min(rim.x, rim.y));
    float a = 1.0 - exp(-body * mist * 40.0 * stride);
    vec4 s = shadowMatrix * vec4(p, 1.0);
    vec2 on = s.xy / s.w;
    float sun = step(s.z / s.w, textureLod(tShadow, on, 0.0).r + 0.002);
    if (any(greaterThan(abs(on - 0.5), vec2(0.5)))) sun = 1.0;
    sun *= windowPattern((on - 0.5) * sunBox);
    // How much vapour lies between here and the light: the far side of every curl is in its own shade.
    vec2 toward = torn - toSun.xz * 0.075;
    float shade = smoothstep(-0.07, 0.13, textureLod(tNoise, toward, 0.0).r - curl + 0.4 * (textureLod(tNoise, toward * 0.6 + 0.2, 1.0).r - 0.45));
    light += through * a * (tint * (0.40 + 0.60 * smoothstep(0.0, crest, p.y)) * (1.0 - 0.62 * shade) + glow * sun * (1.0 - 0.85 * shade) * (0.55 + 1.9 * ahead));
    through *= 1.0 - a;
  }
  color = vec4(light, through);
}`;

// A 4x4 mean of what was drawn at half size. It stays on one side of every outline.
const TIDY = `${HEAD}
uniform sampler2D tMap, tGuide; uniform vec2 texel;
void main() {
  float z = texture(tGuide, vUv).g, total = 0.0;
  vec4 s = vec4(0.0);
  for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
    vec2 at = vUv + (vec2(x, y) - 1.5) * texel;
    float w = 1.0 / (0.0002 + pow(abs(texture(tGuide, at).g / z - 1.0), 2.0) * 40.0);
    s += texture(tMap, at) * w; total += w;
  }
  color = s / total;
}`;

const COMBINE = `${HEAD}${DEPTH}
uniform sampler2D tScene, tOcclusion, tMist; uniform vec4 lens; uniform float occlusion, room; uniform vec2 size;
void main() {
  vec4 raw = texture(tScene, vUv);
  vec3 c = min(raw.rgb, vec3(64.0));
  float z = eyeZ(vUv);
  // Up from half size by depth: a pixel only listens to neighbours at its own distance.
  vec2 cell = 2.0 / size, st = vUv / cell - 0.5, f = fract(st), base = (floor(st) + 0.5) * cell;
  float ao = 0.0, total = 0.0; vec4 m = vec4(0.0);
  for (int y = 0; y < 2; y++) for (int x = 0; x < 2; x++) {
    vec2 at = base + vec2(x, y) * cell;
    vec2 o = texture(tOcclusion, at).rg;
    float w = ((x == 0 ? 1.0 - f.x : f.x) * (y == 0 ? 1.0 - f.y : f.y) + 0.01) / (0.0002 + pow(abs(o.g / z - 1.0), 2.0) * 40.0);
    ao += o.r * w; m += texture(tMist, at) * w; total += w;
  }
  c *= mix(1.0, ao / total, occlusion * raw.a);
  m /= total;
  // Thin lens: lens.x is the blur at infinity in pixels, lens.y the focus distance.
  // The room behind keeps its shapes: its blur has a lower ceiling than what stands in front.
  // Beyond the desk the lens is wider open (room in js/lens.js).
  float open = mix(1.0, room, smoothstep(lens.y + 0.22, lens.y + 1.2, z));
  float coc = clamp(lens.x * open * (z - lens.y) / z, -lens.z, lens.w) * raw.a;
  color = vec4(c * m.a + m.rgb, coc);
}`;

// Half size, twice: once with only what lies behind the plane of focus, once with only
// what lies in front of it. Alpha is the blur radius in half-size pixels.
const HALVE = `${HEAD}
uniform sampler2D tMap; uniform vec2 texel; uniform float side;
void main() {
  vec4 s[4]; float one = side > 0.0 ? 1e3 : 0.0;
  for (int i = 0; i < 4; i++) {
    // Whole pixels, also when the width is odd: a mean of a sharp and a blurred one would pass for blurred.
    ivec2 at = ivec2(gl_FragCoord.xy) * 2 + ivec2(i & 1, i >> 1);
    s[i] = side == 0.0 ? texture(tMap, vUv + texel * (vec2(i & 1, i >> 1) - 0.5)) : texelFetch(tMap, min(at, textureSize(tMap, 0) - 1), 0);
    float coc = s[i].a * side;
    if (side < 0.0) one = max(one, coc); else if (coc > 0.4) one = min(one, coc);
  }
  vec4 sum = vec4(0.0); float w = 0.0;
  for (int i = 0; i < 4; i++) { // the nearest of the four speaks, with those like it: a thread keeps its width
    float coc = s[i].a * side, k = side == 0.0 ? 1.0 : clamp(coc - 0.4, 0.0, 1.0) * smoothstep(0.5, 0.2, abs(coc - one) / max(one, 1.0)) + 0.0001;
    sum += vec4(s[i].rgb, max(coc, 0.0)) * k; w += k;
  }
  color = vec4(sum.rgb / w, sum.a / w * 0.5);
  // A bright thing in focus would leak through the linear filter into the blur beside it.
  if (side != 0.0 && color.a < 0.3) color.rgb = min(color.rgb, vec3(0.8));
}`;

// What lies behind. A sample counts only when its own blur reaches this pixel, so a thing
// in focus never bleeds into the picture behind it.
const BEHIND = `${HEAD}
uniform sampler2D tMap; uniform vec2 texel; uniform float reach, dense;
float bright(vec3 c) { return 1.0 + 2.6 * smoothstep(0.9, 5.0, dot(c, vec3(0.33))); } // a highlight fills its disc
void main() {
  vec4 centre = textureLod(tMap, vUv, 0.0);
  float total = clamp(centre.a, 0.0, 1.0) * 0.6 + 0.0005, r = 0.7, a = ign(gl_FragCoord.xy) * 6.2832;
  total *= bright(centre.rgb);
  vec3 sum = centre.rgb * total;
  // The room is farther than a sheet in the air and blurs more, yet it never spreads over the sheet.
  float widest = centre.a < 0.6 ? reach : centre.a * 1.1 + 0.4;
  float far = min(reach, widest) + 0.6, step2 = max(0.35, far * far / dense); // a small blur gets as many taps as a wide one
  for (int i = 0; i < 90; i++) {
    if (r > far) break;
    vec4 s = textureLod(tMap, vUv + vec2(cos(a), sin(a)) * texel * r, 0.0);
    float m = smoothstep(r - 0.6, r + 0.6, min(s.a, widest)) * smoothstep(0.35, 0.9, s.a) * bright(s.rgb);
    sum += s.rgb * m; total += m;
    a += 2.39996; r += step2 / r;
  }
  color = vec4(sum / total, centre.a);
}`;

// What stands in front. It spreads over the picture behind it, and thins out at its own
// edge, where the background shows through. Colour is premultiplied by alpha.
const BEFORE = `${HEAD}
uniform sampler2D tMap; uniform vec2 texel; uniform float reach, dense;
float soft(float a) { return smoothstep(0.35, 1.0, a); } // under a pixel of blur the sharp picture stands
void main() {
  vec4 centre = textureLod(tMap, vUv, 0.0);
  float a = ign(gl_FragCoord.xy) * 6.2832, r = 0.7, step2 = max(0.35, reach * reach / dense);
  float own = soft(centre.a), area = 3.14 * max(centre.a * centre.a, 1.2);
  float cover = own * 1.6 / area, rest = 0.0005;
  vec3 sum = centre.rgb * cover, back = centre.rgb * rest;
  for (int i = 0; i < 90; i++) {
    if (r > reach) break;
    vec4 s = textureLod(tMap, vUv + vec2(cos(a), sin(a)) * texel * r, 0.0);
    float m = smoothstep(r - 0.6, r + 0.6, s.a) * soft(s.a) * 6.28 * step2 / (3.14 * max(s.a * s.a, 1.2));
    sum += s.rgb * m; cover += m;
    float b = 1.0 - soft(s.a);
    back += s.rgb * b / r; rest += b / r;
    a += 2.39996; r += step2 / r;
  }
  float alpha = clamp(cover * 1.08, 0.0, 1.0);
  vec3 near = sum / max(cover, 0.0001) * alpha;
  float hidden = (1.0 - alpha) * soft(centre.a);
  color = vec4(near + back / rest * hidden, alpha + hidden);
}`;

// The taps of the two passes above leave a pattern that repeats every four texels. This
// mean of four by four takes it out, only as wide as the blur that is there anyway.
const SMOOTH = `${HEAD}
uniform sampler2D tMap; uniform vec2 texel; uniform float front;
void main() {
  vec4 c = texture(tMap, vUv), s = vec4(0.0); float total = 0.0;
  float k = front > 0.5 ? 0.45 * step(0.02, c.a) : clamp((c.a - 0.8) / 4.0, 0.0, 1.0); // in front the film averages the rest over frames
  for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
    vec4 t = texture(tMap, vUv + (vec2(x, y) - 1.5) * texel * k);
    float w = front > 0.5 ? 1.0 : 1.0 / (0.004 + pow(abs(t.a - c.a) / max(c.a, 1.0), 2.0));
    s += t * w; total += w;
  }
  color = s / total;
}`;

const GLOW = `${HEAD}
uniform sampler2D tMap; uniform vec2 texel; uniform float floorLevel;
void main() {
  vec3 s = vec3(0.0); float w = 0.0;
  for (int i = -5; i <= 5; i++) {
    float k = exp(-float(i * i) / 9.0);
    vec3 c = texture(tMap, vUv + texel * float(i)).rgb;
    float l = max(c.r, max(c.g, c.b)) + 1e-4; // the whole colour is scaled, or what is left of a warm light would be red
    s += k * c * min(max(l - floorLevel, 0.0), 9.0) / l; w += k;
  }
  color = vec4(s / w, 1.0);
}`;

// AgX as three.js has it, brought to what Blender does with a picture under AgX and its
// "medium high contrast" look: a contrast in log space round a pivot, and the power of the
// display below. The three numbers (1.24, 0.64, 2.05) and the saturation of 1.05 are fitted
// to a grey ramp and five colours sent through Blender; greys land within two levels of 255.
const AGX = ShaderChunk.tonemapping_pars_fragment.replace(/color = agxDefaultContrastApprox/, 'color = clamp((color - 0.64) * LOOK + 0.64, 0.0, 1.0);\n$&');

const DEVELOP = `${HEAD}
uniform float look;
#define LOOK look
${AGX}
uniform sampler2D tSharp, tBehind, tBefore, tGlow, tVeil; uniform float veil, bokeh, roomBlur, glow, saturation, black, vignette, split; uniform vec2 size;
void main() {
  vec4 sharp = texture(tSharp, vUv);
  vec3 c = sharp.rgb;
  float crisp = 1.0 - smoothstep(0.5, 1.4, abs(sharp.a));
  if (bokeh > 0.5) {
    if (sharp.a > 0.5) { // up from half size, from the texels that are blurred about as much
      vec2 cell = 2.0 / size, st = vUv / cell - 0.5, f = fract(st), base = (floor(st) + 0.5) * cell;
      vec4 soft = vec4(0.0);
      for (int y = 0; y < 2; y++) for (int x = 0; x < 2; x++) {
        vec4 s = texture(tBehind, base + vec2(x, y) * cell);
        float w = ((x == 0 ? 1.0 - f.x : f.x) * (y == 0 ? 1.0 - f.y : f.y) + 0.01) / (0.05 + abs(s.a * 2.0 - sharp.a) / sharp.a);
        soft += vec4(s.rgb, 1.0) * w;
      }
      c = mix(c, soft.rgb / soft.a, smoothstep(0.6, 2.4, sharp.a));
    }
    else { // light from a blurred, bright place behind it creeps round the edge of what is in focus
      vec2 px = 1.25 / size; float open = 0.0;
      for (int i = 0; i < 4; i++) open += smoothstep(2.0, 6.0, texture(tSharp, vUv + px * vec2(i == 0 ? 1 : i == 1 ? -1 : 0, i == 2 ? 1 : i == 3 ? -1 : 0)).a);
      if (open > 0.0) { vec4 back = texture(tBehind, vUv); c = mix(c, max(c, back.rgb), 0.11 * open); }
    }
    vec4 n = texture(tBefore, vUv);
    c = c * (1.0 - n.a) + n.rgb;
    crisp *= 1.0 - smoothstep(0.0, 0.15, n.a);
  } else if (sharp.a > 1.0 && sharp.a < roomBlur * 0.98) {
    // The light tier has no bokeh. The far desk is spread from a small picture instead, and
    // the room, whose blur is at its ceiling, has spread itself (ROOM in js/stage.js).
    // What is in focus beside it does not count, or it would leave a pale fringe.
    vec4 soft = vec4(c, 1.0) * 0.02;
    for (int i = 0; i < 8; i++) {
      float a = float(i) * 2.39996, r = sharp.a * (0.35 + 0.65 * float(i) / 7.0);
      vec4 s = texture(tBehind, vUv + vec2(cos(a), sin(a)) * r / size);
      float k = clamp(s.a * 2.0 / sharp.a, 0.0, 1.0);
      soft += vec4(s.rgb, 1.0) * k * k * k * k;
    }
    c = mix(c, soft.rgb / soft.a, smoothstep(1.0, 3.4, sharp.a) * smoothstep(0.02, 0.4, soft.a));
  }
  c += texture(tGlow, vUv).rgb * glow + texture(tVeil, vUv).rgb * veil;
  vec2 q = (vUv - 0.5) * vec2(min(size.x / size.y, 1.5), min(size.y / size.x, 1.5));
  c *= 1.0 - vignette * smoothstep(0.30, 1.05, length(q));
  c = AgXToneMapping(c);
  c = pow(max(c, 0.0), vec3(1.0 / 2.05));
  c = max(c - black, 0.0) / (1.0 - black);
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c = l + (c - l) * saturation;
  c += split * mix(vec3(-0.010, -0.002, 0.014), vec3(0.008, 0.002, -0.010), smoothstep(0.15, 0.75, l)) * smoothstep(0.0, 0.12, l); // cool shade, warm light
  color = vec4(clamp(c, 0.0, 1.0), crisp); // the sharpening leaves a blurred edge alone
}`;

// Accumulation over frames. The last picture is moved to where this frame's camera sees
// the same point, held to the colours round it now, and blended with the new one.
const SETTLE = `${HEAD}${DEPTH}
uniform sampler2D tMap, tLast; uniform vec2 texel; uniform mat4 fromLast; uniform float fresh;
vec3 toY(vec3 c) { return vec3(dot(c, vec3(0.25, 0.5, 0.25)), dot(c, vec3(0.5, 0.0, -0.5)), dot(c, vec3(-0.25, 0.5, -0.25))); }
vec3 toRgb(vec3 c) { return vec3(c.x + c.y - c.z, c.x + c.z, c.x - c.y - c.z); }
vec3 last(vec2 uv) { // Catmull-Rom, or a moving camera would soften the picture frame by frame
  vec2 st = uv / texel, mid = floor(st - 0.5) + 0.5, f = st - mid;
  vec2 w0 = f * (-0.5 + f * (1.0 - 0.5 * f)), w1 = 1.0 + f * f * (-2.5 + 1.5 * f), w2 = f * (0.5 + f * (2.0 - 1.5 * f)), w3 = f * f * (-0.5 + 0.5 * f);
  vec2 w = w1 + w2, p0 = (mid - 1.0) * texel, p3 = (mid + 2.0) * texel, p = (mid + w2 / w) * texel;
  vec4 s = vec4(texture(tLast, vec2(p.x, p0.y)).rgb, 1.0) * w.x * w0.y + vec4(texture(tLast, vec2(p0.x, p.y)).rgb, 1.0) * w0.x * w.y
    + vec4(texture(tLast, p).rgb, 1.0) * w.x * w.y + vec4(texture(tLast, vec2(p3.x, p.y)).rgb, 1.0) * w3.x * w.y
    + vec4(texture(tLast, vec2(p.x, p3.y)).rgb, 1.0) * w.x * w3.y;
  return max(s.rgb / s.a, 0.0);
}
void main() {
  vec4 here = texture(tMap, vUv);
  vec3 now = toY(here.rgb);
  if (fresh > 0.999) { color = vec4(toRgb(now), here.a); return; }
  vec3 m1 = vec3(0.0), m2 = vec3(0.0); vec2 closest = vUv; float z = 2.0;
  for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
    vec2 at = vUv + vec2(x, y) * texel;
    vec3 c = toY(texture(tMap, at).rgb);
    m1 += c; m2 += c * c;
    float d = texture(tDepth, at).r;
    if (d < z) { z = d; closest = at; }
  }
  vec4 before = fromLast * vec4(closest * 2.0 - 1.0, z * 2.0 - 1.0, 1.0);
  vec2 uv = vUv + (before.xy / before.w * 0.5 + 0.5) - closest;
  m1 /= 9.0;
  vec3 dev = sqrt(max(m2 / 9.0 - m1 * m1, 0.0)) * SPREAD + 0.004;
  vec3 old = toY(last(uv));
  vec3 off = (old - m1) / dev;
  float far = max(abs(off.x), max(abs(off.y), abs(off.z)));
  if (far > 1.0) old = m1 + (old - m1) / far;
  float k = any(notEqual(uv, clamp(uv, 0.0, 1.0))) ? 1.0 : fresh;
  color = vec4(toRgb(mix(old, now, k)), here.a);
}`;

const FINISH = `${HEAD}
uniform sampler2D tMap; uniform vec2 texel; uniform float grain, sharpen, tick;
vec3 at(vec2 o) { return texture(tMap, vUv + o * texel).rgb; }
void main() {
  vec3 m = at(vec2(0)), a = at(vec2(1, 0)), b = at(vec2(-1, 0)), d = at(vec2(0, 1)), e = at(vec2(0, -1));
  float crisp = min(texture(tMap, vUv).a, min(min(texture(tMap, vUv + vec2(texel.x, 0.0)).a, texture(tMap, vUv - vec2(texel.x, 0.0)).a), min(texture(tMap, vUv + vec2(0.0, texel.y)).a, texture(tMap, vUv - vec2(0.0, texel.y)).a)));
  // Contrast adaptive sharpening (after AMD FidelityFX CAS): strong where the picture is
  // soft, weak where an edge already uses the range, so it cannot draw an outline.
  vec3 low = min(m, min(min(a, b), min(d, e))), high = max(m, max(max(a, b), max(d, e)));
  vec3 w = -sqrt(clamp(min(low, 1.0 - high) / max(high, 0.001), 0.0, 1.0)) * sharpen * crisp;
  vec3 c = clamp((m + (a + b + d + e) * w) / (1.0 + 4.0 * w), low - 0.006, high + 0.006); // no ring round an edge
  // The glass is not perfect: red and blue part a little towards the corners.
  vec2 off = (vUv - 0.5) * dot(vUv - 0.5, vUv - 0.5) * 0.0013;
  c.r += texture(tMap, vUv + off).r - m.r;
  c.b += texture(tMap, vUv - off).b - m.b;
  // Grain: two scales. It lives in the shadows and mid tones, and a clipped white has none.
  // A little of it differs between the three colours, as on a sensor.
  vec2 p = gl_FragCoord.xy + tick * vec2(37.0, 17.0);
  float coarse = fract(sin(dot(floor(p / 1.6), vec2(39.346, 11.135))) * 24634.63) - 0.5;
  vec3 fine = fract(sin(vec3(dot(p, vec2(12.9898, 78.233)), dot(p, vec2(63.7264, 10.873)), dot(p, vec2(36.471, 52.194)))) * 43758.5453) - 0.5;
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  vec3 g = coarse + mix(vec3(fine.g), fine, 0.35);
  color = vec4(c + g * grain * 1.25 * sqrt(max(1.0 - l, 0.0)) * (0.35 + 0.65 * smoothstep(0.0, 0.25, l)), 1.0);
}`;

/** Halton numbers: where inside its pixel each frame looks. */
const halton = (i, base) => { let f = 1; let r = 0; for (let n = i; n > 0; n = Math.floor(n / base)) { f /= base; r += f * (n % base); } return r; };
const JITTER = Array.from({ length: 16 }, (_, i) => [halton(i + 1, 2) - 0.5, halton(i + 1, 3) - 0.5]);

export class Film {
  constructor(renderer, tier) {
    this.renderer = renderer;
    this.tier = tier;
    this.stage = new Scene();
    this.camera = new OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.quad = new Mesh(new PlaneGeometry(2, 2));
    this.quad.frustumCulled = false;
    this.stage.add(this.quad);
    this.look = { exposure: 1.11, look: 1.24, saturation: 1.05, black: 0, vignette: 0.2, split: 0, grain: 0.015, occlusion: 1, glow: 0.22, veil: 0.03, sharpen: 0.15 };
    this.targets = [];
    this.frame = 0;
    this.shared = { seed: { value: 0 }, unproject: { value: new Matrix4() }, clip: { value: new Vector2() }, tDepth: { value: null } };
    const pass = (fragmentShader, uniforms, defines = {}) => new RawShaderMaterial({
      glslVersion: GLSL3, vertexShader: VERTEX, fragmentShader, defines, blending: NoBlending, depthTest: false, depthWrite: false,
      uniforms: { ...this.shared, ...Object.fromEntries(Object.entries(uniforms).map(([k, v]) => [k, { value: v }])) },
    });
    this.passes = {
      occlusion: pass(OCCLUSION, { texel: new Vector2(), scale: 1, sunlit: 0, project: new Matrix4(), toSun: new Vector3(), taps: 14 }),
      mist: pass(MIST, {
        world: new Matrix4(), shadowMatrix: new Matrix4(), tShadow: null, tNoise: noiseTexture(), sunBox: 0.5, steps: 30, eye: new Vector3(), mist: 0, time: 0,
        tint: new Vector3(), glow: new Vector3(), toSun: new Vector3(-0.72, 0.56, -0.31).normalize(),
      }),
      tidy: pass(TIDY, { tMap: null, tGuide: null, texel: new Vector2() }),
      combine: pass(COMBINE, { tScene: null, tOcclusion: null, tMist: null, lens: new Vector4(), occlusion: 1, room: 1, size: new Vector2() }),
      halve: pass(HALVE, { tMap: null, texel: new Vector2(), side: 1 }),
      behind: pass(BEHIND, { tMap: null, texel: new Vector2(), reach: 20, dense: 170 }),
      before: pass(BEFORE, { tMap: null, texel: new Vector2(), reach: 20, dense: 170 }),
      smooth: pass(SMOOTH, { tMap: null, texel: new Vector2(), front: 0 }),
      glow: pass(GLOW, { tMap: null, texel: new Vector2(), floorLevel: 0 }),
      develop: pass(DEVELOP, {
        tSharp: null, tBehind: null, tBefore: null, tGlow: null, tVeil: null, veil: 0, bokeh: 1, roomBlur: 10, glow: 0.1, look: 1.2, saturation: 1, black: 0, vignette: 0, split: 0, size: new Vector2(), toneMappingExposure: 1.25,
      }),
      settle: pass(SETTLE, { tMap: null, tLast: null, texel: new Vector2(), fromLast: new Matrix4(), fresh: 1 }, { SPREAD: '1.6' }),
      finish: pass(FINISH, { tMap: null, texel: new Vector2(), grain: 0.02, sharpen: 0.3, tick: 0 }),
    };
  }

  /** One mesh for every pass, to compile them together. */
  quads() {
    return Object.values(this.passes).map((material) => new Mesh(this.quad.geometry, material));
  }

  setSize(width, height) {
    this.free();
    const make = (w, h, options = {}) => {
      const t = new WebGLRenderTarget(Math.max(1, Math.round(w)), Math.max(1, Math.round(h)), {
        type: HalfFloatType, format: RGBAFormat, minFilter: LinearFilter, magFilter: LinearFilter,
        wrapS: ClampToEdgeWrapping, wrapT: ClampToEdgeWrapping, depthBuffer: false, ...options,
      });
      this.targets.push(t);
      return t;
    };
    this.width = width;
    this.height = height;
    const depthTexture = new DepthTexture(width, height, UnsignedIntType);
    depthTexture.minFilter = NearestFilter;
    depthTexture.magFilter = NearestFilter;
    this.scene = make(width, height, { depthBuffer: true, depthTexture });
    const [hw, hh] = [width / 2, height / 2];
    this.a = make(hw, hh);
    this.b = make(hw, hh);
    this.occlusion = make(hw, hh);
    this.mist = make(hw, hh);
    this.full = make(width, height);
    this.sharp = make(width / 4, height / 4);
    this.behind = make(hw, hh);
    this.before = make(hw, hh);
    this.glowA = make(width / 8, height / 8);
    this.glowB = make(width / 8, height / 8);
    [this.veilA, this.veilB] = [0, 1].map(() => make(width / 32, height / 32));
    this.ldr = make(width, height);
    this.last = [make(width, height), make(width, height)];
    // New targets are empty: the mist has to be drawn again and the accumulation starts over.
    this.hadMist = undefined;
    this.settled = 0;
  }

  free() {
    this.targets.forEach((t) => t.dispose());
    if (this.scene) this.scene.depthTexture.dispose();
    this.targets = [];
  }

  run(name, target, values) {
    const material = this.passes[name];
    for (const [key, value] of Object.entries(values)) material.uniforms[key].value = value;
    const { texel } = material.uniforms;
    const map = values.tMap;
    if (texel && !values.texel) {
      if (map) texel.value.set(1 / map.image.width, 1 / map.image.height);
      else texel.value.set(2 / this.width, 2 / this.height);
    }
    this.quad.material = material;
    this.renderer.setRenderTarget(target);
    this.renderer.render(this.stage, this.camera);
  }

  /** `lens`: focus distance in metres and aperture diameter in metres. */
  render(scene, camera, { focus, aperture, room = aperture, cap = 0.0165, mist = 0, time = 0, sun }) {
    const { renderer, look, tier, shared } = this;
    this.frame += 1;
    shared.seed.value = this.frame % 64;
    // World to screen without the shift inside the pixel, for the accumulation.
    const steady = (this.steady || (this.steady = new Matrix4())).multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    const lens = camera.projectionMatrix.elements;
    const [jx, jy] = JITTER[this.frame % JITTER.length];
    const [e8, e9] = [lens[8], lens[9]];
    lens[8] += (2 * jx) / this.width;
    lens[9] += (2 * jy) / this.height;
    camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();

    renderer.setRenderTarget(this.scene);
    renderer.clear();
    renderer.render(scene, camera);

    shared.tDepth.value = this.scene.depthTexture;
    shared.unproject.value.copy(camera.projectionMatrixInverse);
    shared.clip.value.set(camera.near, camera.far);
    const scale = lens[5] / 2; // image heights per metre, 1 m away

    const { toSun, project } = this.passes.occlusion.uniforms;
    if (sun) toSun.value.copy(sun.position).sub(sun.target.position).transformDirection(camera.matrixWorldInverse);
    project.value.copy(camera.projectionMatrix);
    this.run('occlusion', this.a, { taps: tier.occlusion, scale, sunlit: sun ? Math.min(1, sun.intensity / 2.5) : 0 });
    this.run('tidy', this.occlusion, { tMap: this.a.texture, tGuide: this.a.texture });
    const mistNow = mist > 0.001 && Boolean(sun?.shadow.map);
    if (mistNow || this.hadMist !== mistNow) {
      const { tint, glow } = this.passes.mist.uniforms;
      if (sun) {
        tint.value.set(0.30, 0.32, 0.355).multiplyScalar(scene.environmentIntensity);
        glow.value.set(sun.color.r, sun.color.g, sun.color.b).multiplyScalar(sun.intensity * 0.24);
      }
      this.run('mist', this.b, {
        world: camera.matrixWorld, eye: camera.position, mist: mistNow ? mist : 0, time, steps: tier.steps, sunBox: sun ? sun.shadow.camera.right * 2 : 0.5,
        ...(mistNow && { tShadow: sun.shadow.map.depthTexture || sun.shadow.map.texture, shadowMatrix: sun.shadow.matrix }),
      });
      this.run('tidy', this.mist, { tMap: this.b.texture, tGuide: this.a.texture });
      this.hadMist = mistNow;
    }
    // Blur at infinity, as a radius in pixels of the full frame.
    const limit = this.height * 0.034;
    const behind = this.height * cap;
    const infinity = (aperture * scale * this.height) / focus / 2;
    const { combine, develop, settle } = this.passes;
    this.run('combine', this.full, {
      tScene: this.scene.texture, tOcclusion: this.occlusion.texture, tMist: this.mist.texture, size: combine.uniforms.size.value.set(this.width, this.height),
      lens: combine.uniforms.lens.value.set(infinity, focus, limit, behind), occlusion: look.occlusion, room: room / aperture,
    });
    this.run('halve', this.a, { tMap: this.full.texture, side: 1 });
    this.run('halve', this.b, { tMap: this.full.texture, side: -1 });
    if (tier.bokeh) {
      this.run('behind', this.behind, { tMap: this.a.texture, reach: behind / 2, dense: tier.taps });
      this.run('before', this.before, { tMap: this.b.texture, reach: limit / 2, dense: tier.taps });
      this.run('smooth', this.a, { tMap: this.behind.texture, front: 0 });
      this.run('smooth', this.b, { tMap: this.before.texture, front: 1 });
    }
    const v = this.v || (this.v = new Vector2());
    this.run('halve', this.sharp, { tMap: this.full.texture, side: 0, texel: v.set(2 / this.width, 2 / this.height) }); // a quarter, for the glow
    this.run('glow', this.glowA, { tMap: this.sharp.texture, texel: v.set(8 / this.width, 0), floorLevel: 2.4 });
    this.run('glow', this.glowB, { tMap: this.glowA.texture, texel: v.set(0, 8 / this.height), floorLevel: 0 });
    // Twice more over the same small picture, for a halo wide enough not to look like a filter.
    for (const step of [16, 28]) {
      this.run('glow', this.glowA, { tMap: this.glowB.texture, texel: v.set(step / this.width, 0), floorLevel: 0 });
      this.run('glow', this.glowB, { tMap: this.glowA.texture, texel: v.set(0, step / this.height), floorLevel: 0 });
    }
    // The veil: a bright window scatters a little of its light over the whole picture.
    const wide = Math.max(this.width, this.height) / 1440; // a sigma of about a twentieth of the width
    this.run('glow', this.veilA, { tMap: this.sharp.texture, texel: v.set((34 * wide) / this.width, 0), floorLevel: 0.9 });
    this.run('glow', this.veilB, { tMap: this.veilA.texture, texel: v.set(0, (34 * wide) / this.height), floorLevel: 0 });
    this.run('glow', this.veilA, { tMap: this.veilB.texture, texel: v.set((40 * wide) / this.width, 0), floorLevel: 0 });
    this.run('glow', this.veilB, { tMap: this.veilA.texture, texel: v.set(0, (40 * wide) / this.height), floorLevel: 0 });
    this.run('develop', this.ldr, {
      tVeil: this.veilB.texture, veil: look.veil,
      tSharp: this.full.texture, tBehind: tier.bokeh ? this.a.texture : this.sharp.texture, tBefore: this.b.texture, tGlow: this.glowB.texture, bokeh: tier.bokeh ? 1 : 0,
      roomBlur: Math.min((infinity * room) / aperture, behind),
      look: look.look, saturation: look.saturation, black: look.black, vignette: look.vignette, split: look.split, glow: look.glow, toneMappingExposure: look.exposure,
      size: develop.uniforms.size.value.set(this.width, this.height),
    });

    const { fromLast } = settle.uniforms;
    fromLast.value.copy(this.previous || steady).multiply(camera.matrixWorld).multiply(camera.projectionMatrixInverse);
    this.settled += 1;
    this.last.reverse();
    this.run('settle', this.last[0], { tMap: this.ldr.texture, tLast: this.last[1].texture, fresh: Math.max(1 / this.settled, this.patience || 0.07) });
    this.previous = (this.previous || new Matrix4()).copy(steady);
    this.run('finish', null, { tMap: this.last[0].texture, grain: look.grain, sharpen: look.sharpen, tick: Math.floor(time * 18) % 97 });

    lens[8] = e8;
    lens[9] = e9;
    camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
  }

  dispose() {
    this.free();
    Object.values(this.passes).forEach((m) => m.dispose());
    this.quad.geometry.dispose();
  }
}
