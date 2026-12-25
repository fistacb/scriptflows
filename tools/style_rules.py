"""Look rules (画風, style_vocab.py): how the whole video is drawn. Inside Blender, from camera_rules.apply.

  normal  nothing (the material's own shading)
  anime   (toon_test.py variant v3, adopted 2026-10-16)
          - toon shading, 2 steps: white Diffuse -> Shader to RGB -> grey / lref -> ColorRamp (Constant):
            below 0.5 the shadow (0.3 x), above it the lit step = the material's own colour; the light's hue kept
          - outline: inverted hull (Solidify, flipped normals, black emission, backface culling), 0.4 % of the
            character's height; none on character.json toon "no_outline" (the face's planes: their shape keys turn
            the hull inside out; the hair shell: lines in its hollows)
          - motion on twos: Stepped (frame_step 2, one phase) on every F-Curve of the armature and of the
            character's shape keys (mouth, blinks). The camera stays smooth.

The character's values: character.json "toon": {"no_outline": [...], "outline_ratio": 0.004, "lref": 0.8};
written into the shot list by script2video.write_shots (spec["character"]["toon"]). Without them: outline on
every mesh, 0.004.
Order (演出の層/README.md): apply() after the material's own colour and before cast_rules (stone, plamo wrap the
toon), finish() at the very end (after face_rules: the face's keys exist then; the outline material is added after
cast so the cast group never wraps it). reset() undoes both: the clip .blend is saved with them in it.
"""
import json
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_vocab  # noqa: E402

PREFIX = "Rule_Toon"
OUTLINE_MAT = PREFIX + "_outline"
HULL = PREFIX + "_hull"
RAMP = [(0.0, 0.3), (0.5, 1.0)]  # (lit level / lref, brightness) steps
LREF = 0.8  # the lit level that counts as full light (measured with toon_test.py --variant calib)
OUTLINE = 0.004  # hull thickness, part of the character's height
OUTLINE_COLOR = (0.02, 0.012, 0.012, 1)


def _style(spec):
    s = (spec or {}).get("style") or style_vocab.DEFAULT
    assert s in style_vocab.STYLES, f"unknown style {s}"
    return s


def _toon(spec):
    return ((spec or {}).get("character") or {}).get("toon") or {}


def _objects(arm):
    import camera_rules
    return [o for o in bpy.context.scene.objects if o.type == "MESH" and camera_rules.belongs_to(o, arm)]


def _held(arm):
    """Objects parented to the rig that carry their own keys (a held item, retarget_kimodo.py items[].object)."""
    return [o for o in bpy.context.scene.objects if o.parent == arm and o.animation_data and o.animation_data.action]


def _materials(objs):
    mats = []
    for o in objs:
        for m in o.data.materials:
            if m and m.use_nodes and m.node_tree and m not in mats and not m.name.startswith(PREFIX):
                mats.append(m)
    return mats


def _fcurves(idb):
    ad = idb.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    if hasattr(act, "fcurves") and len(act.fcurves):
        return list(act.fcurves)
    return [fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags for fc in cb.fcurves]


def _feed(nt, src, dst):
    if isinstance(src, bpy.types.NodeSocket):
        nt.links.new(src, dst)
    else:
        dst.default_value = src


def _source(sock):
    return sock.links[0].from_socket if sock.links else sock.default_value


def _shade(m, lref):
    nt = m.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None or not bsdf.outputs[0].links:
        return False
    dsts = [ln.to_socket for ln in bsdf.outputs[0].links]
    m["rule_toon_bsdf"] = bsdf.name
    m["rule_toon_dst"] = json.dumps([[s.node.name, s.node.inputs[:].index(s)] for s in dsts])  # ID properties hold no strings in lists
    n = 0

    def N(kind):
        nonlocal n
        node = nt.nodes.new(kind)
        node.name = f"{PREFIX}{n:02d}"
        n += 1
        return node
    diff = N("ShaderNodeBsdfDiffuse")
    diff.inputs["Color"].default_value = (1, 1, 1, 1)
    if bsdf.inputs["Normal"].links:
        nt.links.new(bsdf.inputs["Normal"].links[0].from_socket, diff.inputs["Normal"])
    s2r = N("ShaderNodeShaderToRGB")
    nt.links.new(diff.outputs[0], s2r.inputs[0])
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
    els[0].position, v = RAMP[0]
    els[0].color = (v, v, v, 1)
    for p, v in RAMP[1:]:
        els.new(p).color = (v, v, v, 1)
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
    _feed(nt, _source(bsdf.inputs["Base Color"]), m1.inputs["A"])
    nt.links.new(ramp.outputs["Color"], m1.inputs["B"])
    m2 = N("ShaderNodeMix")
    m2.data_type = "RGBA"
    m2.blend_type = "MULTIPLY"
    m2.inputs["Factor"].default_value = 1.0
    nt.links.new(m1.outputs["Result"], m2.inputs["A"])
    nt.links.new(tint.outputs["Result"], m2.inputs["B"])
    em = N("ShaderNodeEmission")
    nt.links.new(m2.outputs["Result"], em.inputs["Color"])
    em.inputs["Strength"].default_value = 1.0  # the lit step shows the material's own colour
    out = em.outputs[0]
    a = bsdf.inputs["Alpha"]
    if a.links or a.default_value < 1.0:
        tr = N("ShaderNodeBsdfTransparent")
        mix = N("ShaderNodeMixShader")
        _feed(nt, _source(a), mix.inputs["Fac"])
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        out = mix.outputs[0]
    for s in dsts:
        nt.links.new(out, s)
    return True


