# build_target.py - a Gaussian-splat character as a video-system character (<out_dir>	arget.blend + character.json)
# from a copy of a Mini_rig target blend (make_base.py makes one from nothing): same bone names, bones refit to the splat, old meshes removed (keep list kept),
# splat parented to the rig, a hidden proxy mesh skinned with auto weights,
# GN on the splat: mouth (vowel scale table, rest space) then binding to the proxy (nearest surface, rest POINT normal),
# eye bones eye_L / eye_R with separate eye objects (splat_lib.add_eyes).
# cfg "rigid" (cfg_from_mascot.py writes it for gs-mascot-modeling models): every point rides one bone rigidly
# instead (GN: per-point bone matrix from hidden empties; no bending of hard parts). The proxy is then skinned
# rigidly too and only casts the ground shadow.
#   blender -b --python build_target.py -- CONFIG.json
import bpy, bmesh, json, math, os, sys
import numpy as np
from mathutils import Vector, Matrix

CFG_PATH = sys.argv[sys.argv.index("--") + 1]
C = json.load(open(CFG_PATH, encoding="utf-8"))
W = C["work"]
P_ = lambda p: p if os.path.isabs(p) else os.path.join(W, p)
SRC_BLEND = C["src_blend"]
SRC_CHAR = C.get("src_char") or os.path.join(os.path.dirname(SRC_BLEND), "character.json")
PLY = P_(C["ply"]); SKJ = P_(C["rig_skeleton"])
OUT = P_(C.get("out_dir", "target")); os.makedirs(OUT, exist_ok=True)
S = float(C["scale"]); ZOFF = float(C.get("z_offset", 3.0))
MO = C.get("mouth")   # none: a character without a mouth (no mouth points, the GN mouth does nothing)
MC = np.array(MO["center"]) if MO else np.zeros(3)   # mouth centre (splat coords)
KEEP = set(C.get("keep", []))
PXC = C.get("proxy", {})
RG = C.get("rigid")   # {"point_bones": "src\\point_bone.npy", "bones": [Mini_rig bone names]}
PB = np.load(P_(RG["point_bones"])).astype(np.int32) if RG else None
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_lib; splat_lib.configure(C)

def T(p):  # splat coords -> world (180 deg about Z: splat front -Y becomes +Y, char left +X becomes -X)
    return Vector((-p[0] * S, -p[1] * S, p[2] * S + ZOFF))

bpy.ops.wm.open_mainfile(filepath=SRC_BLEND)
sc = bpy.context.scene
arm = bpy.data.objects[C.get("rig", "Mini_rig")]
print("rig matrix identity:", arm.matrix_world == Matrix.Identity(4))

# --- 1. old character meshes out (anything under the rig except the cup)
def under(o):
    p = o.parent
    while p:
        if p == arm: return True
        p = p.parent
    return any(m.type == "ARMATURE" and m.object == arm for m in getattr(o, "modifiers", []))
gone = [o for o in bpy.data.objects if o.type in {"MESH", "CURVE", "EMPTY", "GPENCIL"} and o.name not in KEEP and under(o)]
print("REMOVE", [o.name for o in gone])
for o in gone: bpy.data.objects.remove(o, do_unlink=True)
for o in bpy.data.objects:
    if o.name in KEEP: print("KEEP", o.name, o.parent and o.parent.name, o.parent_type, o.parent_bone)

# --- 2. bones refit (splat coords)
B = {k: (tuple(v[0]), tuple(v[1])) for k, v in C["bones"].items()}
sk = json.load(open(SKJ, encoding="utf-8"))["bones"]
for side, js in (("L", "L"), ("R", "R")):
    for b, jb in (C.get("arms_from_skeleton") or {}).items():
        if f"{jb}_{js}" not in sk: print("NO SKELETON BONE", f"{jb}_{js}"); continue
        j = sk[f"{jb}_{js}"]; B[f"{b}.{side}"] = (tuple(j["head"]), tuple(j["tail"]))
MX = float(C.get("mirror_x_shift", 0.0))   # the splat is not centred on x = 0 exactly
for n in list(B):
    if n.endswith(".L") and n.replace(".L", ".R") not in B:
        h, t = B[n]; B[n.replace(".L", ".R")] = ((-h[0] + MX, h[1], h[2]), (-t[0] + MX, t[1], t[2]))
