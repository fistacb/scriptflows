# splat_lib.py - shared by build_target.py (new builds) and patch_clip_v2.py (clips built before the fix)
#  1. fix_bind: sample a stored rest POINT normal ("rest_n") instead of the corner/face normal,
#     so rest normal == stored deformed normal in REST (no spurious per-face rotation -> no tearing / mush)
#  2. add_eyes: eye_L / eye_R bones (children of head, at the eyeball centres from rig_skeleton.json),
#     eye points moved to their own objects splat_eye_L / splat_eye_R, parented to those bones (no GN bind),
#     main splat drops them in splat_bind; hair weights removed from proxy verts around the eyes.
#     Gaze = rotate eye_L (eye_R copies it). Limits from rig_skeleton.json limits_deg (x = up/down, z = left/right).
# configure(cfg) first (scale, z_offset, eyes from the character config JSON).
import json, math
import bpy, numpy as np
from mathutils import Vector

S = 42.0
ZOFF = 3.0
EYE_RANGES = {"L": (62547, 67089), "R": (67089, 71631)}   # strawberry_girl v1: the eyeballs are appended at the end of master.ply
EYE_RADIUS = 0.026
HAIR_CLEAR = 0.05


def configure(cfg):
    global S, ZOFF, EYE_RANGES, EYE_RADIUS, HAIR_CLEAR
    S = float(cfg.get("scale", S)); ZOFF = float(cfg.get("z_offset", ZOFF))
    e = cfg.get("eyes") or {}
    if "L" in e and "R" in e:
        EYE_RANGES = {"L": tuple(e["L"]), "R": tuple(e["R"])}
    EYE_RADIUS = float(e.get("radius", EYE_RADIUS)); HAIR_CLEAR = float(e.get("hair_clear_radius", HAIR_CLEAR))


def T(p):  # splat coords -> world (180 deg about Z, scale S, feet at z = ZOFF)
    return Vector((-p[0] * S, -p[1] * S, p[2] * S + ZOFF))


def _value_in(n):
    return [s for s in n.inputs if s.name == "Value" and s.enabled][0]


def fix_bind(g):
    N, L = g.nodes, g.links
    if "rest_n_store" in N:
        return "already"
    setr = next(n for n in N if n.bl_idname == "GeometryNodeSetPosition" and n.inputs["Position"].is_linked
                and n.inputs["Position"].links[0].from_node.bl_idname == "GeometryNodeInputNamedAttribute"
                and n.inputs["Position"].links[0].from_node.inputs["Name"].default_value == "rest_co")
    st = N.new("GeometryNodeStoreNamedAttribute"); st.name = "rest_n_store"
    st.data_type = "FLOAT_VECTOR"; st.domain = "POINT"; st.inputs["Name"].default_value = "rest_n"
    L.new(setr.outputs[0], st.inputs["Geometry"]); L.new(N.new("GeometryNodeInputNormal").outputs[0], _value_in(st))
    patched = 0
    for s in [n for n in N if n.bl_idname == "GeometryNodeSampleNearestSurface"]:
        L.new(st.outputs[0], s.inputs["Mesh"])
        vin = _value_in(s)
        if vin.is_linked and vin.links[0].from_node.bl_idname == "GeometryNodeInputNormal":
            na = N.new("GeometryNodeInputNamedAttribute"); na.data_type = "FLOAT_VECTOR"; na.inputs["Name"].default_value = "rest_n"
            L.new(na.outputs[0], vin); patched += 1
    assert patched == 1, patched
    return "fixed"


def _sel_group(name, value, keep):
    """GN on a point cloud: keep=True keeps only eye_part == value; keep=False deletes eye_part != value... (value 0 -> drop eyes)."""
    g = bpy.data.node_groups.get(name)
    if g:
        return g
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = g.nodes, g.links
    gi = N.new("NodeGroupInput"); go = N.new("NodeGroupOutput")
    na = N.new("GeometryNodeInputNamedAttribute"); na.data_type = "INT"; na.inputs["Name"].default_value = "eye_part"
    cmp = N.new("FunctionNodeCompare"); cmp.data_type = "INT"; cmp.operation = "NOT_EQUAL"
    ab = {x.name: x for x in cmp.inputs if x.enabled}
    L.new(na.outputs[0], ab["A"]); ab["B"].default_value = value
    dl = N.new("GeometryNodeDeleteGeometry"); dl.domain = "POINT"
    L.new(gi.outputs[0], dl.inputs["Geometry"]); L.new(cmp.outputs[0], dl.inputs["Selection"]); L.new(dl.outputs[0], go.inputs[0])
    return g


