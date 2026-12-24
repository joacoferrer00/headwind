"""Assemble the set and render the stills with Cycles.

usage: blender -b --python render.py -- [wide|close|plan|poster ...] [--samples N] [--scale PERCENT]

`poster` is rendered on its own: the aircraft stands on the paper with no laps of ink, so the
still shows no figure.
"""

import math
import sys

import bpy
import kit
import numpy as np
import paths as P
from mathutils import Matrix, Vector

MM = P.MM
args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []


def opt(name, default):
    return type(default)(args[args.index(name) + 1]) if name in args else default


SAMPLES, SCALE = opt("--samples", 128), opt("--scale", 100)
SHOTS = [
    a
    for a in args
    if a in ("wide", "close", "plan", "nose", "props", "detail", "head", "poster")
] or ["wide", "close", "plan"]
MINUTES = 4.86  # how far up the ruler the aircraft is
PARKED = "poster" in SHOTS  # on the paper, before any lap
STOP = 146  # millimetres along the runway line where it stands then


def append(blend, names):
    with bpy.data.libraries.load(str(P.WORK / blend)) as (src, dst):
        dst.objects = list(src.objects)
    for o in dst.objects:
        bpy.context.scene.collection.objects.link(o)
    return [bpy.data.objects[n] for n in names]


def coil(m):
    """Point on the holding pattern at m minutes, and its direction. Starts over the runway side of the sheet."""
    a = -math.pi / 2 - 2 * math.pi * m
    R = P.LAP_RADIUS
    z = P.ZERO_AT + m * P.PER_MINUTE
    p = Vector((R * math.cos(a), R * math.sin(a), z)) * MM
    t = Vector(
        (R * math.sin(a) * 2 * math.pi, -R * math.cos(a) * 2 * math.pi, P.PER_MINUTE)
    ).normalized()
    return p, t