imw = arm.matrix_world.inverted()
bpy.context.view_layer.objects.active = arm
for o in bpy.context.selected_objects: o.select_set(False)
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
for n, (h, t) in B.items():
    e = eb.get(n)
    if e is None: print("NO BONE", n); continue
    e.use_connect = False
for n, (h, t) in B.items():
    e = eb.get(n)
    if e is None: continue
    e.head = imw @ T(h); e.tail = imw @ T(t)
hd = eb.get("hand.R"); pr = eb.get("prop.R")
if pr and hd:
    d = (hd.tail - hd.head); pr.head = hd.head + d * 0.5; pr.tail = pr.head + Vector((0, 0, 3.0))
hl = eb.get("hand.L"); pl = eb.get("prop.L")
if pl and hl:
    d = (hl.tail - hl.head); pl.head = hl.head + d * 0.5; pl.tail = pl.head + Vector((0, 0, 3.0))
bpy.ops.object.mode_set(mode="OBJECT")
for b in ("root", "prop.R", "prop.L"):
    if b in arm.data.bones: arm.data.bones[b].use_deform = False
print("BONES", {b.name: [round(v, 2) for v in (arm.matrix_world @ b.head_local)] for b in arm.data.bones})

# --- 3. splat
bpy.ops.wm.ply_import(filepath=PLY)
sp = bpy.context.selected_objects[0]; sp.name = C.get("splat_name", "splat_char")
sp.location = (0, 0, ZOFF); sp.rotation_euler = (0, 0, math.pi); sp.scale = (S, S, S)
bpy.context.view_layer.update()
mw_sp = sp.matrix_world.copy()
n = len(sp.data.attributes["position"].data)
pos = np.empty(n * 3, np.float32); sp.data.attributes["position"].data.foreach_get("vector", pos); pos = pos.reshape(-1, 3)
rad = np.empty(n * 4, np.float32)
try: sp.data.attributes["radiance:base"].data.foreach_get("value", rad)
except Exception: sp.data.attributes["radiance:base"].data.foreach_get("vector", rad)
rgb = 0.5 + 0.28209479 * rad.reshape(-1, 4)[:, :3]
lum = rgb.mean(1)
if MO:
  d = pos - MC
  inner = ((np.abs(d[:, 0]) < MO["inner_half_w"]) & (pos[:, 1] < MO["inner_y_max"]) & (d[:, 2] > MO["inner_z"][0]) & (d[:, 2] < MO["inner_z"][1])
           & ((rgb[:, 0] - rgb[:, 1]) > MO["inner_red_minus_green"]) & (lum < MO["inner_lum_max"]))
  wl = np.exp(-(d[:, 0] / MO["lip_sigma_x"]) ** 2 - (d[:, 2] / MO["lip_sigma_z"]) ** 2) * ((~inner) & (pos[:, 1] < MO["lip_y_max"]))
  wl[wl < 0.02] = 0
else:
  inner = np.zeros(n, bool); wl = np.zeros(n)
print("MOUTH inner", int(inner.sum()), "lip pts", int((wl > 0).sum()))
if RG:
    if len(PB) != n: raise SystemExit(f"rigid: {len(PB)} bone ids for {n} points (point_bone.npy is from another ply)")
    miss = [b for b in RG["bones"] if b not in arm.data.bones]
    if miss: raise SystemExit(f"rigid: bones not in {arm.name}: {miss}")
    a = sp.data.attributes.new("bone_id", "INT", "POINT"); a.data.foreach_set("value", PB)
    print("RIGID points per bone", {b: int((PB == i).sum()) for i, b in enumerate(RG["bones"])})
for name, v in (("m_in", inner.astype(np.float32)), ("m_lip", wl.astype(np.float32))):
    a = sp.data.attributes.new(name, "FLOAT", "POINT"); a.data.foreach_set("value", v)

# --- 4. proxy mesh: points -> volume -> mesh (splat units, same transform as the splat)
src = bpy.data.objects.new("proxy_src", bpy.data.meshes.new("proxy_src")); sc.collection.objects.link(src)
ng = bpy.data.node_groups.new("proxy_build", "GeometryNodeTree")
ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
N, L = ng.nodes, ng.links
go = N.new("NodeGroupOutput")
oi = N.new("GeometryNodeObjectInfo"); oi.transform_space = "ORIGINAL"; oi.inputs["Object"].default_value = sp
p2v = N.new("GeometryNodePointsToVolume")
p2v.inputs["Resolution Mode"].default_value = "Size"
for k, v in (("Density", 1.0), ("Voxel Size", PXC.get("voxel", 0.0045)), ("Radius", PXC.get("radius", 0.0105))):
    p2v.inputs[k].default_value = v