def add_eyes(arm, sp, px, sk_json_path, log=print):
    sk = json.load(open(sk_json_path, encoding="utf-8"))["bones"]
    n = len(sp.data.attributes["position"].data)
    pos = np.empty(n * 3, np.float32); sp.data.attributes["position"].data.foreach_get("vector", pos); pos = pos.reshape(-1, 3)
    part = np.zeros(n, np.int32)
    for k, (a, b) in EYE_RANGES.items():
        h = np.array(sk["eye_" + k]["head"]); d = np.linalg.norm(pos[a:b] - h, axis=1)
        assert abs(d.min() - EYE_RADIUS) < 2e-3 and abs(d.max() - EYE_RADIUS) < 2e-3, (k, d.min(), d.max())
        part[a:b] = 1 if k == "L" else 2
    if "eye_part" in sp.data.attributes:
        sp.data.attributes.remove(sp.data.attributes["eye_part"])
    sp.data.attributes.new("eye_part", "INT", "POINT").data.foreach_set("value", part)
    # --- bones (edit in REST)
    prev_pp = arm.data.pose_position; arm.data.pose_position = "REST"; bpy.context.view_layer.update()
    for o in bpy.context.selected_objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = arm; arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones; imw = arm.matrix_world.inverted()
    for k in ("L", "R"):
        nm = "eye_" + k; e = eb.get(nm) or eb.new(nm)
        e.head = imw @ T(sk[nm]["head"]); e.tail = imw @ T(sk[nm]["tail"])   # tail out of the face
        e.align_roll(imw.to_3x3() @ Vector((0, 0, 1)))                       # local Z up: X = up/down, Z = left/right
        e.parent = eb["head"]; e.use_connect = False; e.use_deform = False
    bpy.ops.object.mode_set(mode="OBJECT")
    lim = sk["eye_L"]["limits_deg"]
    for k in ("L", "R"):
        pb = arm.pose.bones["eye_" + k]; pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, 0)
        for c in list(pb.constraints):
            pb.constraints.remove(c)
        if k == "R":
            cr = pb.constraints.new("COPY_ROTATION"); cr.target = arm; cr.subtarget = "eye_L"
            cr.owner_space = cr.target_space = "LOCAL"
        lr = pb.constraints.new("LIMIT_ROTATION"); lr.owner_space = "LOCAL"
        lr.use_limit_x = lr.use_limit_y = lr.use_limit_z = True
        lr.min_x, lr.max_x = math.radians(lim["x"][0]), math.radians(lim["x"][1])
        lr.min_y = lr.max_y = 0.0
        lr.min_z, lr.max_z = math.radians(lim["z"][0]), math.radians(lim["z"][1])
    # --- main splat: drop the eye points at the start of splat_bind
    g = sp.modifiers["splat_bind"].node_group; N, L = g.nodes, g.links
    if "drop_eyes" not in N:
        gi = next(x for x in N if x.bl_idname == "NodeGroupInput")
        lk = [l for l in g.links if l.from_node == gi]
        dn = N.new("GeometryNodeGroup"); dn.name = "drop_eyes"; dn.node_tree = _sel_group("splat_drop_eyes", 0, False)
        tos = [l.to_socket for l in lk]
        for l in lk:
            g.links.remove(l)
        L.new(gi.outputs[0], dn.inputs[0])
        for to in tos:
            L.new(dn.outputs[0], to)
    # --- eye objects
    bpy.context.view_layer.update()
    made = {}
    for k, v in (("L", 1), ("R", 2)):
        nm = "splat_eye_" + k
        if nm in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[nm], do_unlink=True)
        o = bpy.data.objects.new(nm, sp.data.copy())
        for c in sp.users_collection:
            c.objects.link(o)
        for a in ("m_in", "m_lip"):
            if a in o.data.attributes:
                o.data.attributes.remove(o.data.attributes[a])
        o.matrix_world = sp.matrix_world.copy()
        md = o.modifiers.new("keep_eye", "NODES"); md.node_group = _sel_group("splat_keep_eye_" + k, v, True)
        for x in bpy.context.selected_objects:
            x.select_set(False)
        bpy.context.view_layer.objects.active = o; o.select_set(True)
        try:
            bpy.ops.object.modifier_apply(modifier="keep_eye"); applied = True
        except Exception as ex:
            applied = False; log("EYE apply failed, keeping modifier:", ex)
        mw = o.matrix_world.copy()
        o.parent = arm; o.parent_type = "BONE"; o.parent_bone = "eye_" + k
        bpy.context.view_layer.update(); o.matrix_world = mw
        for att in ("visible_camera", "visible_shadow", "hide_render", "hide_viewport"):
            setattr(o, att, getattr(sp, att))
        made[nm] = (len(o.data.attributes["position"].data), applied)
    # --- proxy: no hair weights near the eyes (the skin around the eyeballs follows the head only)
    vg = {g_.name: g_ for g_ in px.vertex_groups}
    me = px.data
    cen = [np.array(sk["eye_" + k]["head"]) for k in ("L", "R")]
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    near = np.where(np.min([np.linalg.norm(co - c, axis=1) for c in cen], axis=0) < HAIR_CLEAR)[0]   # proxy local == splat coords
    fixed = 0
    for i in near:
        i = int(i); v = me.vertices[i]
        names = {px.vertex_groups[g_.group].name: g_.weight for g_ in v.groups}
        if not any(nm.startswith("hair") and w > 0 for nm, w in names.items()):
            continue
        for nm in names:
            if nm.startswith("hair"):
                vg[nm].remove([i])
        if sum(w for nm, w in names.items() if not nm.startswith("hair")) < 1e-6:
            vg["head"].add([i], 1.0, "REPLACE")
        fixed += 1
    arm.data.pose_position = prev_pp; bpy.context.view_layer.update()
    log("EYES", json.dumps({"objects": made, "proxy_near_eye_verts": int(len(near)), "hair_weight_removed": fixed}))
    return made
