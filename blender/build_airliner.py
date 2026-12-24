"""The airliner: a generic twin-engine narrow-body as a 1:350 display model."""

import airframe as af
import bpy
import kit
import numpy as np
from paths import AIRCRAFT_SCALE as SCALE

REF = np.array(
    [17.2, 0.0, 0.0]
)  # pivot: centre of gravity, on the fuselage centre line


def place(p):
    """Real metres (x aft, y left, z up) to scene metres (nose along -Y, left wing along +X)."""
    p = np.asarray(p, float) - REF
    return np.stack([p[..., 1], p[..., 0], p[..., 2]], -1) * SCALE


def add(name, rings, mat, uv=None, **kw):
    v, f, luv = kit.loft(place(rings), uv, **kw)
    ob = kit.mesh_object(name, v, f, mat, luv)
    kit.recalc(ob)
    return ob


def fuselage(mat):
    n, m = 132, 64
    x = af.LENGTH * np.concatenate(
        [
            np.linspace(0.0004, 0.42, 60)[:-1] ** 2,
            np.linspace(0.42**2, 0.60, 22)[:-1],
            np.linspace(0.60, 1.0, n - 80),
        ]
    )
    phi = np.linspace(-np.pi, np.pi, m + 1)
    y, z = af.fuselage_point(x[:, None], phi[None, :])
    P = np.stack([np.broadcast_to(x[:, None], y.shape), y, z], -1)
    uv = np.stack(
        [
            np.broadcast_to(af.u_of_x(x)[:, None], y.shape),
            np.broadcast_to(phi / (2 * np.pi) + 0.5, y.shape),
        ],
        -1,
    )
    return add("Fuselage", P[:, :-1], mat, uv, cap0=True, cap1=True)


def surface(name, stations, top, bottom, mat, sign=1, upright=False):
    t, half, camber = af.airfoil(
        camber=0.0 if upright or name.startswith("Stab") else 0.018
    )
    s = af.path_length(stations)
    rings, uv = [], []
    for (le, y, z, chord, thick, twist, cant), si in zip(stations, s):
        fx = np.concatenate([t[::-1], t[1:]])
        fz = np.concatenate(
            [(half * thick + camber)[::-1], (-half * thick + camber)[1:]]
        )
        a = np.radians(twist)
        cx, cz = (fx - 0.3) * chord, fz * chord
        px, pz = (
            cx * np.cos(a) + cz * np.sin(a) + 0.3 * chord + le,
            -cx * np.sin(a) + cz * np.cos(a),
        )
        Y, Z = y - pz * np.sin(cant), z + pz * np.cos(cant)
        if upright:
            rings.append(np.stack([px, pz, 1.95 + Y], -1))
        else:
            rings.append(np.stack([px, sign * Y, Z], -1))
        u = si / s[-1]
        k = len(t)
        row = [af.atlas_uv(top, u, 1 - f if not upright else 1 - f) for f in fx[:k]]
        row += [
            af.atlas_uv(bottom, u, f if not upright else 1 - f) for f in fx[k - 1 :]
        ]
        uv.append(row)
    rings, uv = np.array(rings), np.array(uv)
    # upper and lower skins are separate strips that share the nose line, so each gets its own UVs
    k = len(t)
    parts = []
    for tag, r, w in (
        ("t", rings[:, :k], uv[:, :k]),
        ("b", rings[:, k - 1 :], uv[:, k:]),
    ):
        v, f, luv = kit.loft(place(r), w, closed=False)
        parts.append((v, f, luv))
    n0 = len(parts[0][0])
    v = np.concatenate([parts[0][0], parts[1][0]])
    f = parts[0][1] + [tuple(i + n0 for i in q) for q in parts[1][1]]
    luv = parts[0][2] + parts[1][2]
    # trailing edge and tip
    ns, tm, bm = len(stations), k, k
    for i in range(ns - 1):
        f.append(
            (i * tm, (i + 1) * tm, n0 + (i + 1) * bm + bm - 1, n0 + i * bm + bm - 1)
        )
        luv += [uv[i, 0], uv[i + 1, 0], uv[i + 1, -1], uv[i, -1]]
    for j in range(k - 1):
        a, b = (ns - 1) * tm + k - 1 - j, (ns - 1) * tm + k - 2 - j
        c, d = n0 + (ns - 1) * bm + j + 1, n0 + (ns - 1) * bm + j
        f.append((a, b, c, d))
        luv += [uv[-1, k - 1 - j], uv[-1, k - 2 - j], uv[-1, k + j + 1], uv[-1, k + j]]
    ob = kit.mesh_object(name, v, f, mat, luv)
    kit.recalc(ob)
    kit.sharp(ob, 50)
    return ob