v2m = N.new("GeometryNodeVolumeToMesh")
if "Threshold" in v2m.inputs: v2m.inputs["Threshold"].default_value = 0.1
L.new(oi.outputs["Geometry"], p2v.inputs[0]); L.new(p2v.outputs[0], v2m.inputs[0]); L.new(v2m.outputs[0], go.inputs[0])
md = src.modifiers.new("b", "NODES"); md.node_group = ng
dg = bpy.context.evaluated_depsgraph_get()
me = bpy.data.meshes.new_from_object(src.evaluated_get(dg))
bpy.data.objects.remove(src, do_unlink=True)
print("PROXY raw verts", len(me.vertices), "faces", len(me.polygons))
# drop small islands (floaters)
bm = bmesh.new(); bm.from_mesh(me)
seen = set(); islands = []
for v in bm.verts:
    if v.index in seen: continue
    stack = [v]; isl = []; seen.add(v.index)
    while stack:
        x = stack.pop(); isl.append(x)
        for e in x.link_edges:
            o = e.other_vert(x)
            if o.index not in seen: seen.add(o.index); stack.append(o)
    islands.append(isl)
islands.sort(key=len, reverse=True)
drop = [v for isl in islands if len(isl) < PXC.get("min_island", 300) for v in isl]
print("PROXY islands", [len(i) for i in islands[:6]], "dropped verts", len(drop))
bmesh.ops.delete(bm, geom=drop, context="VERTS"); bm.to_mesh(me); bm.free()
px = bpy.data.objects.new("splat_proxy", me); sc.collection.objects.link(px)
px.matrix_world = mw_sp
dec = px.modifiers.new("dec", "DECIMATE"); dec.ratio = min(1.0, PXC.get("faces", 40000) / max(1, len(me.polygons)))
bpy.context.view_layer.objects.active = px
for o in bpy.context.selected_objects: o.select_set(False)
px.select_set(True)
bpy.ops.object.modifier_apply(modifier="dec")
print("PROXY verts", len(me.vertices), "faces", len(me.polygons))
co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
a = me.attributes.new("rest_co", "FLOAT_VECTOR", "POINT"); a.data.foreach_set("vector", co)
mat = bpy.data.materials.new("splat_proxy_mat"); mat.diffuse_color = (0.8, 0.5, 0.5, 1); me.materials.append(mat)
if RG:   # skin rigidly: each proxy vertex takes the bone of the nearest splat point
    from mathutils import kdtree
    kd = kdtree.KDTree(n)
    for i, p_ in enumerate(pos): kd.insert(p_, i)
    kd.balance()
    for b in RG["bones"]: px.vertex_groups.new(name=b)
    vb = [PB[kd.find(v.co)[1]] for v in me.vertices]
    for bi, b in enumerate(RG["bones"]):
        ids = [i for i, x in enumerate(vb) if x == bi]
        if ids: px.vertex_groups[b].add(ids, 1.0, "REPLACE")
    mw_px = px.matrix_world.copy()
    px.parent = arm; px.matrix_parent_inverse = arm.matrix_world.inverted(); px.matrix_world = mw_px
    am = px.modifiers.new("Armature", "ARMATURE"); am.object = arm
else:   # skin: parent with automatic weights
    for o in bpy.context.selected_objects: o.select_set(False)
    px.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
empty_groups = [g.name for g in px.vertex_groups]
print("PROXY groups", empty_groups)
wsum = np.zeros(len(me.vertices))
for v in me.vertices:
    wsum[v.index] = sum(g.weight for g in v.groups)
print("PROXY unweighted verts", int((wsum < 1e-4).sum()), "of", len(me.vertices))
# camera sees the splat, not the proxy; the proxy keeps the ground shadow
px.visible_camera = False
px.visible_diffuse = False; px.visible_glossy = False; px.visible_transmission = False; px.visible_volume_scatter = False
px.visible_shadow = True
# the splat rides with the rig (plain parent, keeps world)
sp.parent = arm; sp.matrix_parent_inverse = arm.matrix_world.inverted()
sp.matrix_world = mw_sp

