"""Paper, desk and the small props that play the weather."""

import bpy
import kit
import numpy as np
import paths as P

MM = P.MM


def paper():
    mat = kit.material(
        "Paper_Sheet",
        (0.8, 0.775, 0.705),
        0.86,
        base="paper_base.webp",
        normal="paper_normal.webp",
        normal_scale=0.9,
        detail_scale=(
            (P.PAPER_X[1] - P.PAPER_X[0]) / 60,
            (P.PAPER_Y[1] - P.PAPER_Y[0]) / 60,
        ),
    )
    nx, ny = 100, 72
    xs, ys = np.linspace(*P.PAPER_X, nx), np.linspace(*P.PAPER_Y, ny)
    X, Y = np.meshgrid(xs, ys)
    x, y = X.copy(), Y.copy()
    z = np.full(X.shape, 0.35)
    # a sheet that was rolled once: soft lift along the left edge and slack near the far edge
    z += 1.6 * np.exp(-(X - P.PAPER_X[0]) / 26) * (0.6 + 0.4 * np.sin(Y / 70 + 1))
    z += 0.9 * np.exp(-(P.PAPER_Y[1] - Y) / 22) * (0.5 + 0.5 * np.sin(X / 90))

    def curl(cx, cy, reach, radius):
        """Roll a corner up round a cylinder whose axis is square to the diagonal."""
        nonlocal x, y, z
        sx, sy = -np.sign(cx), -np.sign(cy)
        d = np.array([sx * 0.80, sy * 0.60])  # from the corner into the sheet
        s = (X - cx) * d[0] + (Y - cy) * d[1]
        over = np.maximum(reach - s, 0)
        a = over / radius
        x += d[0] * (over - radius * np.sin(a))
        y += d[1] * (over - radius * np.sin(a))
        z += radius * (1 - np.cos(a))

    curl(P.PAPER_X[1], P.PAPER_Y[1], 74, 62)
    curl(P.PAPER_X[0], P.PAPER_Y[0], 40, 95)
    V = np.stack([x, y, z], -1).reshape(-1, 3) * MM
    F, uv = [], []
    U = np.stack(
        [
            (X - P.PAPER_X[0]) / (P.PAPER_X[1] - P.PAPER_X[0]),
            (Y - P.PAPER_Y[0]) / (P.PAPER_Y[1] - P.PAPER_Y[0]),
        ],
        -1,
    ).reshape(-1, 2)
    for j in range(ny - 1):
        for i in range(nx - 1):
            q = (j * nx + i, j * nx + i + 1, (j + 1) * nx + i + 1, (j + 1) * nx + i)
            F.append(q)
            uv += [U[k] for k in q]
    ob = kit.mesh_object("Paper", V, F, mat, uv)
    s = ob.modifiers.new("Solid", "SOLIDIFY")
    s.thickness, s.offset = 0.28 * MM, -1
    kit.apply_modifiers(ob)
    kit.sharp(ob, 40)
    return ob


def desk():
    mat = kit.material(
        "Desk_Oak",
        base="wood_diff.webp",
        orm="wood_arm.webp",
        normal="wood_nor.webp",
        normal_scale=0.7,
    )
    w, d, t = 1.70, 0.95, 0.032
    bpy.ops.mesh.primitive_cube_add(size=1)
    ob = bpy.context.object
    ob.name = ob.data.name = "Desk"
    ob.data.transform(__import__("mathutils").Matrix.Diagonal((w, d, t, 1)))
    ob.data.transform(__import__("mathutils").Matrix.Translation((-0.03, 0.03, -t / 2)))
    kit.bevel(ob, 0.004, 4)
    me = ob.data
    layer = me.uv_layers.active or me.uv_layers.new(name="UVMap")
    layer.name = "UVMap"
    tile = 0.92
    for p in me.polygons:  # grain runs along X; every side continues the top
        n = p.normal
        for li in p.loop_indices:
            c = me.vertices[me.loops[li].vertex_index].co
            v = c.y + (0 if abs(n.z) > 0.5 else -c.z if n.y < 0 else c.z)
            layer.data[li].uv = (
                (v / tile + 0.11, c.x / tile + 0.36)
                if abs(n.x) < 0.7
                else (c.y / tile, c.z / tile)
            )
    me.materials.append(mat)
    kit.sharp(ob, 30)
    return ob