def plain_uv(rings):
    n, m = rings.shape[:2]
    return [
        [
            af.atlas_uv("plain", 0.1 + 0.8 * i / (n - 1), 0.1 + 0.8 * j / m)
            for j in range(m + 1)
        ]
        for i in range(n)
    ]


def pod(name, stations, mat, m=20):
    """Loft of ellipses: (x, y, z, half width, half height)."""
    a = np.linspace(0, 2 * np.pi, m, endpoint=False)
    rings = np.array(
        [
            np.stack([np.full(m, x), y + w * np.cos(a), z + h * np.sin(a)], -1)
            for x, y, z, w, h in stations
        ]
    )
    return add(name, rings, mat, plain_uv(rings), cap0=True, cap1=True)


def belly(mat):
    out = []
    for t in np.linspace(-1, 1, 34):
        g = max(1 - abs(t) ** 2.6, 0.0) ** 0.62
        out.append(
            (
                16.4 + 6.4 * t,
                0,
                -1.28 + 0.32 * (1 - g),
                0.25 + 1.83 * g,
                0.12 + 1.06 * g,
            )
        )
    return pod("BellyFairing", out, mat, 48)


def flap_fairings(mat, sign):
    st = np.array(af.wing_stations())[:40]
    out = []
    for i, (y, size) in enumerate(((3.9, 1.0), (8.3, 0.95), (12.3, 0.82))):
        le, z, chord = (np.interp(y, st[:, 1], st[:, c]) for c in (0, 2, 3))
        te = le + chord
        L = 3.5 * size
        rows = []
        for t in np.linspace(0, 1, 18):
            r = (np.sin(np.pi * t**0.72)) ** 0.75 if 0 < t < 1 else 0
            rows.append(
                (
                    te - L * 0.74 + L * t,
                    sign * y,
                    z - 0.24 - 0.20 * t,
                    0.02 + 0.17 * size * r,
                    0.02 + 0.25 * size * r,
                )
            )
        out.append(pod(f"FlapFairing{i}", rows, mat, 14))
    return out


