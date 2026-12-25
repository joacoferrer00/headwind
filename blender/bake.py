"""Bake the light of the Cycles set into files that the page can use.

usage: blender -b --python bake.py -- [light] [probe] [small] [plate] [--seconds N]

light   Light maps of the sheet and of the desk, seen straight from above: what the sun gives
        (with the shadows of the bottle, the pencil, the sharpener and the crumbs) and what the
        room and the white card give (with the main ruler standing in it). `light_*.webp`.
probe   What an object on the set sees around it: room, card, sunlit sheet and desk. `probe.exr`.
small   The probe at half size, for the landing page. `probe_small.exr`.
plate   The part of the room behind the set, from the 4k panorama, for the backdrop. `backdrop.webp`.

How each file is to be read is written to `bake.json`. One Cycles render at a time, each
stopped after `--seconds` (default 210).
"""

import json
import math

import bpy
import numpy as np
import paths as P
import render

STEPS = [a for a in render.args if a in ("light", "probe", "small", "plate")] or [
    "light",
    "probe",
    "small",
    "plate",
]
INFO = P.ASSETS / "bake.json"
# x0, y0, x1 in metres of the Blender set (y is minus the z of the page), and the width in pixels.
# The height follows from the shape.
MAPS = {
    "paper": ((-0.340, -0.240, 0.274, 0.200), 1536),
    "desk": ((-0.880, -0.640, 0.820, 0.526), 1024),
}
SUN_PEAK = 1.5  # the sun maps hold irradiance per unit of sun, 0 to this
PROBE_AT = (-0.05, -0.075, 0.10)  # where the aircraft comes to rest, give or take
# The backdrop: degrees left and right of straight ahead (the far side of the desk) and up and down.
PLATE = {"yaw": (-84.0, 36.0), "pitch": (-40.0, 30.0), "per_degree": 11.0}
PLATE_RANGE = (0.004, 16.0)  # radiance stored on a logarithmic scale between these


def note(key, value):
    """Adds one entry to bake.json."""
    info = json.loads(INFO.read_text()) if INFO.exists() else {}
    info[key] = value
    INFO.write_text(json.dumps(info, indent=1) + "\n")


def pixels(image):
    w, h = image.size
    a = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(h, w, 4)


def save_webp(name, rgb, quality):
    """Writes values of 0 to 1 as they are, eight bits each."""
    h, w = rgb.shape[:2]
    im = bpy.data.images.new(name, w, h, alpha=False)
    im.colorspace_settings.name = "Non-Color"
    im.pixels.foreach_set(
        np.dstack([np.clip(rgb, 0, 1), np.ones((h, w, 1), np.float32)])
        .astype(np.float32)
        .ravel()
    )
    im.filepath_raw, im.file_format = str(P.ASSETS / name), "WEBP"
    im.save(quality=quality)
    bpy.data.images.remove(im)
    return (P.ASSETS / name).stat().st_size


def white_to_the_camera():
    """Every surface answers the camera as white chalk and everything else as itself.

    What the camera then sees is the light that falls on a surface, with the true colours in
    whatever that light bounced off before.
    """
    for m in bpy.data.materials:
        if not m.use_nodes:
            continue
        nt = m.node_tree
        out = next(
            (n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output),
            None,
        )
        if not out or not out.inputs["Surface"].links:
            continue
        own = out.inputs["Surface"].links[0].from_socket
        mix = nt.nodes.new("ShaderNodeMixShader")
        path = nt.nodes.new("ShaderNodeLightPath")
        chalk = nt.nodes.new("ShaderNodeBsdfDiffuse")
        chalk.inputs["Color"].default_value = (1, 1, 1, 1)
        nt.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
        nt.links.new(own, mix.inputs[1])
        nt.links.new(chalk.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])


def from_above(sc, bounds, width):
    x0, y0, x1, y1 = bounds
    height = round(width * (y1 - y0) / (x1 - x0))
    cam = bpy.data.objects.get("Above") or bpy.data.objects.new(
        "Above", bpy.data.cameras.new("Above")
    )
    if cam.name not in sc.collection.objects:
        sc.collection.objects.link(cam)
    cam.data.type, cam.data.ortho_scale = "ORTHO", x1 - x0
    cam.data.clip_start, cam.data.clip_end = 0.01, 5
    cam.location, cam.rotation_euler = ((x0 + x1) / 2, (y0 + y1) / 2, 1.5), (0, 0, 0)
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = width, height
    sc.render.resolution_percentage = 100
    # the page reads the maps by place on the desk, so it gets the true edges
    return [x0, (y0 + y1) / 2 - (x1 - x0) * height / width / 2, x1, None, width, height]


def render_exr(sc, name):
    s = sc.render.image_settings
    s.file_format, s.color_mode, s.color_depth = "OPEN_EXR", "RGB", "32"
    sc.render.filepath = str(P.WORK / f"{name}.exr")
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(sc.render.filepath, check_existing=False)
    a = pixels(im)[..., :3].copy()
    bpy.data.images.remove(im)
    return a


