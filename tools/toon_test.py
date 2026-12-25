"""Toon look test (アニメ調の試し描き). Re-renders a saved clip without touching its motion.

  blender -b CLIP.blend --python toon_test.py -- SHOTS.json --variant 0|1|2|3|la|calib --frames A B --out DIR
        [--lref L] [--percent 50] [--samples 16] [--still F F ...]

The clip gets its shots first, like apply_shots.py (camera_rules.apply), then one look on top:
  0      as it is
  1      toon shading: white Diffuse -> Shader to RGB -> ColorRamp (Constant, 3 steps) times the material's own colour
  2      1 + outline by the inverted hull (Solidify, flipped normals, black material with backface culling)
  3      2 + the character's armature on twos (Stepped modifier, frame_step 2 on every F-Curve); camera untouched
  la     1 + Line Art (Grease Pencil) instead of the hull
  calib  white Diffuse through Shader to RGB as emission, character only, to EXR: measures the light level (--lref)
  v2     3 with a darker 2-step ramp (--ramp), the hair's hull per --hair, and the face's shape keys on twos too
         [--ramp "0:0.55,0.5:1.0"]  (lit level / lref, brightness) pairs
         [--hair full|outer|outer_thin|none]  outer: no hull in the hair's hollows (vertex group by concavity)
  v3     v2 without the hull on the face's planes (face, face_parts): their shape keys fold the hull inside out
Test only: script2video.py does not call this.
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import camera_rules  # noqa: E402

RAMP = [(0.0, 0.62), (0.30, 0.82), (0.55, 1.0)]  # (lit level / lref, brightness) steps of the toon ramp
OUTLINE = 0.004  # hull thickness, part of the character's height


def arg(argv, name, default=None, n=1):
    if name not in argv:
        return default
    i = argv.index(name)
    return argv[i + 1] if n == 1 else argv[i + 1:i + 1 + n]


def char_objects(arm):
    return [o for o in bpy.context.scene.objects if o.type == "MESH" and camera_rules.belongs_to(o, arm)]


def char_materials(objs):
    mats = []
    for o in objs:
        for m in o.data.materials:
            if m and m.node_tree and m not in mats:
                mats.append(m)
    return mats


def height(objs):
    import mathutils
    zs = [(o.matrix_world @ mathutils.Vector(c)).z for o in objs for c in o.bound_box]
    return max(zs) - min(zs)


def mixing_point(m):
    """(principled node, the socket it feeds). With a Rule_Cast group in the way the toon goes before it."""
    nt = m.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None or not bsdf.outputs[0].links:
        return None, None
    return bsdf, bsdf.outputs[0].links[0].to_socket


def source(nt, sock):
    """What feeds a socket: the linked socket, or its value."""
    return sock.links[0].from_socket if sock.links else sock.default_value


def feed(nt, src, dst):
    if isinstance(src, bpy.types.NodeSocket):
        nt.links.new(src, dst)
    else:
        dst.default_value = src


def toon(m, lref, calib=False, ramp_steps=None):
    ramp_steps = ramp_steps or RAMP
    nt = m.node_tree
    bsdf, dst = mixing_point(m)
    if bsdf is None:
        print("toon: skip", m.name)
        return
    N = nt.nodes.new
    diff = N("ShaderNodeBsdfDiffuse")
    diff.inputs["Color"].default_value = (1, 1, 1, 1)
    if bsdf.inputs["Normal"].links:
        nt.links.new(bsdf.inputs["Normal"].links[0].from_socket, diff.inputs["Normal"])
    s2r = N("ShaderNodeShaderToRGB")
    nt.links.new(diff.outputs[0], s2r.inputs[0])
    em = N("ShaderNodeEmission")
    if calib:
        nt.links.new(s2r.outputs["Color"], em.inputs["Color"])
        nt.links.new(em.outputs[0], dst)
        return
    bw = N("ShaderNodeRGBToBW")
    nt.links.new(s2r.outputs["Color"], bw.inputs[0])
    norm = N("ShaderNodeMath")
    norm.operation = "MULTIPLY"
    nt.links.new(bw.outputs[0], norm.inputs[0])
    norm.inputs[1].default_value = 1.0 / lref
    ramp = N("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    els = ramp.color_ramp.elements
    while len(els) > 1:
        els.remove(els[-1])
    els[0].position, v = ramp_steps[0]
    els[0].color = (v, v, v, 1)
    for p, v in ramp_steps[1:]:
        e = els.new(p)
        e.color = (v, v, v, 1)
    nt.links.new(norm.outputs[0], ramp.inputs["Fac"])
    # the light's hue (dusk, fill): the lit colour over its own grey
    tint = N("ShaderNodeMix")
    tint.data_type = "RGBA"
    tint.blend_type = "DIVIDE"
    tint.inputs["Factor"].default_value = 1.0
    nt.links.new(s2r.outputs["Color"], tint.inputs["A"])
    nt.links.new(bw.outputs[0], tint.inputs["B"])
    m1 = N("ShaderNodeMix")
    m1.data_type = "RGBA"
    m1.blend_type = "MULTIPLY"
    m1.inputs["Factor"].default_value = 1.0
    feed(nt, source(nt, bsdf.inputs["Base Color"]), m1.inputs["A"])
    nt.links.new(ramp.outputs["Color"], m1.inputs["B"])
    m2 = N("ShaderNodeMix")
    m2.data_type = "RGBA"
    m2.blend_type = "MULTIPLY"
    m2.inputs["Factor"].default_value = 1.0
    nt.links.new(m1.outputs["Result"], m2.inputs["A"])
    nt.links.new(tint.outputs["Result"], m2.inputs["B"])
    nt.links.new(m2.outputs["Result"], em.inputs["Color"])
    em.inputs["Strength"].default_value = 1.0  # the lit step shows the material's own colour
    out = em.outputs[0]
    a = bsdf.inputs["Alpha"]
    if a.links or a.default_value < 1.0:
        tr = N("ShaderNodeBsdfTransparent")
        mix = N("ShaderNodeMixShader")
        feed(nt, source(nt, a), mix.inputs["Fac"])
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        out = mix.outputs[0]
    nt.links.new(out, dst)


def outline_material():
    m = bpy.data.materials.new("toon_outline")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (0.02, 0.012, 0.012, 1)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    m.use_backface_culling = True
    for attr in ("use_backface_culling_shadow",):
        if hasattr(m, attr):
            setattr(m, attr, True)
    return m


def hollows_group(o, name="toon_hull_w"):
    """A vertex group: 1 where the surface bulges (silhouette, strand ridges), 0 in its hollows, where the hull
    would show through between strands. Concavity = the vertex against its neighbours' mean, along its normal."""
    me = o.data
    nb = [[] for _ in me.vertices]
    for e in me.edges:
        a, b = e.vertices
        nb[a].append(b)
        nb[b].append(a)
    L = sum(e.calc_length() if hasattr(e, "calc_length") else (me.vertices[e.vertices[0]].co - me.vertices[e.vertices[1]].co).length
            for e in me.edges) / max(1, len(me.edges))
    d = []
    for v in me.vertices:
        if not nb[v.index]:
            d.append(0.0)
            continue
        c = sum((me.vertices[j].co for j in nb[v.index]), v.co * 0) / len(nb[v.index])
        d.append((v.co - c).dot(v.normal) / L)
    # one smoothing pass, so a ridge's flanks fade instead of flickering vertex by vertex
    d = [(d[i] + sum(d[j] for j in nb[i])) / (1 + len(nb[i])) for i in range(len(d))]
    # valley folds (concave edges bent more than ~20 degrees): the hull there pokes through the next strand
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    for e in bm.edges:
        if len(e.link_faces) == 2 and not e.is_convex and e.calc_face_angle(0.0) > 0.35:
            for v in e.verts:
                d[v.index] = -1.0
    bm.free()
    g = o.vertex_groups.new(name=name)
    n1 = 0
    for i, x in enumerate(d):
        w = min(1.0, max(0.0, (x + 0.02) / 0.08))  # hollow (x <= -0.02) -> 0, flat-to-convex (x >= 0.06) -> 1
        g.add([i], w, "REPLACE")
        n1 += w > 0.5
    print("toon: hair hull group", o.name, f"{n1}/{len(d)} vertices kept")
    return g.name


