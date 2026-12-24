"""Small bpy helpers: meshes from numpy, glTF-ready materials, export."""

import math

import bmesh
import bpy
import numpy as np
from paths import ASSETS, WORK


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"


def collection(name):
    c = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    if name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(c)
    return c


def mesh_object(
    name, verts, faces, material=None, loop_uv=None, smooth=True, parent=None
):
    me = bpy.data.meshes.new(name)
    me.from_pydata(
        [tuple(map(float, v)) for v in verts], [], [tuple(map(int, f)) for f in faces]
    )
    if loop_uv is not None:
        me.uv_layers.new(name="UVMap").data.foreach_set(
            "uv", np.asarray(loop_uv, np.float32).ravel()
        )
    me.polygons.foreach_set("use_smooth", [smooth] * len(me.polygons))
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    if material:
        me.materials.append(material)
    if parent:
        ob.parent = parent
    return ob


def loft(rings, uv=None, closed=True, cap0=False, cap1=False):
    """Skin a (stations, points, 3) array. uv is (stations, points + 1 if closed, 2).

    Returns verts, faces and one uv per face corner.
    """
    rings = np.asarray(rings, float)
    n, m = rings.shape[:2]
    faces, luv = [], []
    for i in range(n - 1):
        for j in range(m if closed else m - 1):
            k = (j + 1) % m
            faces.append((i * m + j, i * m + k, (i + 1) * m + k, (i + 1) * m + j))
            if uv is not None:
                luv += [uv[i][j], uv[i][j + 1], uv[i + 1][j + 1], uv[i + 1][j]]
    for flag, i in ((cap0, 0), (cap1, n - 1)):
        if flag:
            f = [i * m + j for j in range(m)]
            faces.append(tuple(f[::-1]) if i == 0 else tuple(f))
            if uv is not None:
                idx = range(m - 1, -1, -1) if i == 0 else range(m)
                luv += [uv[i][j] for j in idx]
    return rings.reshape(-1, 3), faces, luv if uv is not None else None


def lathe(profile, n=64, axis="z"):
    """Turn (radius, height) points round an axis."""
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    p = np.asarray(profile, float)
    ring = np.stack(
        [p[:, :1] * np.cos(a), p[:, :1] * np.sin(a), np.repeat(p[:, 1:2], n, 1)], -1
    )
    return ring if axis == "z" else ring[..., [0, 2, 1]]