def engine(M, sign):
    E = af.ENGINE
    ex, ey, ez = E["x"], sign * E["y"], E["z"]

    def turn(name, prof, mat, n=56, uv=None):
        a = np.linspace(-np.pi, np.pi, n + 1)
        rows = np.array(
            [
                [
                    (ex + px, ey + r * np.sin(q), ez + 0.02 * px + r * np.cos(q))
                    for q in a[:-1]
                ]
                for r, px in prof
            ]
        )
        w = (
            [
                [af.atlas_uv("nacelle", j / n, uv(px)) for j in range(n + 1)]
                for _, px in prof
            ]
            if uv
            else None
        )
        return add(name, rows, mat, w)

    # intake lip: ellipse from the throat round to the outer cowl
    t = np.radians(np.linspace(-96, 84, 15))
    lip = [
        (1.005 + 0.115 * np.sin(q) + (0.02 if q > 0 else 0), 0.30 - 0.30 * np.cos(q))
        for q in t
    ]
    lip = [(0.885, 0.42)] + lip
    # the outer cowl starts where the lip ends
    r0, x0 = lip[-1]
    k = np.linspace(0, 1, 26)
    cowl = [
        (
            r0
            + 0.095 * np.sin(np.pi * min(s * 1.05, 1)) ** 0.8 * (s < 0.952)
            + 0 * s
            - 0.155 * s**2.4,
            x0 + 3.05 * s,
        )
        for s in k
    ]
    end_r, end_x = cowl[-1]
    out = [
        turn("Lip", lip, M["polished"]),
        turn("Cowl", cowl, M["wings"], uv=lambda px: (px - x0) / 3.05),
        turn(
            "NozzleEdge",
            [
                (end_r, end_x),
                (end_r - 0.012, end_x + 0.015),
                (end_r - 0.03, end_x),
                (end_r - 0.05, end_x - 1.2),
            ],
            M["duct"],
        ),
        turn("Intake", [(0.885, 0.42), (0.875, 0.62), (0.875, 1.00)], M["duct"]),
        turn("FanBack", [(0.875, 1.12), (0.02, 1.12)], M["dark"]),
        turn("Bulkhead", [(end_r - 0.05, end_x - 1.2), (0.3, end_x - 1.2)], M["dark"]),
        turn(
            "CoreCowl",
            [
                (0.74, end_x - 1.2),
                (0.74, end_x - 0.4),
                (0.70, end_x),
                (0.60, end_x + 0.55),
                (0.50, end_x + 0.95),
                (0.47, end_x + 0.95),
                (0.46, end_x + 0.6),
            ],
            M["hot"],
        ),
        turn(
            "Plug",
            [
                (0.40, end_x + 0.55),
                (0.34, end_x + 0.95),
                (0.20, end_x + 1.35),
                (0.05, end_x + 1.62),
                (0.004, end_x + 1.65),
            ],
            M["hot"],
            32,
        ),
        turn("CoreBack", [(0.46, end_x + 0.6), (0.39, end_x + 0.6)], M["dark"], 32),
    ]

    # pylon
    rows = []
    for x in np.linspace(ex + 1.0, 18.3, 26):
        s = (x - ex - 1.0) / (18.3 - ex - 1.0)
        top = np.interp(
            x,
            [ex + 1.0, ex + 2.0, 14.4, 15.2, 18.3],
            [ez + 1.02, ez + 1.32, -0.80, -0.72, -0.92],
        )
        bot = np.interp(
            x, [ex + 1.0, 14.2, 15.6, 18.3], [ez + 0.75, ez + 0.70, ez + 0.95, -1.0]
        )
        w = 0.24 * (np.sin(np.pi * np.clip(s, 0.004, 0.996) ** 0.6)) ** 0.6
        mid, hh = (top + bot) / 2, max((top - bot) / 2, 0.02)
        q = np.linspace(0, 2 * np.pi, 20, endpoint=False)

        def ce(v, p):
            return np.sign(v) * np.abs(v) ** p

        rows.append(
            np.stack(
                [
                    np.full(20, x),
                    ey + w * ce(np.cos(q), 0.45),
                    mid + hh * ce(np.sin(q), 0.45),
                ],
                -1,
            )
        )
    rows = np.array(rows)
    out.append(add("Pylon", rows, M["wings"], plain_uv(rows), cap0=True, cap1=True))

    # fan, kept separate so that it can turn. Local origin on the axis, axis along Y.
    V, F = [], []
    blades = 24
    for b in range(blades):
        base = len(V)
        for r in np.linspace(0.24, 0.862, 7):
            tw = np.radians(np.interp(r, [0.24, 0.86], [28, 62]))
            half = np.interp(r, [0.24, 0.6, 0.86], [0.075, 0.125, 0.12])
            for c in np.linspace(-1, 1, 5):
                bow = 0.020 * (1 - c * c)
                tang = c * half * np.sin(tw) + bow * np.cos(tw)
                axial = c * half * np.cos(tw) - bow * np.sin(tw)
                th = 2 * np.pi * b / blades + tang / r + 0.10 * (r - 0.24)
                V.append((r * np.cos(th), axial, r * np.sin(th)))
        for i in range(6):
            for j in range(4):
                a = base + i * 5 + j
                F.append((a, a + 1, a + 6, a + 5))
    fan = kit.mesh_object("fan", np.array(V) * SCALE, F, M["titanium"])
    spin = [
        (0.262, 0.10),
        (0.25, 0.0),
        (0.21, -0.14),
        (0.14, -0.28),
        (0.07, -0.37),
        (0.02, -0.405),
        (0.001, -0.41),
    ]
    v, f, _ = kit.loft(kit.lathe(spin, 32, "y") * SCALE)
    cone = kit.mesh_object("cone", v, f, M["dark"])
    kit.recalc(cone)
    # painted comma on the spinner
    q = np.linspace(0, 1.5 * np.pi, 22)
    rr = np.linspace(0.05, 0.20, 22)
    ax = np.interp(rr, [0.02, 0.07, 0.14, 0.21], [-0.405, -0.37, -0.28, -0.14]) - 0.006

    def edge(d):
        return np.stack([(rr + d) * np.cos(q), ax + d * 1.1, (rr + d) * np.sin(q)], -1)

    v, f, _ = kit.loft(np.stack([edge(-0.012), edge(0.012)], 1) * SCALE, closed=False)
    comma = kit.mesh_object("comma", v, f, M["white"])
    fan = kit.join(
        [fan, cone, comma], "Airliner_Fan_L" if sign > 0 else "Airliner_Fan_R"
    )
    fan.location = place([ex + 0.86, ey, ez + 0.017])
    return out, fan