def hull(objs, H, hair="full", hair_names=("hair_shell",), skip=()):
    mat = outline_material()
    done = set()
    t_world = OUTLINE * H
    for o in objs:
        if o.name in hair_names and hair == "none":
            continue
        if o.name in skip:
            print("toon: no hull on", o.name)
            continue
        me = o.data
        if me.name not in done:
            me.materials.append(mat)
            done.add(me.name)
        s = o.matrix_world.to_scale()
        sc = (abs(s.x) + abs(s.y) + abs(s.z)) / 3 or 1.0
        mod = o.modifiers.new("toon_hull", "SOLIDIFY")
        mod.thickness = t_world / sc
        mod.offset = 1.0
        mod.use_flip_normals = True
        mod.use_rim = False
        mod.material_offset = len(me.materials) - 1
        mod.material_offset_rim = len(me.materials) - 1
        if o.name in hair_names and hair in ("outer", "outer_thin"):
            mod.vertex_group = hollows_group(o)
            mod.thickness_vertex_group = 0.0
            if hair == "outer_thin":
                mod.thickness *= 0.5
    print("toon: hull", len(objs), "objects", f"{t_world:.4f} world units", "hair", hair)


def line_art(objs, H):
    col = bpy.data.collections.new("toon_la_src")
    bpy.context.scene.collection.children.link(col)
    for o in objs:
        col.objects.link(o)
    gpd = bpy.data.grease_pencils.new("toon_la")
    ob = bpy.data.objects.new("toon_la", gpd)
    bpy.context.scene.collection.objects.link(ob)
    layer = gpd.layers.new("Lines")
    mat = bpy.data.materials.new("toon_la_black")
    bpy.data.materials.create_gpencil_data(mat)
    mat.grease_pencil.color = (0.02, 0.012, 0.012, 1)
    gpd.materials.append(mat)
    mod = ob.modifiers.new("toon_la", "LINEART")
    mod.source_type = "COLLECTION"
    mod.source_collection = col
    mod.target_layer = layer.name
    mod.target_material = mat
    for k, v in (("radius", 0.0012 * H), ("thickness", 3)):
        if hasattr(mod, k):
            setattr(mod, k, v)
    print("toon: line art", {k: getattr(mod, k) for k in ("radius", "thickness") if hasattr(mod, k)})