def recalc(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()


def sharp(ob, degrees=35):
    """Smooth shading that keeps creases above the given angle."""
    me = ob.data
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.set_sharp_from_angle(angle=math.radians(degrees))


def apply_modifiers(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.clear()
    ob.data = me


def bevel(ob, width, segments=3, degrees=35):
    m = ob.modifiers.new("Bevel", "BEVEL")
    m.width, m.segments, m.limit_method, m.angle_limit = (
        width,
        segments,
        "ANGLE",
        math.radians(degrees),
    )
    m.harden_normals = False
    apply_modifiers(ob)


def join(objs, name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    objs[0].name = objs[0].data.name = name
    return objs[0]


# ---------------------------------------------------------------- materials
def image(name, colour=False):
    im = bpy.data.images.get(name) or bpy.data.images.load(str(WORK / name))
    im.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    return im


def _occlusion_group():
    g = bpy.data.node_groups.get("glTF Material Output")
    if not g:
        g = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        g.interface.new_socket(
            "Occlusion", in_out="INPUT", socket_type="NodeSocketFloat"
        )
    return g


def material(
    name,
    colour=(0.8, 0.8, 0.8),
    rough=0.5,
    metal=0.0,
    base=None,
    orm=None,
    normal=None,
    normal_scale=1.0,
    detail_scale=None,
    ao=False,
    coat=0.0,
    transmission=0.0,
    ior=1.45,
    specular=0.5,
    emission=None,
):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*colour, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["IOR"].default_value = ior
    b.inputs["Specular IOR Level"].default_value = specular
    if coat:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = 0.06
    b.inputs["Transmission Weight"].default_value = transmission
    if emission:
        b.inputs["Emission Color"].default_value = (*emission, 1)
        b.inputs["Emission Strength"].default_value = 1.0

    def tex(im, is_colour=False, scaled=False):
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = image(im, is_colour) if isinstance(im, str) else im
        if scaled and detail_scale:
            mp = nt.nodes.new("ShaderNodeMapping")
            mp.inputs["Scale"].default_value = (*detail_scale, 1)
            uv = nt.nodes.new("ShaderNodeUVMap")
            uv.uv_map = "UVMap"
            nt.links.new(uv.outputs[0], mp.inputs[0])
            nt.links.new(mp.outputs[0], t.inputs[0])
        return t

    if base:
        nt.links.new(tex(base, True).outputs[0], b.inputs["Base Color"])
    if orm:
        t = tex(orm, scaled=base is None or not ao and detail_scale is not None)
        s = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(t.outputs[0], s.inputs[0])
        nt.links.new(s.outputs[1], b.inputs["Roughness"])
        nt.links.new(s.outputs[2], b.inputs["Metallic"])
        if ao:
            g = nt.nodes.new("ShaderNodeGroup")
            g.node_tree = _occlusion_group()
            nt.links.new(s.outputs[0], g.inputs[0])
    if normal:
        n = nt.nodes.new("ShaderNodeNormalMap")
        n.inputs["Strength"].default_value = normal_scale
        nt.links.new(tex(normal, scaled=True).outputs[0], n.inputs["Color"])
        nt.links.new(n.outputs[0], b.inputs["Normal"])
    return m


def bake_ao(objs, orm_name, size, samples=48, distance=0.02):
    """Bake ambient occlusion on the shared UVs and write it to the red channel of the ORM image."""
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = samples
    sc.world = sc.world or bpy.data.worlds.new("World")
    sc.world.light_settings.distance = distance
    target = bpy.data.images.new("ao_" + orm_name, *size)
    target.colorspace_settings.name = "Non-Color"
    target.generated_color = (1, 1, 1, 1)
    mats = {m for o in objs for m in o.data.materials}
    for m in mats:
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.image = target
        t.name = "bake"
        m.node_tree.nodes.active = t
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    sc.render.bake.margin = 6
    bpy.ops.object.bake(type="AO", use_clear=False)
    for m in mats:
        m.node_tree.nodes.remove(m.node_tree.nodes["bake"])
    im = image(orm_name)
    w, h = im.size
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)
    ao = np.empty(size[0] * size[1] * 4, np.float32)
    target.pixels.foreach_get(ao)
    ao = ao.reshape(size[1], size[0], 4)[..., 0]
    ao = np.maximum(
        ao, 0.35
    )  # skin buried in the fuselage bakes to black and would bleed out at the joint
    ky, kx = h // size[1], w // size[0]
    px[..., 0] = np.repeat(np.repeat(ao, ky, 0), kx, 1)
    im.pixels.foreach_set(px.ravel())
    im.update()
    im.filepath_raw = str(WORK / orm_name.replace(".png", ".webp"))
    im.file_format = "WEBP"
    im.save(quality=90)
    im.source = "FILE"
    im.reload()


def export(root_names, filename):
    """Write a .glb with meshopt geometry and WebP textures into the assets folder."""
    bpy.ops.object.select_all(action="DESELECT")

    def pick(o):
        o.hide_set(False)
        o.select_set(True)
        for c in o.children:
            pick(c)

    for r in root_names:
        pick(bpy.data.objects[r])
    bpy.ops.export_scene.gltf(
        filepath=str(ASSETS / filename),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=True,
        export_image_format="AUTO",
        export_meshopt_compression_enable=True,
        export_meshopt_extension="EXT_meshopt_compression",
        export_materials="EXPORT",
        export_animations=False,
        export_extras=False,
    )
