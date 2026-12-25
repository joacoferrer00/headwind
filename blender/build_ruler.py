"""The tower: a triangular scale ruler standing upright. Aluminium core, white engraved strips, blue flutes."""

import bmesh
import bpy
import kit
import numpy as np
import paths as P

MM = P.MM


def section():
    """Outline of one third of the profile, from corner to corner, as (x, y, kind).

    Built for the face that looks along -Y. kind: 0 strip, 1 flute, 2 bare corner.
    """
    half = P.FACE / 2
    inr = P.FACE / (2 * np.sqrt(3))
    r = 1.5  # corner radius
    cut = r * np.sqrt(3)  # distance from the sharp corner to the tangent point
    g0 = half - cut - 0.42 - P.STRIP - 0.16  # half width of the flute mouth
    pts = []
    pts.append((-half + cut, 0.0, 2))
    pts.append((-half + cut + 0.30, 0.0, 2))
    pts.append((-half + cut + 0.42, 0.10, 0))  # laminate edge, raised 0.1 mm
    pts.append((-g0 - 0.16, 0.10, 0))
    pts.append((-g0 - 0.04, 0.06, 2))
    pts.append((-g0, -0.04, 1))
    depth = 2.3
    for t in np.linspace(-1, 1, 13):
        pts.append(
            (
                g0 * 0.985 * t,
                -0.25 - depth * np.sqrt(max(0.0, 1 - (t * 0.985) ** 2)) ** 0.9,
                1,
            )
        )
    pts.append((g0, -0.04, 1))
    pts.append((g0 + 0.04, 0.06, 2))
    pts.append((g0 + 0.16, 0.10, 0))
    pts.append((half - cut - 0.42, 0.10, 0))
    pts.append((half - cut - 0.30, 0.0, 2))
    pts.append((half - cut, 0.0, 2))
    out = [(x, -inr - y, k) for x, y, k in pts]
    cy = -inr + r  # rounded corner on the right, 120 degrees
    cx = half - cut
    for a in np.radians(np.linspace(-90, 30, 9))[1:-1]:
        out.append((cx + r * np.cos(a), cy + r * np.sin(a), 2))
    return out


def build():
    face = kit.material(
        "Ruler_Face",
        base="ruler_base.webp",
        orm="ruler_orm.webp",
        normal="ruler_normal.webp",
    )
    alu = kit.material(
        "Ruler_Aluminium",
        (0.74, 0.75, 0.76),
        0.30,
        1.0,
        orm="brushed_orm.webp",
        normal="brushed_normal.webp",
        normal_scale=0.5,
        detail_scale=(1, 1),
    )
    flute = kit.material(
        "Ruler_Flute",
        (0.018, 0.060, 0.215),
        0.30,
        1.0,
        orm="brushed_orm.webp",
        normal="brushed_normal.webp",
        normal_scale=0.4,
        detail_scale=(1, 1),
    )
    mats = [face, flute, alu]
    outline = []
    for i in range(3):
        a = 2 * np.pi * i / 3
        for x, y, k in section():
            outline.append(
                (
                    x * np.cos(a) - y * np.sin(a),
                    x * np.sin(a) + y * np.cos(a),
                    k,
                    i,
                    x,
                    y,
                )
            )
    m = len(outline)
    H = P.RULER_HEIGHT
    bev = 0.7
    # rings: chamfered foot, body, chamfered head; the inset shrinks towards the axis
    levels = [
        (0.0, 1.0),
        (0.22, 0.5),
        (0.45, 0.17),
        (bev, 0.0),
        (H - bev, 0.0),
        (H - 0.45, 0.17),
        (H - 0.22, 0.5),
        (H, 1.0),
    ]
    xy = np.array([(o[0], o[1]) for o in outline])
    nxt = np.roll(xy, -1, 0)

    # the end chamfer moves each point along the normal of its face, and round the corners along the arc
    def outward(o):
        x, i = o[4], o[3]
        lim = P.FACE / 2 - 1.5 * np.sqrt(3)
        a = (
            -np.pi / 2
            if x <= lim + 1e-6
            else np.arctan2(o[5] + P.FACE / (2 * np.sqrt(3)) - 1.5, x - lim)
        )
        a += 2 * np.pi * i / 3
        return np.cos(a), np.sin(a)

    nrm = np.array([outward(o) for o in outline])
    V = (
        np.concatenate(
            [np.column_stack([xy - nrm * bev * s, np.full(m, z)]) for z, s in levels]
        )
        * MM
    )
    faces, luv, idx = [], [], []
    per = np.linalg.norm(nxt - xy, axis=1)
    run = np.concatenate([[0], np.cumsum(per)])
    half = P.FACE / 2
    inner = half - 1.5 * np.sqrt(3) - 0.42
    for i in range(len(levels) - 1):
        for j in range(m):
            k = (j + 1) % m
            faces.append((i * m + j, i * m + k, (i + 1) * m + k, (i + 1) * m + j))
            a, b = outline[j], outline[k]
            z0, z1 = levels[i][0], levels[i + 1][0]
            is_strip = a[2] == 0 and b[2] == 0 and a[3] == b[3] and abs(a[4] - b[4]) > 5
            kind = 0 if is_strip and i == 3 else 1 if a[2] == 1 and b[2] == 1 else 2
            idx.append(kind)
            if kind == 0:

                def u(x):
                    return (
                        (x + inner) / (2 * P.STRIP)
                        if x < 0
                        else 1 - (inner - x) / (2 * P.STRIP)
                    )

                luv += [
                    (u(a[4]), z0 / H),
                    (u(b[4]), z0 / H),
                    (u(b[4]), z1 / H),
                    (u(a[4]), z1 / H),
                ]
            else:  # brushed along the length, one tile per 24 mm
                s0, s1 = run[j] / 24, run[j + 1] / 24
                luv += [(s0, z0 / 60), (s1, z0 / 60), (s1, z1 / 60), (s0, z1 / 60)]
    for ring, rev in ((0, True), (len(levels) - 1, False)):
        f = [ring * m + j for j in range(m)]
        f = f[::-1] if rev else f
        faces.append(tuple(f))
        idx.append(2)
        luv += [(V[q][0] / MM / 24, V[q][1] / MM / 24) for q in f]
    ob = kit.mesh_object("Ruler", V, faces, None, luv)
    for mt in mats:
        ob.data.materials.append(mt)
    ob.data.polygons.foreach_set("material_index", idx)
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    kit.sharp(ob, 28)
    for p in ob.data.polygons:  # flat end faces
        if abs(p.normal.z) > 0.99:
            p.use_smooth = False
    return ob


if __name__ == "__main__":
    kit.reset()
    build()
    bpy.ops.wm.save_as_mainfile(filepath=str(kit.WORK / "ruler.blend"), compress=True)
    kit.export(["Ruler"], "ruler.glb")
