"""Assemble the set and render the stills with Cycles.

usage: blender -b --python render.py -- [wide|close|plan|poster ...] [--samples N] [--scale PERCENT]

The reference stills (`wide`, `close`, `plan` and the check views) show a flight of 4.86
minutes on the set as it was first dressed. `poster` is rendered on its own and shows the set
as the page lays it out (`paths.LIVE`), through the camera that opens the page, with the
aircraft on the runway and no lap of ink, so the still states no figure. `bake.py` builds
the same live set for the light maps and the probe.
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
VIEWS = ("wide", "close", "plan", "nose", "props", "detail", "head", "poster")
SHOTS = [a for a in args if a in VIEWS] or ["wide", "close", "plan"]
MINUTES = 4.86  # how far up the ruler the aircraft of the reference stills is
STOP = 153  # millimetres along the runway line where the parked aircraft stands
LIMIT = opt("--seconds", 210)  # no single render may take longer

# The camera that opens the page at 1440 x 900, as the page reports it (README.md, "Poster").
# Matrix of three.js in column order, vertical field of view in degrees, the shift of the
# picture in pixels, focus distance and aperture in metres.
POSTER = {
    "matrix": (
        (0.91187, 0, -0.410478, 0),
        (0.017238, 0.999118, 0.038295, 0),
        (0.410116, -0.041996, 0.911066, 0),
        (0.43769, 0.09, 0.974549, 1),
    ),
    "fov": 20.0,
    "page": (1440, 900),
    "shift": (170, 14),
    "focus": 1.0045,
    "aperture": 0.0044,
    "size": (1600, 900),  # the still covers a 16:10 page, so it is as high and wider
}
# From the axes of three.js (y up) to those of Blender (z up).
AXES = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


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


def trail(parked):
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
    if parked:
        pts = [(x, -R, 0.45) for x in np.linspace(228, STOP + 57, 60)]
    rng = np.random.default_rng(2)
    n = len(pts)
    wob = sum(
        a * np.sin(np.linspace(0, f, n) + p)
        for a, f, p in ((0.07, 61, 1), (0.05, 143, 2), (0.05, 23, 0))
    )
    r = 1.05 * (1 + 1.6 * wob)
    for c in (
        () if parked else rng.uniform(160, n - 60, 13)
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
    xs = np.linspace(232 if parked else 236, STOP + 54 if parked else 104, m)

    def edge(s):
        return sum(
            a * np.sin(xs / f + s * p)
            for a, f, p in ((0.18, 9, 1.3), (0.12, 3.1, 2.7), (0.08, 1.3, 0.4))
        )

    half = (
        1.75
        * np.clip((xs[0] - xs) / 3, 0, 1) ** 0.5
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
        if parked and x < 230:
            continue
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


def page_camera(name, shot):
    """A camera of the page: the matrix, lens, shift and focus that three.js used."""
    c = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    bpy.context.scene.collection.objects.link(c)
    c.matrix_world = AXES @ Matrix(shot["matrix"]).transposed()
    width, height = shot["size"]
    half = math.tan(math.radians(shot["fov"]) / 2) * width / height
    c.data.sensor_fit, c.data.sensor_width, c.data.clip_start = "HORIZONTAL", 36, 0.005
    c.data.lens = 18 / half
    c.data.shift_x, c.data.shift_y = (
        -shot["shift"][0] / width,
        shot["shift"][1] / width,
    )
    c.data.dof.use_dof = True
    c.data.dof.aperture_fstop = c.data.lens / 1000 / shot["aperture"]
    c.data.dof.aperture_blades = 9
    c.data.dof.focus_distance = shot["focus"]
    return c


def js_rng(seed):
    """The generator of js/stage.js, so that the crumbs lie where the page puts them."""
    s = seed & 0xFFFFFFFF

    def imul(a, b):
        return ((a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)) & 0xFFFFFFFF

    def nxt():
        nonlocal s
        s = (s + 0x6D2B79F5) & 0xFFFFFFFF
        t = imul(s ^ (s >> 15), 1 | s)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & 0xFFFFFFFF) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296

    return nxt


def window_pattern(x, y):
    """`windowPattern` of js/surfaces.js: glazing bars and leaves, in metres across the sun."""

    def smooth(a, b, v):
        t = np.clip((v - a) / (b - a), 0, 1)
        return t * t * (3 - 2 * t)

    x = x + y * 0.10
    bars_x = np.minimum(np.abs(x + 0.168), np.abs(x - 0.186))
    glass = smooth(0.004, 0.026, bars_x) * smooth(0.003, 0.022, np.abs(y + 0.088))
    qx = x * 21.0 + 1.7 * np.sin(y * 37.0 + 1.0)
    qy = y * 21.0 + 1.7 * np.sin(x * 31.0 + 2.0)
    leaves = np.sin(qx + 1.3 * np.sin(qy * 0.9)) * np.sin(
        qy * 1.3 + 0.8 * np.sin(qx * 1.7)
    ) + 0.35 * np.sin(qx * 2.9 + qy * 2.3)
    leaves = smooth(0.10, 0.85, leaves) * smooth(
        -0.02, 0.16, np.abs(x + 0.03) + np.maximum(0.0, -y) * 0.5
    )
    return (0.20 + 0.80 * glass) * (1.0 - 0.52 * leaves)


def gobo():
    """The window between the sun and the desk: a sheet that only the rays of the sun see."""
    size, n = 3.2, 1600
    sun = Vector(P.SUN).normalized()
    # the axes of the shadow camera of three.js, which carries the pattern on the page
    right = Vector((0, 0, 1)).cross(sun).normalized()
    up = sun.cross(right)
    axis = (np.arange(n) + 0.5) / n * size - size / 2
    X, Y = np.meshgrid(axis, axis)
    im = bpy.data.images.new("window_pattern", n, n, alpha=False, float_buffer=True)
    im.colorspace_settings.name = "Non-Color"
    w = window_pattern(X, Y).astype(np.float32)
    im.pixels.foreach_set(np.dstack([w, w, w, np.ones_like(w)]).ravel())
    im.pack()
    centre = Vector(P.SUN_TARGET) + sun * 0.75
    h = size / 2
    corners = [(-h, -h), (h, -h), (h, h), (-h, h)]
    ob = kit.mesh_object(
        "Window",
        [centre + right * a + up * b for a, b in corners],
        [(0, 1, 2, 3)],
        loop_uv=[(0, 0), (1, 0), (1, 1), (0, 1)],
        smooth=False,
    )
    m = bpy.data.materials.new("Window_Pattern")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image, tex.extension = im, "EXTEND"
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    dot = nt.nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = tuple(sun)
    along = nt.nodes.new(
        "ShaderNodeMath"
    )  # 1 for a ray that runs to the sun, 0 for the rest
    along.operation = "LESS_THAN"
    along.inputs[1].default_value = -math.cos(math.radians(4))
    pick = nt.nodes.new("ShaderNodeMix")
    pick.data_type = "RGBA"  # sockets 6 and 7 are the two colours, output 2 the result
    pick.inputs[6].default_value = (1, 1, 1, 1)
    nt.links.new(geo.outputs["Incoming"], dot.inputs[0])
    nt.links.new(dot.outputs["Value"], along.inputs[0])
    nt.links.new(along.outputs[0], pick.inputs[0])
    nt.links.new(tex.outputs["Color"], pick.inputs[7])
    nt.links.new(pick.outputs[2], clear.inputs["Color"])
    nt.links.new(clear.outputs[0], out.inputs["Surface"])
    ob.data.materials.append(m)
    ob.visible_camera = ob.visible_diffuse = ob.visible_glossy = False
    ob.visible_transmission = ob.visible_volume_scatter = False
    return ob


def dress_live(sc):
    """Moves the set to where the page has it: props, crumbs, the long desk, a card that can be seen."""
    for name, (x, y, turn) in P.LIVE.items():
        o = bpy.data.objects[name]
        o.location, o.rotation_euler = (
            Vector((x, y, 0.4)) * MM,
            (0, 0, math.radians(turn)),
        )
    random = js_rng(4)

    def bell():
        return (random() + random() + random() + random()) / 2 - 1

    src = [bpy.data.objects[f"Crumb_{i}"] for i in range(5)]
    for i in range(40):
        c = src[i % 5].copy()
        sc.collection.objects.link(c)
        c.parent = None
        x = P.LIVE_CRUMBS[0] * MM + bell() * 0.075
        y = P.LIVE_CRUMBS[1] * MM - bell() * 0.030
        c.location, c.rotation_euler = (x, y, 0.4 * MM), (0, 0, random() * 6.3)
        sx, sy, sz = 0.2 + random() * 0.5, 0.2 + random() * 0.35, 0.25 + random() * 0.4
        c.scale = (sx, sz, sy)
    for o in src:
        o.hide_render = True
    # the desk reaches further towards the reader, and its oak repeats as it does on the page
    desk = bpy.data.objects["Desk"]
    desk.scale.y = P.DESK_DEPTH
    desk.location.y -= 0.505 * P.DESK_DEPTH - 0.526
    bpy.context.view_layer.update()
    me = desk.data
    layer = me.uv_layers.active
    for poly in me.polygons:
        if poly.normal.z < 0.5:
            continue
        for li in poly.loop_indices:
            w = desk.matrix_world @ me.vertices[me.loops[li].vertex_index].co
            layer.data[li].uv = (w.y / P.OAK_TILE + 0.11, w.x / P.OAK_TILE + 0.36)


def card_mesh(sc):
    """The white card as a surface that glows, so that a probe and a reflection can see it."""
    card = kit.mesh_object(
        "FillCard",
        [(-0.35, -0.35, 0), (0.35, -0.35, 0), (0.35, 0.35, 0), (-0.35, 0.35, 0)],
        [(0, 1, 2, 3)],
        smooth=False,
    )
    card.location = (-0.55, -0.85, 0.55)
    aim(card, (0, 0, 0.1))
    m = bpy.data.materials.new("Card_Glow")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    glow = nt.nodes.new("ShaderNodeEmission")
    glow.inputs["Color"].default_value = (1.0, 0.97, 0.93, 1)
    glow.inputs["Strength"].default_value = 2.55  # the 5 W lamp of 0.7 m of the stills
    nt.links.new(glow.outputs[0], out.inputs["Surface"])
    card.data.materials.append(m)
    return card


def scene(live=False, parked=False, aircraft=True, ink=True, rulers=True, window=None):
    """The set. `live` lays it out as the page does; `window` (default: as `live`) hangs the window pattern in the sun."""
    kit.reset()
    sc = bpy.context.scene
    append("deskset.blend", [])
    append("ruler.blend", [])
    (plane,) = append("airliner.blend", ["Airliner"])
    bpy.data.objects["Airliner_Gear"].hide_render = not parked
    for n in ("Airliner_Fan_L", "Airliner_Fan_R"):
        bpy.data.objects[n].rotation_euler.y = 0.3
    ruler = bpy.data.objects["Ruler"]
    ruler.location.z = 0.36 * MM
    ruler.rotation_euler.z = math.radians(14)
    ruler.hide_render = not rulers
    if ink:
        trail(parked)
    p, t = coil(MINUTES)
    bank = math.radians(17)
    if parked:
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
    if not aircraft:
        for o in [plane, *plane.children_recursive]:
            o.hide_render = True

    def put(name, x, y, z, rot, rx=0):
        o = bpy.data.objects[name]
        o.location, o.rotation_euler = (
            Vector((x, y, z)) * MM,
            (math.radians(rx), 0, math.radians(rot)),
        )
        return o

    if live:
        dress_live(sc)
    else:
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
    mp.inputs["Rotation"].default_value[2] = math.radians(opt("--env", P.WORLD_TURN))
    nt.links.new(co.outputs["Generated"], mp.inputs[0])
    nt.links.new(mp.outputs[0], env.inputs[0])
    nt.links.new(env.outputs[0], bg.inputs[0])
    bg.inputs[1].default_value = opt("--envk", P.WORLD_STRENGTH)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sc.collection.objects.link(sun)
    sun.location = P.SUN  # the window of the panorama, once turned
    aim(sun, (0, 0, 0))
    sun.data.energy, sun.data.angle, sun.data.color = (
        opt("--sun", P.SUN_STRENGTH),
        math.radians(3.5),
        P.SUN_COLOUR,
    )

    if live:
        card_mesh(sc)
        if window is None or window:
            gobo()
    else:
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
    c.time_limit = LIMIT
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
    sc.view_settings.exposure = opt("--ev", P.EXPOSURE)
    pm = plane.matrix_world.translation / MM
    if live:
        page_camera("poster", POSTER)
        return sc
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
    if "poster" in SHOTS and len(SHOTS) > 1:
        raise SystemExit("render the poster on its own: it shows another layout")
    poster = SHOTS == ["poster"]
    sc = scene(live=poster, parked=poster)
    P.SHOTS.mkdir(parents=True, exist_ok=True)
    for s in SHOTS:
        sc.camera = bpy.data.objects[s]
        if poster:
            sc.render.resolution_x, sc.render.resolution_y = POSTER["size"]
        sc.render.filepath = str(P.SHOTS / f"{s}.png")
        bpy.ops.render.render(write_still=True)
        print("rendered", s)