def turned(name, prof, mat, n=64, scale=MM, crease=32):
    v, f, _ = kit.loft(kit.lathe(prof, n) * scale)
    ob = kit.mesh_object(name, v, f, mat)
    kit.recalc(ob)
    kit.sharp(ob, crease)
    return ob


def rounded_square(half, r, k=8, squash=1.0):
    out = []
    for cx, cy, a0 in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        for a in np.radians(np.linspace(a0, a0 + 90, k)):
            out.append(
                (cx * (half - r) + r * np.cos(a), cy * (half - r) + r * np.sin(a))
            )
    return np.array(out) * [1, squash]


def ink_bottle():
    """Square-shouldered glass bottle, 46 mm wide, with ink, a blank label and a black cap."""
    glass = kit.material(
        "Bottle_Glass", (0.97, 0.985, 0.98), 0.0, transmission=1.0, ior=1.5
    )
    ink = kit.material(
        "Bottle_Ink", (0.004, 0.018, 0.090), 0.5, specular=0.0
    )  # against glass, so almost no reflection
    meniscus = kit.material("Bottle_InkSurface", (0.004, 0.018, 0.090), 0.04)
    label = kit.material("Bottle_Label", (0.76, 0.735, 0.66), 0.80)
    cap = kit.material("Bottle_Cap", (0.014, 0.014, 0.016), 0.33)
    line = kit.material("Bottle_LabelRule", (0.020, 0.064, 0.200), 0.6)

    def body(rows, n=11):
        # rows: half width, corner radius, height
        return (
            np.array(
                [
                    np.column_stack(
                        [rounded_square(h, min(r, h - 0.01), n), np.full(4 * n, z)]
                    )
                    for h, r, z in rows
                ]
            )
            * MM
        )

    outer = [
        (17, 6, 0.6),
        (20.6, 6.4, 0.0),
        (22.2, 6.6, 0.55),
        (23, 7, 2.0),
        (23, 7, 31),
        (22.7, 7.2, 33.2),
        (21.6, 7.6, 35.2),
        (19.4, 8.4, 36.8),
        (16.2, 9.6, 37.8),
        (13.6, 10.8, 38.4),
        (12.2, 11.6, 39.4),
        (11.8, 11.7, 41),
        (11.8, 11.7, 49),
    ]
    inner = [
        (9.3, 9.2, 49),
        (9.3, 9.2, 40),
        (10.2, 9.6, 37.0),
        (14.5, 8.0, 35.4),
        (18.0, 6.4, 33.4),
        (19.6, 5.4, 30.5),
        (19.8, 5.2, 8),
        (18.6, 5.2, 5.4),
        (15, 5, 4.4),
    ]
    v, f, _ = kit.loft(body(outer + inner), cap0=True, cap1=True)
    g = kit.mesh_object("InkBottle_Glass", v, f, glass)
    kit.sharp(g, 60)
    level = 24.0
    e = -0.05  # the ink reaches into the glass wall, so no air gap can show
    ink_rows = [
        (15 - e, 5, 4.4 + e),
        (18.6 - e, 5.2, 5.4 + e),
        (19.8 - e, 5.2, 8),
        (19.8 - e, 5.2, level + 0.7),
        (19.5, 5.2, level + 0.25),
        (18.9, 5, level),
        (10, 5, level),
    ]
    v, f, _ = kit.loft(body(ink_rows), cap0=True, cap1=True)
    i = kit.mesh_object("InkBottle_Ink", v, f, ink)
    i.data.materials.append(meniscus)
    for poly in i.data.polygons:
        poly.material_index = int(
            poly.center.z > (level - 0.01) * MM and poly.normal.z > 0.5
        )
    kit.sharp(i, 50)
    # paper label wrapped on the front
    w, z0, z1 = 14.5, 8.0, 25.0
    q = [
        (-w, -23.10, z0),
        (w, -23.10, z0),
        (w, -23.10, z1),
        (-w, -23.10, z1),
        (-w, -23.0, z0),
        (w, -23.0, z0),
        (w, -23.0, z1),
        (-w, -23.0, z1),
    ]
    lb = kit.mesh_object(
        "InkBottle_Label",
        np.array(q) * MM,
        [
            (0, 1, 2, 3),
            (5, 4, 7, 6),
            (4, 0, 3, 7),
            (1, 5, 6, 2),
            (3, 2, 6, 7),
            (4, 5, 1, 0),
        ],
        label,
        smooth=False,
    )
    rules = []
    for a, b, c, d in (
        (-w + 1.2, w - 1.2, z0 + 1.2, z0 + 1.6),
        (-w + 1.2, w - 1.2, z1 - 1.6, z1 - 1.2),
        (-w + 1.2, -w + 1.6, z0 + 1.2, z1 - 1.2),
        (w - 1.6, w - 1.2, z0 + 1.2, z1 - 1.2),
    ):
        rules.append(
            kit.mesh_object(
                "rule",
                np.array(
                    [(a, -23.12, c), (b, -23.12, c), (b, -23.12, d), (a, -23.12, d)]
                )
                * MM,
                [(0, 1, 2, 3)],
                line,
                smooth=False,
            )
        )
    # knurled cap
    n = 120
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    kn = 1 + 0.020 * np.cos(40 * a)
    rows = [
        (14.9, 41.2, 0),
        (15.3, 41.5, 0.4),
        (15.4, 42.2, 1),
        (15.4, 53.0, 1),
        (15.2, 54.2, 0.5),
        (14.6, 55.0, 0),
        (13.4, 55.4, 0),
        (12.6, 55.3, 0),
        (12.2, 55.0, 0),
        (0.1, 54.9, 0),
    ]
    R = (
        np.array(
            [
                np.column_stack(
                    [
                        r * (1 + (kn - 1) * k) * np.cos(a),
                        r * (1 + (kn - 1) * k) * np.sin(a),
                        np.full(n, z),
                    ]
                )
                for r, z, k in rows
            ]
        )
        * MM
    )
    v, f, _ = kit.loft(R)
    c = kit.mesh_object("InkBottle_Cap", v, f, cap)
    kit.recalc(c)
    kit.sharp(c, 45)
    lb = kit.join([lb] + rules, "InkBottle_Label")
    root = bpy.data.objects.new("InkBottle", None)
    bpy.context.scene.collection.objects.link(root)
    for o in (g, i, lb, c):
        o.parent = root
    return root