def gear(M):
    parts = []

    def rod(a, b, r, mat, n=14):
        a, b = np.array(a, float), np.array(b, float)
        w = (b - a) / np.linalg.norm(b - a)
        u = np.cross(w, [0.31, 0.9, 0.2])
        u /= np.linalg.norm(u)
        v = np.cross(w, u)
        q = np.linspace(0, 2 * np.pi, n, endpoint=False)[:, None]
        ring = r * (u * np.cos(q) + v * np.sin(q))
        parts.append(
            add("rod", np.array([a + ring, b + ring]), mat, cap0=True, cap1=True)
        )
        kit.sharp(parts[-1], 50)

    def wheel(x, y, z, r, w):
        prof = [
            (0.45, -0.62),
            (0.52, -1),
            (0.86, -1),
            (0.96, -0.80),
            (1.0, -0.4),
            (1.0, 0.4),
            (0.96, 0.80),
            (0.86, 1),
            (0.52, 1),
            (0.45, 0.62),
        ]
        q = np.linspace(0, 2 * np.pi, 30, endpoint=False)
        parts.append(
            add(
                "tyre",
                np.array(
                    [
                        [
                            (
                                x + r * p * np.cos(a),
                                y + s * w / 2,
                                z + r * p * np.sin(a),
                            )
                            for a in q
                        ]
                        for p, s in prof
                    ]
                ),
                M["rubber"],
            )
        )
        hub = [(0.52, -0.7), (0.42, -0.6), (0.2, -0.75), (0.02, -0.75)]
        for sg in (1, -1):
            parts.append(
                add(
                    "hub",
                    np.array(
                        [
                            [
                                (
                                    x + r * p * np.cos(a),
                                    y + sg * s * w / 2,
                                    z + r * p * np.sin(a),
                                )
                                for a in q
                            ]
                            for p, s in hub
                        ]
                    ),
                    M["titanium"],
                )
            )

    ground = -3.92
    for sy in (1, -1):
        y = 3.79 * sy
        rod((17.75, y, -0.9), (17.75, y, ground + 0.95), 0.16, M["white"])
        rod((17.75, y, ground + 1.1), (17.75, y, ground + 0.58), 0.10, M["polished"])
        rod(
            (17.75, y - 0.62, ground + 0.58),
            (17.75, y + 0.62, ground + 0.58),
            0.09,
            M["white"],
        )
        rod((17.7, y, ground + 1.7), (17.6, y * 0.55, -1.7), 0.07, M["white"])
        for o in (0.46, -0.46):
            wheel(17.75, y + o, ground + 0.58, 0.58, 0.42)
        d = np.array(
            [
                [
                    (16.9, y + 0.28 * sy, -1.15),
                    (18.5, y + 0.28 * sy, -1.15),
                    (18.4, y + 0.24 * sy, -2.75),
                    (17.0, y + 0.24 * sy, -2.75),
                ],
                [
                    (16.9, y + 0.32 * sy, -1.15),
                    (18.5, y + 0.32 * sy, -1.15),
                    (18.4, y + 0.28 * sy, -2.75),
                    (17.0, y + 0.28 * sy, -2.75),
                ],
            ]
        )
        parts.append(add("door", d, M["white"], cap0=True, cap1=True))
        kit.sharp(parts[-1], 40)
    rod((5.07, 0, -1.8), (5.07, 0, ground + 0.9), 0.12, M["white"])
    rod((5.07, 0, ground + 1.0), (5.07, 0, ground + 0.38), 0.075, M["polished"])
    rod((5.07, -0.35, ground + 0.38), (5.07, 0.35, ground + 0.38), 0.06, M["white"])
    rod((5.07, 0, ground + 1.3), (6.3, 0, -1.95), 0.06, M["white"])
    for o in (0.25, -0.25):
        wheel(5.07, o, ground + 0.38, 0.38, 0.22)
    return kit.join(parts, "Airliner_Gear")


