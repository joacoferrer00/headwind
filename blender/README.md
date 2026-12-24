# Scene assets

Python scripts that build every 3D model, texture and still of the approach scene: an airliner, a scale ruler, a sheet of drafting paper, a desk and a few props.

## Rebuild everything

```bash
python blender/build_all.py
```

Requirements: Blender 5.3.1, and Python 3.11 with `numpy` and `Pillow`. Blender is looked up in the `BLENDER` environment variable, then on the `PATH`, then in `~/tools/blender/blender-5.3.1-windows-x64/`. The portable zip from https://download.blender.org/release/ is enough, nothing has to be installed.

A full run takes about 12 minutes on a four-core laptop, nearly all of it in the three Cycles renders. Single steps can be named:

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
| `env` | `build_env.py` | `studio_window_1k.exr` |
| `oak` | `build_all.py` | `oak.webp`, the oak colour map alone at a small size, for the landing page |
| `render` | `render.py` | Stills under `.plans/next-level/approach-shots/blender/` (`wide`, `close`, `plan`, and the check views `nose`, `props`, `detail`, `head`) |
| `poster` | `build_all.py` | `poster.webp`: the aircraft parked on the paper, with no laps, so that the still shows no figure |

Run `airliner` after `textures` whenever the airliner maps change, because the occlusion bake finishes the `fuselage_orm` and `wings_orm` maps. Runtime files go to `src/headwind/site/approach/assets/`. Downloads, raw textures and `.blend` files go to a `headwind-blender` folder in the system temp folder (`HEADWIND_BLENDER_WORK` overrides it) and can be deleted.

## Scale and axes

The scene is in metres at desk size: the ruler is 0.300 m tall and the sheet is A2 (0.594 x 0.420 m). `paths.py` holds the shared dimensions in millimetres.

- Ruler: the 0 tick is 30 mm above the foot and one minute is 20 mm, so minute `m` is at `0.030 + 0.020 * m` m.
- Aircraft: 1:350, modelled in real metres in `airframe.py` (37.6 m long, 35.4 m span) and scaled on export.
- Laps: 78 mm radius (`LAP_RADIUS`), which is also the circle drawn on the paper.
- Blender is Z up, the exported files are Y up. Blender `(x, y, z)` becomes `(x, z, -y)`.

## Naming

Objects are `Thing` or `Thing_Part`, materials are `Thing_Surface`. `airframe.py` describes the aircraft once, as plain numpy, and both the mesh and the texture scripts read it. That keeps every window, door and panel line in register with the surface.
