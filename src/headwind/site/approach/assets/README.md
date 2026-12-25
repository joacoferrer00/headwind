# Runtime assets of the approach scene

Built by `blender/build_all.py` (see `blender/README.md`). Do not edit by hand. Third-party sources are in `LICENSES.md`.

The hero loads everything but `desk.glb`, and `paper_small.glb` and `probe_small.exr` in place of the full ones.

| File | Size | Nodes | Pivot |
|---|---|---|---|
| `airliner.glb` | 964 KB | `Airliner` > `Airliner_Body`, `Airliner_Fan_L`, `Airliner_Fan_R`, `Airliner_Gear` | Fuselage centre line above the wing. Nose towards +Z, up +Y, left wing towards +X |
| `ruler.glb` | 206 KB | `Ruler` | Centre of the foot. One face looks towards +Z |
| `paper.glb` | 954 KB | `Paper` | The point where the ruler stands, on the desk surface. The sheet runs x -0.330 to 0.264, z -0.190 to 0.230 |
| `paper_small.glb` | 389 KB | `Paper` with both textures at half size, for the hero | As `paper.glb` |
| `desk.glb` | 826 KB | `Desk` | Desk surface at y = 0. 1.70 x 0.95 m, 32 mm thick |
| `props.glb` | 142 KB | `InkBottle` (`_Glass`, `_Ink`, `_Label`, `_Cap`), `Sharpener` (`_Body`, `_Blade`), `Pencil`, `EraserCrumbs` (`Crumb_0` to `Crumb_4`) | Centre of the foot of each prop, all at the origin: place each one |
| `oak.webp` | 52 KB | Colour of the oak alone, for the desk of the landing page | |
| `probe.exr` | 494 KB | What an object on the set sees around it, 1024 x 512, for light and reflections | |
| `probe_small.exr` | 157 KB | The same at half size, for the hero | |
| `backdrop.webp` | 88 KB | The room behind the set, eight bits on a logarithmic scale | |
| `light_paper_*.webp`, `light_desk_*.webp` | 40 KB | Irradiance on sheet and desk, `sun` per unit of sun and `sky` from the room and the card, stored as a square root | |
| `bake.json` | 1 KB | Place, range and scale of the baked files | |
| `poster.webp` | 37 KB | 1280 x 720 still, static fallback: the first frame of the page: the whole ruler, the aircraft parked and no lap, so it states no reading | |

## Units

Metres at desk size. The ruler is 0.300 m tall, the 0 tick is at y = 0.030 and one minute is 0.020 m. The axis goes from 0 to 12, and each numeral stands on the line of its graduation. The aircraft is 0.107 m long with a 0.101 m span. A lap has a radius of 0.078 m, which is the circle drawn on the paper; at that radius the inner wing clears the ruler. The top of the paper is at y = 0.0004.

The older procedural scene used units of about 40 mm. Either scale these files by 25, or move the scene to metres and set the camera near plane to about 0.01.

`Airliner_Fan_L` and `Airliner_Fan_R` turn about their local Z axis. `Airliner_Gear` is the lowered landing gear: hide it in flight, show it for the runway. With the gear down the wheels are 11.2 mm below the pivot.

## Loading

The files need `EXT_meshopt_compression` and `EXT_texture_webp`. All of them were loaded in three.js 0.188.0. From `three/addons`: `loaders/GLTFLoader.js`, `loaders/EXRLoader.js`, `libs/meshopt_decoder.module.js`, plus the local files these import.

```js
const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
const ruler = (await loader.loadAsync('./assets/ruler.glb')).scene;

const env = await new EXRLoader().loadAsync('./assets/probe.exr');
env.mapping = THREE.EquirectangularReflectionMapping;
scene.environment = env;
```

## Materials

| Material | Maps |
|---|---|
| `Airliner_Fuselage`, `Airliner_Wings` | Base colour, normal, and one packed map: R occlusion, G roughness, B metalness. The fuselage also has clearcoat |
| `Airliner_PolishedMetal`, `_Titanium`, `_HotSection`, `_Duct`, `_Dark`, `_Rubber`, `_WhitePaint`, `_LightRed`, `_LightGreen` | Plain values. The two lights are emissive |
| `Ruler_Face` | Base colour, normal, packed G roughness, B metalness. 512 x 4096 px |
| `Ruler_Flute`, `Ruler_Aluminium` | Tiled brushed normal and roughness. Change `Ruler_Flute.color` to tell two rulers apart |
| `Paper_Sheet` | Base colour 4096 x 2896 with the pencil drawing on it. The fibre normal map tiles through `KHR_texture_transform`. For a blank sheet, remove `map` and set the colour to linear (0.80, 0.775, 0.705) |
| `Desk_Oak` | Base colour 2k, normal 1k, packed roughness and metalness 1k |
| `Bottle_Glass` | Transmission, no roughness. It costs an extra render pass, so the page replaces it with the shader in `js/bottle.js` |
| `Bottle_Ink`, `Bottle_InkSurface`, `Bottle_Label`, `Bottle_LabelRule`, `Bottle_Cap`, `Sharpener_*`, `Pencil_*`, `Eraser_Crumb` | Plain values, except `Sharpener_Alloy` (tiled brushed maps) |

The paper fibre is tuned for the wide view. For shots closer than about 0.2 m, lower `normalScale` of `Paper_Sheet` to about 0.5.

The engine intakes are open tubes: without a tight shadow map or screen-space occlusion they look too bright inside.

Set `anisotropy` to 8 or more on the maps of the ruler, the paper and the desk.

The ink trail is not a file, because its length comes from the data. In the stills it is a tube of 1.05 mm radius with slow variations of about 10% and a few beads up to 1.8 mm, colour linear (0.006, 0.024, 0.115), roughness 0.06, clearcoat 1. Where it meets the paper it becomes a flat bead 3.5 mm wide and 0.26 mm high.

## Renderer settings that match the stills

- `AgXToneMapping` with exposure 1.11 and the look of `js/post.js`, which is fitted to Blender's medium high contrast.
- `scene.environmentIntensity` 1 with `probe.exr` and no rotation: the bake already holds the turned room, the card and the sunlit sheet.
- Sun: `DirectionalLight(0xffe6c7, 6)` at (-0.72, 0.56, -0.31). Values of its shadow camera are in `js/stage.js`.
- Ambient occlusion in screen space with a radius of 5 to 15 mm, for the contact between ruler, props and paper.
- Depth of field sells the miniature. Stills: 57 mm lens (vertical field of view 20 degrees), camera at (0.24, 0.385, 0.93), target (0.014, 0.134, 0), f/5.6.
