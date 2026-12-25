"""Transform rules (変身): a splat character turns into another form (fx_vocab "transform", called by fx_rules).

The character is the splat object with the "mouth_inputs" key (sf-splat-character); its points follow the
invisible proxy mesh through the GN group splat_bind (Object Info -> the proxy, Named Attribute "rest_co").
The after form is an asset folder assets/transform/<into>/ (rules: assets/transform/README.md):
    after.blend  "after_splat"  a GAUSSIAN_SPLAT point cloud, in the character splat's own space, rest pose
                 "after_proxy"  (optional) a mesh with the proxy's vertices in the same order, in the after shape
                                (its shape key "after" if it has one, else its vertices). Without it: same shape.
    after.json   {"same_points": false, "keep_eyes": false}
                 same_points: the after splat is the character's own points recoloured (same count and order,
                              same positions): morph then changes colour on the same points.
                 keep_eyes:   the character's eye objects stay on the after form.

How (one wave front for every theme):
  proxy B = a copy of the proxy, with GN "after_shape" before its Armature: position + off * s, where off is the
  after shape - the rest shape and s goes 0 -> 1 as the front passes each vertex. The after splat B rides proxy B
  and binds to it at "rest_co_b" (= rest + off: its points sit on the after shape), or at "rest_co" when it is
  the same points. At the end of both splat_bind groups a transition sets opacity / size / colour per point:
  s from the point's wave coordinate "hw" and the keyed value tf_front.
    flash     white flash; B (already in the after shape) replaces A in 3 frames at the flash's peak
    dissolve  feet -> head, a glowing edge; A goes, B comes (B already in the after shape)
    morph     from the waist outwards. Same points: A hidden, B's colour goes from A's to its own while proxy B
              changes shape. Other points: A and B both ride proxy B as it changes shape, and cross-fade on a
              wide soft edge.
  e["done"] (a transform in an earlier clip): the after form for the whole clip.
Everything added is named "Rule_Fx_Transform..."; reset() puts the character back (called by fx_rules.apply).
Blender 5.3: GN cannot carry 4 components -> radiance:base is stored back as FLOAT_COLOR (alpha works) and the
opacity read from a FLOAT copy "op"; modifier inputs cannot be keyed -> Value nodes tf_<name> are keyed.
"""
import json
import os

import bpy
import numpy as np
from mathutils.kdtree import KDTree

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "transform")
PREFIX = "Rule_Fx_Transform"
C0 = 0.28209479
# theme -> (edge, glow) in splat units (body height about 1.04)
LOOK = {"flash": (0.035, 0.0), "dissolve": (0.035, 1.0), "morph_same": (0.07, 0.6), "morph": (0.10, 0.3)}


# ---------------------------------------------------------------- attributes
def _get(attrs, name, w, kind="vector"):
    d = attrs[name].data
    v = np.empty(len(d) * w, np.float32)
    d.foreach_get(kind, v)
    return v.reshape(-1, w)


def _put(attrs, name, typ, arr, kind):
    if name in attrs:
        attrs.remove(attrs[name])
    dt = {"INT": np.int32, "BOOLEAN": np.bool_}.get(typ, np.float32)
    attrs.new(name, typ, "POINT").data.foreach_set(kind, np.ascontiguousarray(arr, dt).ravel())


def _rad(attrs):
    a = attrs["radiance:base"]
    return _get(attrs, "radiance:base", 4, "color" if a.data_type == "FLOAT_COLOR" else "vector")


# ---------------------------------------------------------------- the wave
_rng = np.random.default_rng(7)
_K1 = _rng.normal(size=(6, 3))
_K1 = _K1 / np.linalg.norm(_K1, axis=1, keepdims=True) * 22.0
_P1 = _rng.uniform(0, 6.283, 6)
_K2 = _rng.normal(size=(6, 3))
_K2 = _K2 / np.linalg.norm(_K2, axis=1, keepdims=True) * 70.0
_P2 = _rng.uniform(0, 6.283, 6)


def _noise(p):  # smooth-ish, about [-1, 1]: coarse + fine sines
    return 1.2 * np.sin(p @ _K1.T + _P1).mean(1) + 0.4 * np.sin(p @ _K2.T + _P2).mean(1)


def _wave(theme, rest):
    """hw(points) for the theme; the waist of the rest proxy is where morph starts."""
    lo, hi = rest.min(0), rest.max(0)
    h = hi[2] - lo[2]
    if theme == "morph":
        origin = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + 0.385 * h], np.float32)
        return lambda p: (np.linalg.norm(p - origin, axis=1) + 0.034 * h * _noise(p)) / h
    return lambda p: (p[:, 2] - lo[2] + 0.048 * h * _noise(p)) / h