def sharpener():
    """Wedge sharpener, 25 mm long, cast alloy with a steel blade."""
    alloy = kit.material(
        "Sharpener_Alloy",
        (0.70, 0.71, 0.72),
        0.36,
        1.0,
        orm="brushed_orm.webp",
        normal="brushed_normal.webp",
        normal_scale=0.35,
        detail_scale=(1, 1),
    )
    steel = kit.material("Sharpener_Steel", (0.80, 0.80, 0.80), 0.14, 1.0)
    dark = kit.material("Sharpener_Bore", (0.03, 0.03, 0.03), 0.6)
    L, W, H = 25.0, 15.5, 11.0

    # plan is a wedge with thumb waists
    def side(t):
        return W / 2 * (1 - 0.22 * t) - 1.7 * np.exp(-(((t - 0.52) / 0.20) ** 2))

    t = np.linspace(0, 1, 21)
    pts = [(L * s - L / 2, side(s)) for s in t] + [
        (L * s - L / 2, -side(s)) for s in t[::-1]
    ]
    n = len(pts)

    def top(x):
        return H - 2.2 * (x + L / 2) / L

    V = [(x, y, 0) for x, y in pts] + [(x, y, top(x)) for x, y in pts]
    F = [tuple(range(n))[::-1], tuple(range(n, 2 * n))] + [
        (i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)
    ]
    b = kit.mesh_object("Sharpener_Body", np.array(V) * MM, F, alloy)
    kit.recalc(b)

    def cut(prof, x0, rot=None):
        v, f, _ = kit.loft(
            kit.lathe(prof, 40)[..., [2, 1, 0]] * MM, cap0=True, cap1=True
        )
        c = kit.mesh_object("cut", v, f, dark)
        kit.recalc(c)
        c.location = np.array(x0) * MM
        return c

    def subtract(ob, tool):
        m = ob.modifiers.new("cut", "BOOLEAN")
        m.operation, m.object, m.solver = "DIFFERENCE", tool, "EXACT"
        m.material_mode = "TRANSFER"
        kit.apply_modifiers(ob)
        bpy.data.objects.remove(tool)

    subtract(b, cut([(4.1, -14.0), (4.1, -12.0), (0.9, 9.5), (0.9, 14)], (0, 0, 5.0)))
    # slot over the blade
    bpy.ops.mesh.primitive_cube_add(size=1)
    s = bpy.context.object
    s.scale = np.array([19.5, 4.2, 6]) * MM
    s.location = np.array([-0.6, -2.4, 8.6]) * MM
    s.rotation_euler = (0, 0.088, 0.10)
    s.data.materials.append(alloy)
    bpy.context.view_layer.update()
    subtract(b, s)
    kit.bevel(b, 0.35 * MM, 2, 40)
    me = b.data
    lay = me.uv_layers.active or me.uv_layers.new(name="UVMap")
    lay.name = "UVMap"
    for p in me.polygons:
        for li in p.loop_indices:
            c = me.vertices[me.loops[li].vertex_index].co / MM
            lay.data[li].uv = (
                (c.y / 20, c.x / 40) if abs(p.normal.z) > 0.5 else (c.z / 20, c.x / 40)
            )
    kit.sharp(b, 30)
    # blade: 22.5 x 8 x 0.6 mm, bevelled edge, with a screw
    bl = [
        (-11.2, -3.6),
        (11.2, -3.6),
        (11.2, 3.2),
        (10.2, 4.2),
        (-10.2, 4.2),
        (-11.2, 3.2),
    ]
    n = len(bl)
    V = [(x, y, 0) for x, y in bl] + [
        (x, y + (0.9 if y < 0 else 0), 0.6) for x, y in bl
    ]
    F = [tuple(range(n))[::-1], tuple(range(n, 2 * n))] + [
        (i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)
    ]
    blade = kit.mesh_object("Sharpener_Blade", np.array(V) * MM, F, steel, smooth=False)
    kit.recalc(blade)
    kit.bevel(blade, 0.08 * MM, 2, 30)
    screw = turned(
        "screw",
        [
            (0.01, 0.75),
            (0.45, 0.75),
            (0.5, 1.15),
            (1.9, 1.10),
            (2.25, 0.85),
            (2.3, 0.55),
            (2.0, 0.3),
        ],
        steel,
        36,
    )
    bpy.ops.mesh.primitive_cube_add(size=1)
    sl = bpy.context.object
    sl.data.materials.append(dark)
    sl.scale = np.array([4.2, 0.55, 0.7]) * MM
    sl.location = np.array([0, 0, 1.06]) * MM
    sl.rotation_euler = (0, 0, 0.5)
    bpy.context.view_layer.update()
    kit.apply_modifiers(sl)
    sl.scale = (sl.scale[0], sl.scale[1], sl.scale[2] * 0.3)
    bl = kit.join([blade, screw, sl], "Sharpener_Blade")
    bl.location = np.array([-0.4, 0.9, 9.88]) * MM
    bl.rotation_euler = (0, 0.0878, 0.10)
    root = bpy.data.objects.new("Sharpener", None)
    bpy.context.scene.collection.objects.link(root)
    b.name = "Sharpener_Body"
    for o in (b, bl):
        o.parent = root
    return root