def light():
    for kind in ("sun", "sky"):
        sc = render.scene(
            live=True, aircraft=False, ink=False, rulers=kind == "sky", window=False
        )
        white_to_the_camera()
        c = sc.cycles
        c.samples, c.adaptive_threshold, c.max_bounces = (
            (48, 0.01, 3) if kind == "sun" else (320, 0.01, 4)
        )
        if kind == "sun":
            bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
            bg.inputs[1].default_value = 0
            bpy.data.objects["FillCard"].hide_render = True
        else:
            bpy.data.objects["Sun"].hide_render = True
        for o in sc.objects:
            if o.type in ("MESH", "CURVE"):
                o.visible_camera = o.name in ("Paper", "Desk")
        for name, (bounds, width) in MAPS.items():
            # under the sheet the desk is dark, also where a lifted corner lets the camera of the page look in
            bpy.data.objects["Paper"].visible_camera = name == "paper"
            box = from_above(sc, bounds, width)
            box[3] = box[1] + (box[2] - box[0]) * box[5] / box[4]
            a = render_exr(sc, f"light_{name}_{kind}") * math.pi  # irradiance
            if kind == "sun":
                a /= np.array(P.SUN_COLOUR, np.float32) * P.SUN_STRENGTH
                peak = SUN_PEAK
            else:
                peak = float(np.ceil(np.percentile(a, 99.9) * 1.15 * 4) / 4)
            file = f"light_{name}_{kind}.webp"
            size = save_webp(file, np.sqrt(np.clip(a / peak, 0, 1)), 90)
            # x0, z0, x1, z1 on the page: z runs the other way, so the far edge comes first
            entry = {
                "file": file,
                "box": [
                    round(box[0], 5),
                    round(-box[3], 5),
                    round(box[2], 5),
                    round(-box[1], 5),
                ],
                "peak": peak,
                "mean": [round(float(v), 4) for v in a.reshape(-1, 3).mean(0)],
            }
            note(f"{name}_{kind}", entry)
            print("baked", file, size, entry)


def probe():
    sc = render.scene(live=True, aircraft=False, ink=False)
    for o in sc.objects:
        if o.name.startswith(("Ruler", "Crumb")):
            o.visible_camera = False
    cam = bpy.data.objects.new("Probe", bpy.data.cameras.new("Probe"))
    sc.collection.objects.link(cam)
    cam.data.type, cam.data.clip_start = "PANO", 0.002
    cam.data.panorama_type = "EQUIRECTANGULAR"
    # this turn puts the picture in the order in which three.js reads a panorama
    cam.location, cam.rotation_euler = (
        PROBE_AT,
        (math.radians(90), 0, math.radians(-90)),
    )
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 1024, 512
    sc.render.resolution_percentage = 100
    sc.cycles.samples, sc.cycles.adaptive_threshold = 160, 0.02
    s = sc.render.image_settings
    s.file_format, s.color_mode, s.color_depth, s.exr_codec = (
        "OPEN_EXR",
        "RGB",
        "16",
        "DWAA",
    )
    sc.render.filepath = str(P.ASSETS / "probe.exr")
    bpy.ops.render.render(write_still=True)
    note("probe", {"file": "probe.exr", "at": [PROBE_AT[0], PROBE_AT[2], -PROBE_AT[1]]})
    print("baked probe.exr", (P.ASSETS / "probe.exr").stat().st_size)


def small():
    """The probe again with a quarter of the pixels: the landing page has a budget of its own."""
    im = bpy.data.images.load(str(P.ASSETS / "probe.exr"), check_existing=False)
    im.scale(512, 256)
    s = bpy.context.scene.render.image_settings
    s.file_format, s.color_mode, s.color_depth, s.exr_codec = (
        "OPEN_EXR",
        "RGB",
        "16",
        "DWAA",
    )
    im.save_render(str(P.ASSETS / "probe_small.exr"))
    note("probe_small", {"file": "probe_small.exr"})
    print("baked probe_small.exr", (P.ASSETS / "probe_small.exr").stat().st_size)


def plate():
    """The room behind the set, cut out of the panorama as the world of the stills turns it."""
    source = P.WORK / "studio_4k.exr"
    im = bpy.data.images.load(str(source), check_existing=False)
    room = pixels(im)[::-1, :, :3] * P.WORLD_STRENGTH  # top row first
    bpy.data.images.remove(im)
    H, W = room.shape[:2]
    (yaw0, yaw1), (pitch0, pitch1), k = (
        PLATE["yaw"],
        PLATE["pitch"],
        PLATE["per_degree"],
    )
    w, h = round((yaw1 - yaw0) * k), round((pitch1 - pitch0) * k)
    yaw = np.radians(yaw0 + (np.arange(w) + 0.5) / w * (yaw1 - yaw0))
    pitch = np.radians(pitch1 - (np.arange(h) + 0.5) / h * (pitch1 - pitch0))
    # Yaw 0 looks at the far side of the desk (Blender +y), which an unturned world keeps a
    # quarter of the way along the panorama. The world of the stills is turned by WORLD_TURN.
    u = (yaw / (2 * np.pi) + 0.25 - P.WORLD_TURN / 360.0) % 1.0
    v = 0.5 - pitch / np.pi
    x = u * W - 0.5
    y = v * H - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[None, :, None], (y - y0)[:, None, None]
    xa, xb = x0 % W, (x0 + 1) % W
    ya, yb = np.clip(y0, 0, H - 1), np.clip(y0 + 1, 0, H - 1)
    cut = (
        room[ya][:, xa] * (1 - fx) * (1 - fy)
        + room[ya][:, xb] * fx * (1 - fy)
        + room[yb][:, xa] * (1 - fx) * fy
        + room[yb][:, xb] * fx * fy
    )
    lo, hi = PLATE_RANGE
    code = np.log2(np.clip(cut, lo, hi) / lo) / math.log2(hi / lo)
    size = save_webp("backdrop.webp", code[::-1], 88)
    note(
        "backdrop",
        {
            "file": "backdrop.webp",
            "yaw": [yaw0, yaw1],
            "pitch": [pitch0, pitch1],
            "range": [lo, hi],
        },
    )
    print("baked backdrop.webp", w, h, size)


if __name__ == "__main__":
    for step in STEPS:
        {"light": light, "probe": probe, "small": small, "plate": plate}[step]()
