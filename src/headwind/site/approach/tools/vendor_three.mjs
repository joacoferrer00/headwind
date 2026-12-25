// Vendor three.js for the approach page: one tree-shaken, minified ES module with
// the renderer, the glTF and EXR loaders and the meshopt decoder.
//
//   node tools/vendor_three.mjs <folder that holds three/ and rolldown/ (a node_modules)>
//
// three 0.188 ships no minified build. Upstream is 2.2 MB for the library plus 330 KB
// for the loaders; the bundle is a third of that. Run it again only to upgrade three
// or to use a class that is missing from EXPORTS. The page itself has no build step.
import { copyFileSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const EXPORTS = [
  'ACESFilmicToneMapping', 'AdditiveBlending', 'BackSide', 'BasicShadowMap', 'Box3', 'BoxGeometry', 'BufferAttribute',
  'BufferGeometry', 'CanvasTexture', 'CatmullRomCurve3', 'ClampToEdgeWrapping', 'Color', 'CylinderGeometry', 'DepthTexture',
  'DirectionalLight', 'DoubleSide', 'DynamicDrawUsage', 'EquirectangularReflectionMapping', 'Euler', 'ExtrudeGeometry',
  'FloatType', 'GLSL3', 'Group', 'HalfFloatType', 'InstancedMesh', 'LinearFilter', 'LinearSRGBColorSpace', 'Matrix4', 'Mesh',
  'MeshBasicMaterial', 'MeshPhysicalMaterial', 'MeshStandardMaterial', 'NearestFilter', 'NoBlending', 'NoToneMapping',
  'Object3D', 'OrthographicCamera', 'PMREMGenerator', 'PerspectiveCamera', 'PlaneGeometry', 'PointLight', 'Quaternion',
  'RawShaderMaterial', 'RepeatWrapping', 'RGBAFormat', 'SRGBColorSpace', 'Scene', 'ShaderChunk', 'Shape', 'SphereGeometry',
  'SpotLight', 'TubeGeometry', 'UnsignedByteType', 'UnsignedIntType', 'Vector2', 'Vector3', 'Vector4', 'WebGLRenderTarget',
  'WebGLRenderer',
];

const BANNER_OF = (version) => `/*! three.js ${version}, MIT, https://github.com/mrdoob/three.js (LICENSE). Includes fflate (MIT) and meshoptimizer (MIT). Built by tools/vendor_three.mjs. */`;

const modules = process.argv[2] && path.resolve(process.argv[2]);
if (!modules) {
  console.error('usage: node tools/vendor_three.mjs <node_modules>');
  process.exit(2);
}
const three = path.join(modules, 'three');
const vendor = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'vendor');
const { version } = JSON.parse(readFileSync(path.join(three, 'package.json'), 'utf8'));
const { rolldown } = await import(pathToFileURL(path.join(modules, 'rolldown', 'dist', 'index.mjs')).href);

const work = mkdtempSync(path.join(tmpdir(), 'headwind-three-'));
const entry = path.join(work, 'entry.js');
writeFileSync(entry, `
export { ${EXPORTS.join(', ')} } from 'three';
export { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
export { EXRLoader } from 'three/addons/loaders/EXRLoader.js';
export { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
`);
const bundle = await rolldown({
  input: entry,
  resolve: {
    alias: {
      'three/addons': path.join(three, 'examples', 'jsm'),
      three: path.join(three, 'build', 'three.module.js'),
    },
  },
});
const { output } = await bundle.generate({
  format: 'esm',
  minify: true,
  comments: false,
});
writeFileSync(path.join(vendor, 'three.bundle.js'), `${BANNER_OF(version)}\n${output[0].code}`);
rmSync(work, { recursive: true });
copyFileSync(path.join(three, 'LICENSE'), path.join(vendor, 'LICENSE'));
writeFileSync(path.join(vendor, 'VERSION'), `three@${version}\n`);