# --- 5. GN on the splat: mouth then bind
g = bpy.data.node_groups.new("splat_bind", "GeometryNodeTree")
I = g.interface
I.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
I.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
N, L = g.nodes, g.links
gi = N.new("NodeGroupInput"); go = N.new("NodeGroupOutput")
def node(t, **kw):
    x = N.new(t)
    for k, v in kw.items(): setattr(x, k, v)
    return x
def vm(op, a, b=None, sc_=None):
    x = node("ShaderNodeVectorMath", operation=op)
    for i, v in enumerate((a, b)):
        if v is None: continue
        if isinstance(v, (tuple, list)): x.inputs[i].default_value = v
        else: L.new(v, x.inputs[i])
    if sc_ is not None:
        if isinstance(sc_, (int, float)): x.inputs["Scale"].default_value = sc_
        else: L.new(sc_, x.inputs["Scale"])
    return x.outputs[1] if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else x.outputs[0]
def fm(op, a, b=None):
    x = node("ShaderNodeMath", operation=op)
    for i, v in enumerate((a, b)):
        if v is None: continue
        if isinstance(v, (int, float)): x.inputs[i].default_value = v
        else: L.new(v, x.inputs[i])
    return x.outputs[0]
def named(nm, t="FLOAT"):
    x = node("GeometryNodeInputNamedAttribute", data_type=t); x.inputs["Name"].default_value = nm; return x.outputs[0]
def comb(x_, y_, z_):
    c = node("ShaderNodeCombineXYZ")
    for i, v in enumerate((x_, y_, z_)):
        if isinstance(v, (int, float)): c.inputs[i].default_value = v
        else: L.new(v, c.inputs[i])
    return c.outputs[0]
P = node("GeometryNodeInputPosition").outputs[0]
vals = {}
for nm, dv in (("mouth_sx", 1.0), ("mouth_sz", 0.15)):
    v = N.new("ShaderNodeValue"); v.name = v.label = nm; v.outputs[0].default_value = dv; vals[nm] = v.outputs[0]