def fcurves(idb):
    ad = idb.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    if hasattr(act, "fcurves") and len(act.fcurves):
        return list(act.fcurves)
    return [fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags for fc in cb.fcurves]


def on_twos(arm, face=False):
    """Stepped, frame_step 2, the same phase for the body and (face=True) the face's shape keys (mouth, blinks)."""
    fcs = fcurves(arm)
    nf = 0
    if face:
        for o in char_objects(arm):
            keys = o.data.shape_keys
            if keys is not None:
                f = fcurves(keys)
                nf += len(f)
                fcs += f
    for fc in fcs:
        mod = fc.modifiers.new("STEPPED")
        mod.frame_step = 2.0
        mod.frame_offset = 1.0
    print("toon: on twos", len(fcs), "fcurves", f"(face {nf})")


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(argv[0], encoding="utf-8"))
    variant = arg(argv, "--variant", "0")
    a, b = (int(x) for x in arg(argv, "--frames", n=2))
    out = arg(argv, "--out")
    lref = float(arg(argv, "--lref", "1.0"))
    sc = bpy.context.scene
    arm = bpy.data.objects.get("Mini_rig") or next(o for o in sc.objects if o.type == "ARMATURE")
    camera_rules.apply(arm, spec)
    objs = char_objects(arm)
    H = height(objs)
    print("toon: variant", variant, "objects", len(objs), f"H {H:.3f}")
    ramp_steps = None
    if variant in ("v2", "v3"):
        ramp_steps = [tuple(float(x) for x in s.split(":")) for s in arg(argv, "--ramp", "0:0.55,0.5:1.0").split(",")]
        print("toon: ramp", ramp_steps)
    if variant != "0":
        for m in char_materials(objs):
            toon(m, lref, calib=variant == "calib", ramp_steps=ramp_steps)
    if variant in ("2", "3"):
        hull(objs, H)
    if variant == "v2":
        hull(objs, H, hair=arg(argv, "--hair", "outer"))
    if variant == "v3":
        hull(objs, H, hair=arg(argv, "--hair", "outer"), skip=("face", "face_parts"))
    if variant == "la":
        line_art(objs, H)
    if variant == "3":
        on_twos(arm)
    if variant in ("v2", "v3"):
        on_twos(arm, face=True)
    sc.eevee.taa_render_samples = int(arg(argv, "--samples", "16"))
    sc.render.resolution_percentage = int(arg(argv, "--percent", "50"))
    im = sc.render.image_settings
    try:
        im.media_type = "IMAGE"
    except (AttributeError, TypeError):
        pass
    if variant == "calib":
        keep = set(objs) | {sc.camera}
        for o in sc.objects:
            if o.type == "MESH" and o not in keep:
                o.hide_render = True
        sc.render.film_transparent = True
        im.file_format = "OPEN_EXR"
        im.color_depth = "32"
    else:
        im.file_format = "PNG"
    os.makedirs(out, exist_ok=True)
    stills = [int(x) for x in argv[argv.index("--still") + 1:]] if "--still" in argv else None
    if stills:
        for f in stills:
            sc.frame_set(f)
            sc.render.filepath = os.path.join(out, f"f_{f:04d}")
            bpy.ops.render.render(write_still=True)
    else:
        sc.frame_start, sc.frame_end = a, b
        sc.render.filepath = os.path.join(out, "f_")
        bpy.ops.render.render(animation=True)
    print("TOON RENDERED", variant, out)


main()