# ---------------------------------------------------------------- GN pieces
def _value(g, name, default):
    n = g.nodes.new("ShaderNodeValue")
    n.name = n.label = "tf_" + name
    n.outputs[0].default_value = default
    return n.outputs[0]


def _math(g, op, x, y):
    m = g.nodes.new("ShaderNodeMath")
    m.operation = op
    for i, v in enumerate((x, y)):
        if isinstance(v, (int, float)):
            m.inputs[i].default_value = v
        else:
            g.links.new(v, m.inputs[i])
    return m.outputs[0]


def _named(g, name, typ):
    n = g.nodes.new("GeometryNodeInputNamedAttribute")
    n.data_type = typ
    n.inputs["Name"].default_value = name
    return n.outputs["Attribute"]


def _passed(g, front, edge, hw):
    """s = 1 where the front has passed (hw < front - edge), 0 ahead of it, smooth in between."""
    mr = g.nodes.new("ShaderNodeMapRange")
    mr.clamp = True
    mr.interpolation_type = "SMOOTHSTEP"
    g.links.new(hw, mr.inputs["Value"])
    g.links.new(_math(g, "SUBTRACT", front, edge), mr.inputs["From Min"])
    g.links.new(_math(g, "ADD", front, edge), mr.inputs["From Max"])
    mr.inputs["To Min"].default_value = 1.0
    mr.inputs["To Max"].default_value = 0.0
    return mr.outputs["Result"]


def _add_transition(g):
    """At the end of a splat_bind copy: opacity, size and colour from the front (see the module doc)."""
    out = next(n for n in g.nodes if n.bl_idname == "NodeGroupOutput")
    last = out.inputs["Geometry"].links[0].from_socket
    k = {nm: _value(g, nm, d) for nm, d in (("front", 99.0), ("edge", 0.05), ("mode", 0.0), ("always", 0.0),
                                            ("colormix", 0.0), ("glow", 0.0))}
    s = _passed(g, k["front"], k["edge"], _named(g, "hw", "FLOAT"))
    one_s = _math(g, "SUBTRACT", 1.0, s)
    vis = _math(g, "ADD", _math(g, "MULTIPLY", _math(g, "SUBTRACT", 1.0, k["mode"]), one_s), _math(g, "MULTIPLY", k["mode"], s))
    vis = _math(g, "MAXIMUM", vis, k["always"])
    cm = _math(g, "MAXIMUM", s, _math(g, "SUBTRACT", 1.0, k["colormix"]))  # 1 = own colour
    bump = _math(g, "MULTIPLY", _math(g, "MULTIPLY", s, one_s), _math(g, "MULTIPLY", k["glow"], 4.0))
    sc_, so = g.nodes.new("FunctionNodeSeparateColor"), g.nodes.new("FunctionNodeSeparateColor")
    g.links.new(_named(g, "radiance:base", "FLOAT_COLOR"), sc_.inputs[0])
    g.links.new(_named(g, "rad_a", "FLOAT_COLOR"), so.inputs[0])
    comb = g.nodes.new("FunctionNodeCombineColor")
    for ch, tint in zip(("Red", "Green", "Blue"), (1.0, 1.4, 1.8)):
        mixed = _math(g, "ADD", so.outputs[ch], _math(g, "MULTIPLY", cm, _math(g, "SUBTRACT", sc_.outputs[ch], so.outputs[ch])))
        g.links.new(_math(g, "ADD", mixed, _math(g, "MULTIPLY", bump, tint)), comb.inputs[ch])
    g.links.new(_math(g, "MULTIPLY", _named(g, "op", "FLOAT"), vis), comb.inputs["Alpha"])
    st = g.nodes.new("GeometryNodeStoreNamedAttribute")
    st.data_type = "FLOAT_COLOR"
    st.inputs["Name"].default_value = "radiance:base"
    g.links.new(last, st.inputs["Geometry"])
    g.links.new(comb.outputs[0], st.inputs["Value"])
    vm = g.nodes.new("ShaderNodeVectorMath")  # a fading point also shrinks (no ghost of a hidden gaussian)
    vm.operation = "SCALE"
    g.links.new(_named(g, "scale", "FLOAT_VECTOR"), vm.inputs[0])
    g.links.new(_math(g, "POWER", vis, 0.5), vm.inputs["Scale"])
    st2 = g.nodes.new("GeometryNodeStoreNamedAttribute")
    st2.data_type = "FLOAT_VECTOR"
    st2.inputs["Name"].default_value = "scale"
    g.links.new(st.outputs["Geometry"], st2.inputs["Geometry"])
    g.links.new(vm.outputs[0], st2.inputs["Value"])
    g.links.new(st2.outputs["Geometry"], out.inputs["Geometry"])