def pencil():
    """Hexagonal drawing pencil, 160 mm, lying along X with its lowest flat on z = 0."""
    # red, so that nothing on the desk but the ink is blue
    paint = kit.material("Pencil_Lacquer", (0.40, 0.050, 0.022), 0.22, coat=0.7)
    wood = kit.material("Pencil_Cedar", (0.56, 0.33, 0.17), 0.68)
    lead = kit.material("Pencil_Lead", (0.045, 0.046, 0.050), 0.34, 0.25)
    band = kit.material("Pencil_Band", (0.82, 0.80, 0.74), 0.30)
    n = 72
    a = np.linspace(0, 2 * np.pi, n, endpoint=False) + np.radians(0)
    apothem = 3.45
    m = np.mod(a, np.pi / 3) - np.pi / 6
    hexa = np.minimum(apothem / np.cos(m), 3.80)  # softened corners

    def ring(x, r):
        r = np.broadcast_to(r, (n,))
        return np.column_stack([np.full(n, x), r * np.sin(a), r * np.cos(a)])

    def cone(x):
        return 1.05 + (x - 7.0) * 0.170  # sharpened cone, measured from the tip

    parts = []

    def part(rings, mat, crease=40):
        v, f, _ = kit.loft(np.array(rings) * MM)
        o = kit.mesh_object("part", v, f, mat)
        kit.recalc(o)
        kit.sharp(o, crease)
        parts.append(o)

    part(
        [
            ring(0.25, 0.02),
            ring(0.30, 0.18),
            ring(0.7, 0.30),
            ring(3.8, 0.68),
            ring(7.0, 1.05),
        ],
        lead,
    )
    # the cone meets the hexagon in scallops: lacquer starts where the cone reaches the flat
    start = 7.0 + (hexa - 1.05) / 0.170
    wood_rings = [
        ring(x, np.minimum(cone(x), hexa)) for x in np.linspace(7.0, start.min(), 6)
    ]
    last = np.column_stack([start, hexa * np.sin(a), hexa * np.cos(a)])
    part(wood_rings + [last], wood)
    lift = last.copy()
    lift[:, 0] += 0.12
    lift[:, 1:] *= 1.02
    hx = hexa * 1.02
    part([last, lift, ring(148, hx)], paint, 30)
    part(
        [
            ring(148, hx),
            ring(148.02, hx * 1.004),
            ring(151, hx * 1.004),
            ring(151.02, hx),
        ],
        band,
        30,
    )
    part(
        [
            ring(151.02, hx),
            ring(159, hx),
            ring(159.7, hx * 0.94),
            ring(160, hx * 0.80),
            ring(160.0, 0.01),
        ],
        paint,
        30,
    )
    o = kit.join(parts, "Pencil")
    o.data.transform(
        __import__("mathutils").Matrix.Translation((-0.080, 0, apothem * 1.02 * MM))
    )
    return o