def details(M):
    out = []
    for x, h, c, up in (
        (7.6, 0.42, 0.42, 1),
        (13.2, 0.42, 0.42, 1),
        (20.8, 0.30, 0.34, 1),
        (11.0, 0.42, 0.42, -1),
        (25.5, 0.34, 0.36, -1),
    ):
        top, bot, _, _ = af.fuselage(x)
        z0 = top - 0.05 if up > 0 else bot + 0.05
        rows = []
        for f in (0, 0.6, 0.92, 1.0):
            q = np.linspace(0, 2 * np.pi, 10, endpoint=False)
            cc = c * (1 - 0.45 * f) * (1 if f < 1 else 0.6)
            rows.append(
                np.stack(
                    [
                        x + 0.30 * f + cc / 2 * np.cos(q),
                        0.035 * (1 - 0.5 * f) * np.sin(q),
                        np.full(10, z0 + up * h * f),
                    ],
                    -1,
                )
            )
        out.append(add("blade", np.array(rows), M["white"], cap0=True, cap1=True))
    # APU outlet
    q = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    t, b, w, mid = af.fuselage(af.LENGTH)

    def ring(r, x):
        return np.stack(
            [np.full(24, x), r * w * np.cos(q), mid + r * w * np.sin(q)], -1
        )

    out.append(
        add(
            "apu",
            np.array(
                [
                    ring(1.0, af.LENGTH - 0.02),
                    ring(1.02, af.LENGTH + 0.10),
                    ring(0.8, af.LENGTH + 0.10),
                    ring(0.7, af.LENGTH - 0.0),
                    ring(0.02, af.LENGTH - 0.0),
                ]
            ),
            M["hot"],
        )
    )
    st = np.array(af.wing_stations())
    for sign, mat in ((1, M["red"]), (-1, M["green"])):
        i = 40
        le, y, z = st[i, 0], st[i, 1], st[i, 2]
        rows = [
            (le + 0.02 + d, sign * y, z + 0.035, 0.06 * s + 0.004, 0.05 * s + 0.004)
            for d, s in ((-0.10, 0), (-0.07, 0.7), (0.0, 1), (0.10, 1), (0.2, 0.6))
        ]
        out.append(pod("nav", rows, mat, 10))
    for z, x in ((2.07, 16.2),):
        out.append(
            pod(
                "beacon",
                [
                    (x - 0.12, 0, z, 0.01, 0.01),
                    (x - 0.08, 0, z, 0.08, 0.10),
                    (x + 0.08, 0, z, 0.08, 0.10),
                    (x + 0.12, 0, z, 0.01, 0.01),
                ],
                M["red"],
                12,
            )
        )
    return out


