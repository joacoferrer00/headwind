# Scene assets

Python scripts that build every 3D model, texture and still of the approach scene: an airliner, a scale ruler, a sheet of drafting paper, a desk and a few props.

## Rebuild everything

```bash
python blender/build_all.py
```

Requirements: Blender 5.3.1, and Python 3.11 with `numpy` and `Pillow`. Blender is looked up in the `BLENDER` environment variable, then on the `PATH`, then in `~/tools/blender/blender-5.3.1-windows-x64/`. The portable zip from https://download.blender.org/release/ is enough, nothing has to be installed.

A full run takes about 30 minutes on a four-core laptop, nearly all of it in Cycles. No single bake or render runs longer than about four minutes. Single steps can be named:

```bash
python blender/build_all.py airliner            # one model
python blender/build_all.py textures -- ruler   # one texture function
python blender/build_all.py render -- wide --samples 128 --scale 100
```

| Step | Script | Result |
|---|---|---|
| `fetch` | `fetch_sources.py` | Downloads the CC0 oak and panorama files and checks their hashes |
| `textures` | `make_textures.py` | Draws the airliner, ruler and paper maps |
| `airliner` | `build_airliner.py` | `airliner.glb`, with ambient occlusion baked into the textures |
| `ruler` | `build_ruler.py` | `ruler.glb` |
| `deskset` | `build_deskset.py` | `paper.glb`, `desk.glb`, `props.glb` |
| `sheet` | `build_all.py` | `paper_small.glb`: the sheet with its textures at half size, for the landing page |
| `light` | `bake.py` | `light_paper_*.webp`, `light_desk_*.webp`: the light on sheet and desk, sun and sky apart |
| `probe` | `bake.py` | `probe.exr`: what the aircraft sees around it |
| `small` | `bake.py` | `probe_small.exr`: the probe at half size, for the landing page |
| `plate` | `bake.py` | `backdrop.webp`: the room behind the set, from the 4k panorama |
| `oak` | `build_all.py` | `oak.webp`, the oak colour map alone at a small size, for the landing page |
| `render` | `render.py` | Stills under `.plans/next-level/approach-shots/blender/` (`wide`, `close`, `plan`, and the check views `nose`, `props`, `detail`, `head`) |
| `poster` | `render.py` | `poster.png` beside the stills: the opening view of the page in Cycles, to compare the page with. The published `poster.webp` is a frame of the page itself (see the README of the page) |

Run `airliner` after `textures` whenever the airliner maps change, because the occlusion bake finishes the `fuselage_orm` and `wings_orm` maps. Runtime files go to `src/headwind/site/approach/assets/`. Downloads, raw textures and `.blend` files go to a `headwind-blender` folder in the system temp folder (`HEADWIND_BLENDER_WORK` overrides it) and can be deleted.

## Scale and axes

The scene is in metres at desk size: the ruler is 0.300 m tall and the sheet is A2 (0.594 x 0.420 m). `paths.py` holds the shared dimensions in millimetres.

- Ruler: the 0 tick is 30 mm above the foot and one minute is 20 mm, with the numeral standing on its tick, so minute `m` is at `0.030 + 0.020 * m` m.
- Aircraft: 1:350, modelled in real metres in `airframe.py` (37.6 m long, 35.4 m span) and scaled on export.
- Laps: 78 mm radius (`LAP_RADIUS`), which is also the circle drawn on the paper.
- Blender is Z up, the exported files are Y up. Blender `(x, y, z)` becomes `(x, z, -y)`.

## Naming

Objects are `Thing` or `Thing_Part`, materials are `Thing_Surface`. `airframe.py` describes the aircraft once, as plain numpy, and both the mesh and the texture scripts read it. That keeps every window, door and panel line in register with the surface.

## Two copies of the set

The bakes hold the shadows of the bottle, the pencil, the sharpener and the crumbs. `LIVE` in `paths.py` says where these lie and has to match `SET.props` in `js/encoding.js`. After a change of either, run `light probe poster`.