def _shape_group():
    g = bpy.data.node_groups.new(PREFIX + "Shape", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gi, go = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    s = _passed(g, _value(g, "front", 99.0), _value(g, "edge", 0.05), _named(g, "hw", "FLOAT"))
    vm = g.nodes.new("ShaderNodeVectorMath")
    vm.operation = "SCALE"
    g.links.new(_named(g, "off", "FLOAT_VECTOR"), vm.inputs[0])
    g.links.new(s, vm.inputs["Scale"])
    sp = g.nodes.new("GeometryNodeSetPosition")
    g.links.new(gi.outputs["Geometry"], sp.inputs["Geometry"])
    g.links.new(vm.outputs[0], sp.inputs["Offset"])
    g.links.new(sp.outputs["Geometry"], go.inputs["Geometry"])
    return g


def _setv(g, name, v):
    g.nodes["tf_" + name].outputs[0].default_value = v


def _setk(g, name, pairs):
    sk = g.nodes["tf_" + name].outputs[0]
    for f, v in pairs:
        sk.default_value = v
        sk.keyframe_insert("default_value", frame=f)


# ---------------------------------------------------------------- the character and the asset
def character():
    """(splat, its splat_bind group, proxy) of the splat character, or None."""
    sp = next((o for o in bpy.data.objects if "mouth_inputs" in o.keys() and "splat_bind" in o.modifiers), None)
    if sp is None:
        return None
    g = bpy.data.node_groups.get(sp.get("tf_orig_group", "")) or sp.modifiers["splat_bind"].node_group
    oi = next(n for n in g.nodes if n.bl_idname == "GeometryNodeObjectInfo")
    return sp, g, oi.inputs["Object"].default_value


def _load(into):
    folder = os.path.join(ASSETS, into)
    path = os.path.join(folder, "after.blend")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"transform: no after form {path} (assets/transform/README.md)")
    meta = {"same_points": False, "keep_eyes": False}
    if os.path.isfile(os.path.join(folder, "after.json")):
        meta.update(json.load(open(os.path.join(folder, "after.json"), encoding="utf-8")))
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.objects = [n for n in ("after_splat", "after_proxy") if n in src.objects]
    obs = {o.name.split(".")[0]: o for o in dst.objects if o is not None}
    if "after_splat" not in obs:
        raise ValueError(f"transform: {path} has no object after_splat")
    return obs["after_splat"], obs.get("after_proxy"), meta


def reset():
    """The character as the file has it (a re-shoot without the transform, or before a new one)."""
    for sp in [o for o in bpy.data.objects if "tf_orig_group" in o.keys()]:
        g = bpy.data.node_groups.get(sp["tf_orig_group"])
        if g is not None:
            sp.modifiers["splat_bind"].node_group = g
        del sp["tf_orig_group"]
        for nm in ("rad_a", "op", "hw"):  # what apply() added to A's points
            if nm in sp.data.attributes:
                sp.data.attributes.remove(sp.data.attributes[nm])
    for o in [o for o in bpy.data.objects if "tf_hide" in o.keys()]:
        ad = o.animation_data
        if ad and ad.action:
            for fc in [fc for fc in _fcurves(ad.action) if fc.data_path == "hide_render"]:
                _remove_fcurve(ad.action, fc)
        o.hide_render = bool(o["tf_hide"])
        del o["tf_hide"]
    for o in [o for o in bpy.data.objects if o.name.startswith(PREFIX)]:
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            (bpy.data.meshes if isinstance(data, bpy.types.Mesh) else bpy.data.pointclouds).remove(data)
    for g in [g for g in bpy.data.node_groups if g.name.startswith(PREFIX)]:
        bpy.data.node_groups.remove(g)
    for a in [a for a in bpy.data.actions if a.name.startswith(PREFIX)]:
        bpy.data.actions.remove(a)


def _fcurves(action):
    try:
        return list(action.fcurves)
    except AttributeError:  # layered actions (Blender 5)
        return [fc for lay in action.layers for st in lay.strips for cb in st.channelbags for fc in cb.fcurves]