def _outline_material():
    m = bpy.data.materials.get(OUTLINE_MAT) or bpy.data.materials.new(OUTLINE_MAT)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = OUTLINE_COLOR
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    m.use_backface_culling = True
    if hasattr(m, "use_backface_culling_shadow"):
        m.use_backface_culling_shadow = True
    return m


def reset(arm):
    """The materials, meshes and F-Curves back as they were (a saved clip is saved with the look in it)."""
    for m in bpy.data.materials:
        if not (m.use_nodes and m.node_tree and "rule_toon_bsdf" in m):
            continue
        nt = m.node_tree
        for n in [n for n in nt.nodes if n.name.startswith(PREFIX)]:
            nt.nodes.remove(n)
        bsdf = nt.nodes.get(m["rule_toon_bsdf"])
        for name, i in json.loads(m.get("rule_toon_dst", "[]")):
            node = nt.nodes.get(name)
            if bsdf is not None and node is not None and i < len(node.inputs):
                nt.links.new(bsdf.outputs[0], node.inputs[i])
        del m["rule_toon_bsdf"]
        if "rule_toon_dst" in m:
            del m["rule_toon_dst"]
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        for mod in [x for x in o.modifiers if x.name.startswith(HULL)]:
            o.modifiers.remove(mod)
        mats = o.data.materials
        for i in reversed(range(len(mats))):
            if mats[i] is not None and mats[i].name.startswith(OUTLINE_MAT):
                mats.pop(index=i)
    for m in [m for m in bpy.data.materials if m.name.startswith(OUTLINE_MAT) and m.users == 0]:
        bpy.data.materials.remove(m)
    for idb in [arm] + [o.data.shape_keys for o in bpy.data.objects if o.type == "MESH" and o.data.shape_keys] + _held(arm):
        for fc in _fcurves(idb):
            for mod in [x for x in fc.modifiers if x.type == "STEPPED" and x.frame_step == 2.0 and x.frame_offset == 1.0]:
                fc.modifiers.remove(mod)


def apply(arm, spec):
    """The shading (before cast_rules). '' for normal."""
    assert set(style_vocab.STYLES) == {"normal", "anime"}, "style_vocab.py and the rules differ"
    if _style(spec) != "anime":
        return ""
    lref = float(_toon(spec).get("lref", LREF))
    mats = _materials(_objects(arm))
    done = sum(_shade(m, lref) for m in mats)
    return f"style anime: toon {done}/{len(mats)} materials"


def finish(arm, spec):
    """The outline and the twos (after face_rules). '' for normal."""
    if _style(spec) != "anime":
        return ""
    toon = _toon(spec)
    skip = set(toon.get("no_outline") or [])
    objs = _objects(arm)
    zs = [(o.matrix_world @ Vector(c)).z for o in objs for c in o.bound_box]
    H = (max(zs) - min(zs)) if zs else 1.0
    t_world = float(toon.get("outline_ratio", OUTLINE)) * H
    mat = _outline_material()
    done, hulls = set(), 0
    for o in objs:
        if o.name in skip:
            continue
        me = o.data
        if me.name not in done:
            me.materials.append(mat)
            done.add(me.name)
        s = o.matrix_world.to_scale()
        sc = (abs(s.x) + abs(s.y) + abs(s.z)) / 3 or 1.0
        mod = o.modifiers.new(HULL, "SOLIDIFY")
        mod.thickness = t_world / sc
        mod.offset = 1.0
        mod.use_flip_normals = True
        mod.use_rim = False
        mod.material_offset = len(me.materials) - 1
        mod.material_offset_rim = len(me.materials) - 1
        hulls += 1
    keep = set(json.loads(arm.get("anim_smooth") or "[]"))  # retarget_kimodo.py: the body's travel stays smooth
    fcs = [fc for fc in _fcurves(arm) if fc.data_path not in keep]
    nf = 0
    for o in objs:
        if o.data.shape_keys is not None:
            f = _fcurves(o.data.shape_keys)
            nf += len(f)
            fcs += f
    for o in _held(arm):  # a held object keyed by retarget_kimodo.py (items[].object) moves on the same twos
        fcs += _fcurves(o)
    for fc in fcs:
        mod = fc.modifiers.new("STEPPED")
        mod.frame_step = 2.0
        mod.frame_offset = 1.0
    return f"outline {hulls} meshes {t_world:.4f}, on twos {len(fcs)} fcurves (face {nf}, smooth {len(keep)})"