def build(bake=True):
    M = dict(
        fuselage=kit.material(
            "Airliner_Fuselage",
            base="fuselage_base.webp",
            orm="fuselage_orm.png",
            normal="fuselage_normal.webp",
            ao=True,
            coat=0.35,
        ),
        wings=kit.material(
            "Airliner_Wings",
            base="wings_base.webp",
            orm="wings_orm.png",
            normal="wings_normal.webp",
            ao=True,
        ),
        polished=kit.material("Airliner_PolishedMetal", (0.86, 0.87, 0.88), 0.16, 1.0),
        titanium=kit.material("Airliner_Titanium", (0.42, 0.43, 0.45), 0.34, 1.0),
        hot=kit.material("Airliner_HotSection", (0.36, 0.32, 0.29), 0.42, 1.0),
        duct=kit.material("Airliner_Duct", (0.42, 0.43, 0.44), 0.45),
        dark=kit.material("Airliner_Dark", (0.012, 0.012, 0.014), 0.55),
        rubber=kit.material("Airliner_Rubber", (0.022, 0.022, 0.023), 0.72),
        white=kit.material("Airliner_WhitePaint", (0.78, 0.785, 0.78), 0.32),
        red=kit.material(
            "Airliner_LightRed", (0.5, 0.01, 0.01), 0.12, emission=(0.9, 0.02, 0.01)
        ),
        green=kit.material(
            "Airliner_LightGreen", (0.01, 0.35, 0.08), 0.12, emission=(0.01, 0.6, 0.12)
        ),
    )
    M["titanium"].use_backface_culling = False
    body = [fuselage(M["fuselage"])]
    left = [
        surface("Wing_L", af.wing_stations(), "wing_top", "wing_bottom", M["wings"], 1),
        surface("Stab_L", af.stab_stations(), "stab_top", "stab_bottom", M["wings"], 1),
        surface("Fin", af.fin_stations(), "fin", "fin", M["wings"], upright=True),
        belly(M["wings"]),
    ]
    left += flap_fairings(M["wings"], 1)
    el, fan_l = engine(M, 1)
    right = [
        surface(
            "Wing_R", af.wing_stations(), "wing_top", "wing_bottom", M["wings"], -1
        ),
        surface(
            "Stab_R", af.stab_stations(), "stab_top", "stab_bottom", M["wings"], -1
        ),
    ]
    right += flap_fairings(M["wings"], -1)
    er, fan_r = engine(M, -1)
    if bake:
        kit.bake_ao(body, "fuselage_orm.png", (1024, 512))
        atlas = [
            o
            for o in left + el
            if o.data.materials[0] == M["wings"]
            and o.name.split(".")[0] in ("Wing_L", "Stab_L", "Cowl")
        ]
        kit.bake_ao(atlas, "wings_orm.png", (1024, 512))
    ob = kit.join(body + left + right + el + er + details(M), "Airliner_Body")
    g = gear(M)
    root = bpy.data.objects.new("Airliner", None)
    bpy.context.scene.collection.objects.link(root)
    for o in (ob, fan_l, fan_r, g):
        o.parent = root
    return root


if __name__ == "__main__":
    kit.reset()
    build()
    bpy.ops.wm.save_as_mainfile(
        filepath=str(kit.WORK / "airliner.blend"), compress=True
    )
    kit.export(["Airliner"], "airliner.glb")
    print(
        "TRIS",
        sum(
            len(p.vertices) - 2
            for o in bpy.data.objects
            if o.type == "MESH"
            for p in o.data.polygons
        ),
    )