def _remove_fcurve(action, fc):
    try:
        action.fcurves.remove(fc)
    except AttributeError:
        for lay in action.layers:
            for st in lay.strips:
                for cb in st.channelbags:
                    if fc in list(cb.fcurves):
                        cb.fcurves.remove(fc)


def _key_hide(ob, pairs):
    if "tf_hide" not in ob.keys():
        ob["tf_hide"] = bool(ob.hide_render)
    for f, h in pairs:
        ob.hide_render = h
        ob.keyframe_insert("hide_render", frame=f)


def _hide(ob):
    if "tf_hide" not in ob.keys():
        ob["tf_hide"] = bool(ob.hide_render)
    ob.hide_render = True


# ---------------------------------------------------------------- the rule
def apply(e, f0, f1, flash=None):
    """e = {"kind": "transform", "into", "theme", "done"?}; flash(f0, f1) keys the white flash (fx_rules).
    Returns a note for the log."""
    ch = character()
    if ch is None:
        return "skipped: no splat character"
    SA, ga, PA = ch
    theme = e.get("theme") or "dissolve"
    SBsrc, Psrc, meta = _load(e["into"])
    same = bool(meta.get("same_points"))
    rest = _get(PA.data.attributes, "rest_co", 3)
    if Psrc is not None:
        assert len(Psrc.data.vertices) == len(rest), \
            f"transform: after_proxy has {len(Psrc.data.vertices)} vertices, the proxy {len(rest)}"
        ks = Psrc.data.shape_keys
        kb = ks.key_blocks.get("after") if ks else None
        after = np.array([v.co[:] for v in (kb.data if kb else Psrc.data.vertices)], np.float32)
        off = after - rest
    else:
        off = np.zeros_like(rest)
    if Psrc is not None:
        data = Psrc.data
        bpy.data.objects.remove(Psrc, do_unlink=True)
        if data.users == 0:
            bpy.data.meshes.remove(data)

    # the after splat: A's object (transform, parent, modifiers) with the asset's points
    attrsA = SA.data.attributes
    posA, radA = _get(attrsA, "position", 3), _rad(attrsA)
    SB = SA.copy()
    SB.data = SBsrc.data
    SB.name = SB.data.name = PREFIX + "Splat"
    SB.data.materials.clear()
    for m in SA.data.materials:
        SB.data.materials.append(m)
    bpy.data.objects.remove(SBsrc, do_unlink=True)
    for c in SA.users_collection:
        c.objects.link(SB)
    for k in list(SB.keys()):
        if k.startswith("tf_") or k == "mouth_inputs":  # character() must keep finding A
            del SB[k]
    attrsB = SB.data.attributes
    posB, radB = _get(attrsB, "position", 3), _rad(attrsB)
    if same:
        assert len(posB) == len(posA), "transform: same_points, but the point counts differ"
    PB = PA.copy()
    PB.data = PA.data.copy()
    PB.name = PB.data.name = PREFIX + "Proxy"
    for c in PA.users_collection:
        c.objects.link(PB)
    PB.visible_shadow = False

    wave = _wave("morph" if theme == "morph" else "rise", rest)
    look = LOOK["morph_same" if theme == "morph" and same else theme]
    SA["tf_orig_group"] = ga.name  # from here on reset() undoes what is done to A
    _put(attrsA, "rad_a", "FLOAT4", radA, "vector")
    _put(attrsB, "rad_a", "FLOAT4", radA if same else radB, "vector")
    _put(attrsA, "op", "FLOAT", radA[:, 3], "value")
    _put(attrsB, "op", "FLOAT", radB[:, 3], "value")
    _put(attrsA, "hw", "FLOAT", wave(posA), "value")
    before = posA if same else posB - _near_off(rest + off, off, posB)  # B's points brought back to the rest shape
    _put(attrsB, "hw", "FLOAT", wave(before), "value")
    _put(PB.data.attributes, "hw", "FLOAT", wave(rest), "value")
    _put(PB.data.attributes, "off", "FLOAT_VECTOR", off, "vector")
    _put(PB.data.attributes, "rest_co_b", "FLOAT_VECTOR", rest + off, "vector")
    if same:  # the same points: A's own per-point inputs (mouth m_in / m_lip, eye_part, ...) as they are
        for at in [a for a in attrsA if a.name not in attrsB and a.domain == "POINT" and not a.name.startswith(".")
                   and a.name not in ("rad_a", "op", "hw")]:
            w, kind = {"FLOAT": (1, "value"), "INT": (1, "value"), "BOOLEAN": (1, "value"), "INT8": (1, "value"),
                       "FLOAT_VECTOR": (3, "vector"), "FLOAT_COLOR": (4, "color"), "FLOAT4": (4, "vector")
                       }.get(at.data_type, (0, ""))
            if w:
                dt = {"INT": np.int32, "INT8": np.int32, "BOOLEAN": bool}.get(at.data_type, np.float32)
                v = np.empty(len(at.data) * w, dt)
                at.data.foreach_get(kind, v)
                attrsB.new(at.name, at.data_type, "POINT").data.foreach_set(kind, v)
    if not same:  # the mouth and the eye cut-out of A, carried over by where each point sits on the body
        kd = KDTree(len(posA))
        for i, p in enumerate(posA):
            kd.insert(p, i)
        kd.balance()
        near = np.array([kd.find(p)[1] for p in before])
        for nm in ("m_in", "m_lip"):
            if nm in attrsA and attrsA[nm].data_type == "FLOAT":
                _put(attrsB, nm, "FLOAT", _get(attrsA, nm, 1, "value")[near, 0], "value")
        if "eye_part" in attrsA:
            typ = attrsA["eye_part"].data_type
            _put(attrsB, "eye_part", typ, np.zeros(len(posB)), "value")

    # GN: copies of splat_bind with the transition at the end (the file's own group stays as it is)
    gA = ga.copy()
    gA.name = PREFIX + "BindA"
    gB = ga.copy()
    gB.name = PREFIX + "BindB"
    act = ga.animation_data.action if ga.animation_data else None
    if act is not None:  # their own action: the front keys must not go into the file's mouth action
        act2 = act.copy()
        act2.name = PREFIX + "Action"
        for g in (gA, gB):
            (g.animation_data or g.animation_data_create()).action = act2
    SA.modifiers["splat_bind"].node_group = gA
    SB.modifiers["splat_bind"].node_group = gB
    next(n for n in gB.nodes if n.bl_idname == "GeometryNodeObjectInfo").inputs["Object"].default_value = PB
    if not same:
        next(n for n in gB.nodes if n.bl_idname == "GeometryNodeInputNamedAttribute"
             and n.inputs["Name"].default_value == "rest_co").inputs["Name"].default_value = "rest_co_b"
    _add_transition(gA)
    _add_transition(gB)
    gP = _shape_group()
    m = PB.modifiers.new(PREFIX + "Shape", "NODES")
    m.node_group = gP
    PB.modifiers.move(PB.modifiers.find(m.name), 0)

    edge, glow = look
    for g in (gA, gB, gP):
        _setv(g, "edge", edge)
    for g in (gA, gB):
        _setv(g, "glow", glow)
    eyes = [] if meta.get("keep_eyes") else [o for o in bpy.data.objects if o.name.startswith("splat_eye_")]
    hw_all = np.concatenate([wave(posA), wave(rest)])
    lo, hi = float(hw_all.min()) - 2 * edge, float(hw_all.max()) + 2 * edge
    if e.get("done"):
        _hide(SA)
        _setv(gB, "mode", 1.0)
        for x in eyes:
            _hide(x)
        return f"{e['into']} (already transformed)"
    if theme == "flash" and flash is not None:
        fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
        flash(f0, f0 + max(4, int(round(0.6 * fps))))
        f1 = f0 + 3  # the swap, at the flash's peak
    front = [(f0 - 1, lo), (f0, lo), (f1, hi), (f1 + 1, hi)]
    _setv(gB, "mode", 1.0)
    if theme == "morph":
        _setk(gP, "front", front)
        if same:  # one body: A off, B shows A's colours until the front passes
            _hide(SA)
            _setv(gB, "always", 1.0)
            _setv(gB, "colormix", 1.0)
        else:  # both ride the changing proxy B and cross-fade
            next(n for n in gA.nodes if n.bl_idname == "GeometryNodeObjectInfo").inputs["Object"].default_value = PB
    for g in (gA, gB):  # (they share one action when the file's group has one: the same keys twice)
        _setk(g, "front", front)
    if theme != "morph":
        _setv(gP, "front", 99.0)  # B already in the after shape
    mid = (f0 + f1) // 2
    for x in eyes:
        _key_hide(x, ((mid - 1, False), (mid, True)))
    return f"{e['into']} {theme}{' same points' if same else ''} f{f0}-{f1}"


def _near_off(after_co, off, pts):
    """off of the nearest after-shape proxy vertex for each point (to bring after points back to the rest shape)."""
    kd = KDTree(len(after_co))
    for i, p in enumerate(after_co):
        kd.insert(p, i)
    kd.balance()
    return off[np.array([kd.find(p)[1] for p in pts])]