def crumbs():
    """Five eraser crumbs to scatter as instances."""
    mat = kit.material("Eraser_Crumb", (0.74, 0.72, 0.70), 0.9)
    rng = np.random.default_rng(8)
    root = bpy.data.objects.new("EraserCrumbs", None)
    bpy.context.scene.collection.objects.link(root)
    for i in range(5):
        L, r = rng.uniform(2.0, 5.0), rng.uniform(0.5, 0.85)
        s = np.linspace(0, 1, 12)
        bend = rng.uniform(-1.6, 1.6)
        rows = []
        for t in s:
            c = np.array([L * (t - 0.5), bend * np.sin(np.pi * t) * 0.6, r * 0.9])
            q = np.linspace(0, 2 * np.pi, 8, endpoint=False)
            rr = (
                r
                * (np.sin(np.pi * np.clip(t, 0.03, 0.97)) ** 0.5)
                * rng.uniform(0.75, 1.2, 8)
            )
            rows.append(
                np.stack(
                    [
                        c[0] + rng.normal(0, 0.05, 8),
                        c[1] + rr * np.cos(q),
                        c[2] + rr * np.sin(q),
                    ],
                    -1,
                )
            )
        v, f, _ = kit.loft(np.array(rows) * MM, cap0=True, cap1=True)
        o = kit.mesh_object(f"Crumb_{i}", v, f, mat, parent=root)
        kit.recalc(o)
        o.location.x = i * 0.008
    return root


if __name__ == "__main__":
    kit.reset()
    paper(), desk(), ink_bottle(), sharpener(), pencil(), crumbs()
    bpy.ops.wm.save_as_mainfile(filepath=str(kit.WORK / "deskset.blend"), compress=True)
    kit.export(["Paper"], "paper.glb")
    kit.export(["Desk"], "desk.glb")
    kit.export(["InkBottle", "Sharpener", "Pencil", "EraserCrumbs"], "props.glb")