sx, sz = vals["mouth_sx"], vals["mouth_sz"]
# mouth (all in splat-local rest space)
dvec = vm("SUBTRACT", P, tuple(MC))
sep = node("ShaderNodeSeparateXYZ"); L.new(dvec, sep.inputs[0])
dx, dz = sep.outputs[0], sep.outputs[2]
k = fm("MINIMUM", fm("MAXIMUM", fm("DIVIDE", fm("SUBTRACT", 1.0, sz), 0.8), 0.0), 1.0)   # 0 open .. 1 closed
sx1 = fm("SUBTRACT", sx, 1.0); sz1 = fm("SUBTRACT", sz, 1.0)
m_in = named("m_in"); m_lip = named("m_lip")
off_in = comb(fm("MULTIPLY", sx1, dx), fm("MULTIPLY", k, 0.002), fm("MULTIPLY", sz1, dz))
sgn = fm("SIGN", dz)
off_lip = comb(fm("MULTIPLY", sx1, dx), 0.0, fm("MULTIPLY", fm("MULTIPLY", sgn, k), -0.0065))
off = vm("ADD", vm("SCALE", off_in, sc_=m_in), vm("SCALE", off_lip, sc_=m_lip))
setp = node("GeometryNodeSetPosition"); L.new(gi.outputs["Geometry"], setp.inputs["Geometry"]); L.new(off, setp.inputs["Offset"])
# interior splats thinner when closing
sca = named("scale", "FLOAT_VECTOR")
shrink = fm("SUBTRACT", 1.0, fm("MULTIPLY", fm("MULTIPLY", k, 0.55), m_in))
sto_s = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="POINT"); sto_s.inputs["Name"].default_value = "scale"
L.new(setp.outputs[0], sto_s.inputs["Geometry"]); L.new(vm("SCALE", sca, sc_=shrink), [s for s in sto_s.inputs if s.name == "Value" and s.enabled][0])
mouthed = sto_s.outputs[0]
def rigid_bind(geo):
    """p' = (cur_b @ rest_b^-1) p per point (b = bone_id); rotation' = that rotation x rotation.
    cur_b: an empty on bone b (bone parent); rest_b: an empty on the rig object at the same rest place.
    Both are read relative to the splat, so the delta is in splat-local space."""
    col = bpy.data.collections.new("splat_rigid"); sc.collection.children.link(col)
    sw = node("GeometryNodeIndexSwitch", data_type="MATRIX")
    while len(sw.index_switch_items) < len(RG["bones"]): sw.index_switch_items.new()
    L.new(named("bone_id", "INT"), sw.inputs["Index"])
    for i, b in enumerate(RG["bones"]):
        M = arm.matrix_world @ arm.data.bones[b].matrix_local
        e_cur = bpy.data.objects.new(f"rb_{b}", None); col.objects.link(e_cur)
        e_cur.parent = arm; e_cur.parent_type = "BONE"; e_cur.parent_bone = b
        e_rest = bpy.data.objects.new(f"rb_rest_{b}", None); col.objects.link(e_rest)
        e_rest.parent = arm
        for e in (e_cur, e_rest): e.empty_display_size = 0.5; e.hide_render = True
        bpy.context.view_layer.update()
        e_cur.matrix_world = M; e_rest.matrix_world = M
        oc = node("GeometryNodeObjectInfo", transform_space="RELATIVE"); oc.inputs["Object"].default_value = e_cur
        orr = node("GeometryNodeObjectInfo", transform_space="RELATIVE"); orr.inputs["Object"].default_value = e_rest
        inv = node("FunctionNodeInvertMatrix"); L.new(orr.outputs["Transform"], inv.inputs[0])
        mm = node("FunctionNodeMatrixMultiply"); L.new(oc.outputs["Transform"], mm.inputs[0]); L.new(inv.outputs[0], mm.inputs[1])
        L.new(mm.outputs[0], sw.inputs[i + 1])
    M_ = sw.outputs[0]
    tp = node("FunctionNodeTransformPoint"); L.new(node("GeometryNodeInputPosition").outputs[0], tp.inputs[0]); L.new(M_, tp.inputs[1])
    setb = node("GeometryNodeSetPosition"); L.new(geo, setb.inputs["Geometry"]); L.new(tp.outputs[0], setb.inputs["Position"])
    stf = node("FunctionNodeSeparateTransform"); L.new(M_, stf.inputs[0])
    rr = node("FunctionNodeRotateRotation")
    try: rr.rotation_space = "GLOBAL"
    except Exception: pass
    L.new(named("rotation", "QUATERNION"), rr.inputs[0]); L.new(stf.outputs["Rotation"], rr.inputs[1])
    st3 = node("GeometryNodeStoreNamedAttribute", data_type="QUATERNION", domain="POINT"); st3.inputs["Name"].default_value = "rotation"
    L.new(setb.outputs[0], st3.inputs["Geometry"]); L.new(rr.outputs[0], [s_ for s_ in st3.inputs if s_.name == "Value" and s_.enabled][0])
    L.new(st3.outputs[0], go.inputs[0])
    return col

if RG:
    rigid_bind(mouthed)
    mod = sp.modifiers.new("splat_bind", "NODES"); mod.node_group = g
    print("RIGID bind:", len(RG["bones"]), "bones")