def trail():
    """The ink: a line on the paper along the runway, a take-off curve, then the laps."""
    pts = []
    R = P.LAP_RADIUS
    for x in np.linspace(232, 118, 40):
        pts.append((x, -R, 0.45))
    for t in np.linspace(0, 1, 60)[1:-1]:
        s = t * t * (3 - 2 * t)
        x = 118 * (1 - t)
        # end slope matches the coil
        slope = P.PER_MINUTE / (2 * math.pi * R)
        z = 0.45 + (P.ZERO_AT - 0.45 - slope * 118) * s + slope * 118 * t * t
        pts.append((x, -R, z))
    laps = np.linspace(0, MINUTES - 0.105, 700)
    pts += [tuple(coil(m)[0] / MM) for m in laps]
    if PARKED:
        pts = [(x, -R, 0.45) for x in np.linspace(232, STOP + 57, 60)]
    rng = np.random.default_rng(2)
    n = len(pts)
    wob = sum(
        a * np.sin(np.linspace(0, f, n) + p)
        for a, f, p in ((0.07, 61, 1), (0.05, 143, 2), (0.05, 23, 0))
    )
    r = 1.05 * (1 + 1.6 * wob)
    for c in (
        () if PARKED else rng.uniform(160, n - 60, 13)
    ):  # surface tension gathers the ink into beads
        r += rng.uniform(0.45, 1.05) * np.exp(
            -(((np.arange(n) - c) / rng.uniform(2.5, 4.5)) ** 2)
        )
    r[-40:] *= np.linspace(1, 0.35, 40)
    cu = bpy.data.curves.new("InkTrail", "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.resolution_u = "3D", MM, 5, 2
    sp = cu.splines.new("POLY")
    sp.points.add(n - 1)
    sp.points.foreach_set(
        "co", np.column_stack([np.array(pts) * MM, np.ones(n)]).ravel()
    )
    sp.points.foreach_set("radius", r)
    sp.use_smooth = True
    ob = bpy.data.objects.new("InkTrail", cu)
    bpy.context.scene.collection.objects.link(ob)
    mat = kit.material("Ink_Wet", (0.006, 0.024, 0.115), 0.06, coat=1.0)
    cu.materials.append(mat)
    # the wet line where the ink meets the paper: a flat bead with a wandering edge, and a few drops
    m = 220
    xs = np.linspace(236, STOP + 54 if PARKED else 104, m)

    def edge(s):
        return sum(
            a * np.sin(xs / f + s * p)
            for a, f, p in ((0.18, 9, 1.3), (0.12, 3.1, 2.7), (0.08, 1.3, 0.4))
        )

    half = (
        1.75
        * np.clip((236 - xs) / 3, 0, 1) ** 0.5
        * np.clip((xs - xs[-1]) / 26, 0, 1) ** 0.6
        + 0.02
    )
    w0, w1 = half * (1 + 0.22 * edge(1)), half * (1 + 0.22 * edge(-2))
    prof = np.linspace(-1, 1, 11)
    V = [
        (
            x,
            -R + (w1[i] if q > 0 else w0[i]) * q,
            0.36 + 0.26 * half[i] / 1.75 * (1 - q * q) ** 0.5,
        )
        for i, x in enumerate(xs)
        for q in prof
    ]
    k = len(prof)
    F = [
        (i * k + j, i * k + j + 1, (i + 1) * k + j + 1, (i + 1) * k + j)
        for i in range(m - 1)
        for j in range(k - 1)
    ]
    bead = kit.mesh_object("InkBead", np.array(V) * MM, F, mat)
    kit.recalc(bead)
    for x, y, rad in (
        (243, -71, 1.5),
        (247.5, -76, 0.7),
        (239, -84.5, 0.95),
        (206, -68, 0.55),
        (97, -82, 0.5),
    ):
        prof = [
            (rad * math.sin(t) * (1 + 0.0 * t), 0.36 + 0.30 * min(1, rad) * math.cos(t))
            for t in np.linspace(0.01, math.pi / 2, 9)
        ]
        v, f, _ = kit.loft(kit.lathe(prof, 28) * MM + np.array([x, y, 0]) * MM)
        kit.recalc(kit.mesh_object("Drop", v, f, mat))


def aim(ob, target):
    ob.rotation_euler = (
        (Vector(target) - ob.location).to_track_quat("-Z", "Y").to_euler()
    )


def camera(name, loc, target, lens, fstop, focus=None):
    c = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    bpy.context.scene.collection.objects.link(c)
    c.location = Vector(loc) * MM
    aim(c, Vector(target) * MM)
    c.data.lens, c.data.sensor_width, c.data.clip_start = lens, 36, 0.005
    c.data.dof.use_dof = True
    c.data.dof.aperture_fstop = fstop
    c.data.dof.aperture_blades = 9
    c.data.dof.focus_distance = (Vector(focus or target) * MM - c.location).length
    return c


def scene():
    kit.reset()
    sc = bpy.context.scene
    append("deskset.blend", [])
    append("ruler.blend", [])
    (plane,) = append("airliner.blend", ["Airliner"])
    bpy.data.objects["Airliner_Gear"].hide_render = not PARKED
    for n in ("Airliner_Fan_L", "Airliner_Fan_R"):
        bpy.data.objects[n].rotation_euler.y = 0.3
    ruler = bpy.data.objects["Ruler"]
    ruler.location.z = 0.36 * MM
    ruler.rotation_euler.z = math.radians(14)
    trail()
    p, t = coil(MINUTES)
    bank = math.radians(17)
    if PARKED:
        p, t = Vector((STOP, -P.LAP_RADIUS, 0.4 + 11.2 - 1.2)) * MM, Vector((-1, 0, 0))
        bank = 0
    fwd = Vector((t.x, t.y, t.z * 0.9)).normalized()
    inward = Vector((-p.x, -p.y, 0)).normalized()
    up = Vector((0, 0, 1)) * math.cos(bank) + inward * math.sin(bank)
    right = fwd.cross(up).normalized()
    up = right.cross(fwd)
    plane.matrix_world = (
        Matrix.Translation(p + up * 1.2 * MM)
        @ Matrix((-right, -fwd, up)).transposed().to_4x4()
    )

    def put(name, x, y, z, rot, rx=0):
        o = bpy.data.objects[name]
        o.location, o.rotation_euler = (
            Vector((x, y, z)) * MM,
            (math.radians(rx), 0, math.radians(rot)),
        )
        return o

    put("InkBottle", 205, 92, 0.4, 16)
    put("Pencil", -118, -146, 0.4, -28)
    put("Sharpener", -196, -62, 0.4, 212)
    rng = np.random.default_rng(4)
    src = [bpy.data.objects[f"Crumb_{i}"] for i in range(5)]
    for i in range(44):
        c = src[i % 5].copy()
        sc.collection.objects.link(c)
        c.parent = None
        c.location = Vector((rng.normal(-118, 32), rng.normal(-112, 20), 0.36)) * MM
        c.rotation_euler = (0, 0, rng.uniform(0, 6.3))
        c.scale = [rng.uniform(0.45, 1.05)] * 3
    for o in src:
        o.hide_render = True

    # light: the studio panorama plus the sun that comes through its window
    w = sc.world = bpy.data.worlds.new("Studio")
    w.use_nodes = True
    nt = w.node_tree
    bg = next(n for n in nt.nodes if n.type == "BACKGROUND")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(str(P.WORK / "studio_2k.exr"))
    mp, co = nt.nodes.new("ShaderNodeMapping"), nt.nodes.new("ShaderNodeTexCoord")
    mp.inputs["Rotation"].default_value[2] = math.radians(opt("--env", 180.0))
    nt.links.new(co.outputs["Generated"], mp.inputs[0])
    nt.links.new(mp.outputs[0], env.inputs[0])
    nt.links.new(env.outputs[0], bg.inputs[0])
    bg.inputs[1].default_value = opt("--envk", 0.55)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sc.collection.objects.link(sun)
    sun.location = (-0.72, 0.31, 0.56)  # the window of the panorama, once turned
    aim(sun, (0, 0, 0))
    sun.data.energy, sun.data.angle, sun.data.color = (
        opt("--sun", 6.0),
        math.radians(3.5),
        (1.0, 0.90, 0.78),
    )

    card = bpy.data.objects.new(
        "FillCard", bpy.data.lights.new("FillCard", "AREA")
    )  # white card beside the camera
    sc.collection.objects.link(card)
    card.location = (-0.55, -0.85, 0.55)
    aim(card, (0, 0, 0.1))
    card.data.energy, card.data.size, card.data.color = 5.0, 0.7, (1.0, 0.97, 0.93)

    sc.render.engine = "CYCLES"
    c = sc.cycles
    c.device, c.samples, c.use_denoising, c.denoiser = (
        "CPU",
        SAMPLES,
        True,
        "OPENIMAGEDENOISE",
    )
    c.use_adaptive_sampling, c.adaptive_threshold = True, 0.02
    (
        c.max_bounces,
        c.transmission_bounces,
        c.caustics_reflective,
        c.caustics_refractive,
    ) = 8, 8, False, False
    c.sample_clamp_indirect = 6
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = (
        1280,
        720,
        SCALE,
    )
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    sc.view_settings.exposure = opt("--ev", 0.15)
    pm = plane.matrix_world.translation / MM
    camera("poster", (190, -930, 300), (62, 0, 123), 50, 5.6, (110, -78, 20))
    camera("wide", (240, -930, 385), (14, 0, 134), 57, 5.6, (30, -40, 120))
    left = Vector((0, 0, 1)).cross(fwd)
    # low and outside the turn, with the graduations behind the aircraft
    camera(
        "close",
        pm + left * 150 + fwd * 95 + Vector((0, 0, 30)),
        pm - left * 6 - fwd * 4,
        58,
        13.0,
        pm + left * 6 + fwd * 14,
    )
    camera("plan", (-20, -16, 860), (-20, -15.99, 0), 58, 11, (0, 0, 60))
    camera(
        "nose",
        pm + fwd * 120 + left * 75 + Vector((0, 0, 32)),
        pm + fwd * 8,
        75,
        14,
        pm + fwd * 25 + left * 5,
    )
    camera("detail", (-250, -330, 105), (-150, -90, 6), 62, 8)
    camera("head", (90, -170, 420), (0, 0, 292), 70, 11)
    camera("props", (150, -120, 120), (205, 92, 20), 60, 8, (205, 70, 25))
    return sc


if __name__ == "__main__":
    sc = scene()
    P.SHOTS.mkdir(parents=True, exist_ok=True)
    for s in SHOTS:
        sc.camera = bpy.data.objects[s]
        sc.render.filepath = str(P.SHOTS / f"{s}.png")
        bpy.ops.render.render(write_still=True)
        print("rendered", s)