else:
    # bind
    oi = node("GeometryNodeObjectInfo", transform_space="RELATIVE"); oi.inputs["Object"].default_value = px
    D = oi.outputs["Geometry"]
    st1 = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="POINT"); st1.inputs["Name"].default_value = "def_co"
    L.new(D, st1.inputs["Geometry"]); L.new(node("GeometryNodeInputPosition").outputs[0], [s for s in st1.inputs if s.name == "Value" and s.enabled][0])
    st2 = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="POINT"); st2.inputs["Name"].default_value = "def_n"
    L.new(st1.outputs[0], st2.inputs["Geometry"]); L.new(node("GeometryNodeInputNormal").outputs[0], [s for s in st2.inputs if s.name == "Value" and s.enabled][0])
    setr = node("GeometryNodeSetPosition"); L.new(st2.outputs[0], setr.inputs["Geometry"]); L.new(named("rest_co", "FLOAT_VECTOR"), setr.inputs["Position"])
    R = setr.outputs[0]
    Pm = node("GeometryNodeInputPosition").outputs[0]   # evaluated on the mouthed splat
    def samp(field):
        x = node("GeometryNodeSampleNearestSurface", data_type="FLOAT_VECTOR")
        L.new(R, x.inputs["Mesh"]); L.new(field, [s for s in x.inputs if s.name == "Value" and s.enabled][0]); L.new(Pm, x.inputs["Sample Position"])
        return [s for s in x.outputs if s.name == "Value" and s.enabled][0]
    dp = samp(named("def_co", "FLOAT_VECTOR"))
    rp = samp(node("GeometryNodeInputPosition").outputs[0])
    rn = vm("NORMALIZE", samp(node("GeometryNodeInputNormal").outputs[0]))
    dn = vm("NORMALIZE", samp(named("def_n", "FLOAT_VECTOR")))
    axis = vm("NORMALIZE", vm("CROSS_PRODUCT", rn, dn))
    ang = fm("ARCCOSINE", fm("MINIMUM", fm("MAXIMUM", vm("DOT_PRODUCT", rn, dn), -1.0), 1.0))
    rot = node("FunctionNodeAxisAngleToRotation"); L.new(axis, rot.inputs["Axis"]); L.new(ang, rot.inputs["Angle"])
    rv = node("FunctionNodeRotateVector"); L.new(vm("SUBTRACT", Pm, rp), rv.inputs["Vector"]); L.new(rot.outputs[0], rv.inputs["Rotation"])
    newp = vm("ADD", dp, rv.outputs[0])
    setb = node("GeometryNodeSetPosition"); L.new(mouthed, setb.inputs["Geometry"]); L.new(newp, setb.inputs["Position"])
    rr = node("FunctionNodeRotateRotation")
    try: rr.rotation_space = "GLOBAL"
    except Exception: pass
    L.new(named("rotation", "QUATERNION"), rr.inputs[0]); L.new(rot.outputs[0], rr.inputs[1])
    st3 = node("GeometryNodeStoreNamedAttribute", data_type="QUATERNION", domain="POINT"); st3.inputs["Name"].default_value = "rotation"
    L.new(setb.outputs[0], st3.inputs["Geometry"]); L.new(rr.outputs[0], [s for s in st3.inputs if s.name == "Value" and s.enabled][0])
    L.new(st3.outputs[0], go.inputs[0])
    mod = sp.modifiers.new("splat_bind", "NODES"); mod.node_group = g
    # rest POINT normal in the bind (no tearing) + eye bones with separate eye objects (gaze by bone)
    print("V2 bind:", splat_lib.fix_bind(g))
if C.get("eyes") and not RG: splat_lib.add_eyes(arm, sp, px, SKJ)
else: print("NO EYES in config: eye bones skipped")
sp["mouth_inputs"] = json.dumps({"group": "splat_bind", "sx": 'nodes["mouth_sx"].outputs[0].default_value', "sz": 'nodes["mouth_sz"].outputs[0].default_value'})

# --- 6. save + character.json
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "target.blend"))
ch = json.load(open(SRC_CHAR, encoding="utf-8"))
CC = C.get("character", {})
ch["name"] = CC.get("name", ch.get("name", "splat"))
ch.pop("shape_keys", None)
ch["toon"] = {"no_outline": CC.get("no_outline", ["splat_proxy"]), "outline_ratio": CC.get("outline_ratio", 0.004)}
if "face" in CC: ch["face"] = CC["face"]
ch["notes"] = (f"ガウススプラット版（{os.path.basename(PLY)}）。{sp.name} は {arm.name} の子で、GN（splat_bind）で "
               "splat_proxy（自動ウェイトの見えないメッシュ）の最寄りの面に追従する。口は GN の Value ノード mouth_sx / mouth_sz（key_mouth.py がキーを打つ）。"
               "目線は骨 eye_L（eye_R が写す）。寸法は rig の単位")
if RG:
    ch["notes"] = (f"ガウススプラット版（{os.path.basename(PLY)}）、部品ごとの固い付け方。{sp.name} は {arm.name} の子で、"
                   "GN（splat_bind）が点ごとの骨（属性 bone_id）の動きをそのまま当てる（曲がらない）。骨の動きは splat_rigid の空の"
                   "オブジェクトから読む。splat_proxy は影だけ。寸法は rig の単位")
json.dump(ch, open(os.path.join(OUT, "character.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("BUILD DONE", OUT)
