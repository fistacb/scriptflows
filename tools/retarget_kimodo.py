"""Retarget a Kimodo BVH onto the たいまつ探検家 Mini_rig (no add-ons).

blender -b TARGET.blend --python retarget_kimodo.py -- BVH OUT.blend [--render OUT_PREFIX] [--quality preview|final] [--shots SHOTS.json] [--nod NOD.json] [--bow BOW.json] [--swim SWIM.json] [--character CHARACTER.json]

--character: this character's values for the correction knobs (default: character.json next to TARGET.blend).

--shots: camera and light from a shot list (camera_rules.py). --render without it: follow / front / eye.
--nod: extra head pitch per frame from nod_boost.py (a too-small nod made readable).
--bow: extra torso pitch per frame from bow_scale.py (a too-deep bow made shallower).
--swim: seconds in which the body floats, leans forward and kicks: {"ranges": [{"t0": 0, "t1": 7}]} (other keys: SWIM_DEF).

For each mapped bone the target world rotation is
    R_t(f) = R_s(f) @ (Q @ R_s_rest)^-1 @ R_t_rest
where Q rotates the source rest bone direction onto the target rest bone
direction, so the target bone points where the source bone points (the T-pose
vs the rig's own rest pose is absorbed by Q). The source is first turned about Z
so its left/right axis matches the target's. Hips translation is scaled by
leg length. The result is baked as keyframes on Mini_rig; the source is removed.
"""
import bpy, sys, math, os, json, re
from mathutils import Matrix, Vector, Quaternion

argv = sys.argv[sys.argv.index("--") + 1:]
BVH, OUT = argv[0], argv[1]
RENDER = argv[argv.index("--render") + 1] if "--render" in argv else None
SHOTS = argv[argv.index("--shots") + 1] if "--shots" in argv else None
NOD = argv[argv.index("--nod") + 1] if "--nod" in argv else None
BOW = argv[argv.index("--bow") + 1] if "--bow" in argv else None
SWIM = argv[argv.index("--swim") + 1] if "--swim" in argv else None
QUALITY = argv[argv.index("--quality") + 1] if "--quality" in argv else "preview"
# --grip: {"two_hands": [[a, b], ...]} seconds of the motion's own clock in which the held item is gripped with both
# hands (script2video.clip_spans, cast_vocab.GRIPS). Needs character.json items[].object + items[].two_hands.
GRIP = json.load(open(argv[argv.index("--grip") + 1], encoding="utf-8")) if "--grip" in argv else {}

MAP = [  # target <- source, parents before children
    ("hips", "Hips"), ("spine", "Spine1"), ("chest", "Chest"), ("neck", "Neck1"), ("head", "Head"),
    ("upper_arm.L", "LeftArm"), ("forearm.L", "LeftForeArm"), ("hand.L", "LeftHand"),
    ("upper_arm.R", "RightArm"), ("forearm.R", "RightForeArm"), ("hand.R", "RightHand"),
    ("thigh.L", "LeftLeg"), ("shin.L", "LeftShin"), ("foot.L", "LeftFoot"),
    ("thigh.R", "RightLeg"), ("shin.R", "RightShin"), ("foot.R", "RightFoot"),
]

sc = bpy.context.scene
# character.json next to the target .blend (台本3D演技/キャラ設定/README.md): this character's own values for the
# knobs below. A value that is not there keeps the default written here (the たいまつ探検家's), so a character
# without the file works as before. Bone names are not read from it yet (MAP and the code below name them).
_cj = argv[argv.index("--character") + 1] if "--character" in argv else os.path.join(os.path.dirname(bpy.data.filepath), "character.json")
CHAR = json.load(open(_cj, encoding="utf-8")) if os.path.exists(_cj) else {}
RIG = CHAR.get("rig") or {}
tgt = bpy.data.objects[RIG.get("armature", "Mini_rig")]
# rig.bones (2026-10-23, 鹿獣人 = the first rig that is not a Mini_rig): the name in MAP -> this rig's bone, null when
# the rig has none (that source bone is left out). A rig with it is keyed through PoseBone.matrix, one bone at a time
# with the scene updated in between, so control bones whose parents are driven by constraints (Rigify: the FK
# controls hang from MCH bones) still land where the motion says. The Mini_rig path below is unchanged.
BONES = RIG.get("bones") or {}
MATRIX = bool(BONES)


def N(t):
    return BONES[t] if t in BONES else t


# rig.keep_pose: regexes of bones whose pose in the file (at its current frame) is kept for the whole clip, e.g. the
# fingers closed round a held item. rig.set: custom properties keyed at the first frame, e.g. Rigify's IK_FK switches.
sc0 = bpy.context.scene
sc0.frame_set(sc0.frame_current)
_keep_re = [re.compile(p) for p in RIG.get("keep_pose") or []]
KEPT = {pb.name: pb.matrix_basis.copy() for pb in tgt.pose.bones if any(r.search(pb.name) for r in _keep_re)}
for o in (tgt, bpy.data.objects.get("CamFollow")):
    if o and o.animation_data:
        o.animation_data.action = None
for pb in tgt.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()
# items[].object: a held item that is an object parented to the hand bone (not a prop bone). Its placement at the
# rig's rest pose is the reference for "upright" (items[].tip_axis: the object's own axis toward the tip).
ITEMS = [dict(_it, _rest=bpy.data.objects[_it["object"]].matrix_world.copy(),
              _basis=bpy.data.objects[_it["object"]].matrix_basis.copy())
         for _it in CHAR.get("items") or [] if _it.get("object") and _it["object"] in bpy.data.objects]

bpy.ops.object.select_all(action="DESELECT")
bpy.ops.import_anim.bvh(filepath=BVH, rotate_mode="QUATERNION", update_scene_fps=False, update_scene_duration=False)
src = bpy.context.selected_objects[0]
f0, f1 = (int(x) for x in src.animation_data.action.frame_range)
print("SRC", src.name, f0, f1)

SW = src.matrix_world
TWi = tgt.matrix_world.to_3x3().normalized().inverted()
TWf = tgt.matrix_world.to_3x3().inverted()  # with the object's scale: for positions (a scaled rig moved too far with TWi)


def rest(obj, name):
    b = obj.data.bones[name]
    mw = obj.matrix_world
    return (mw @ b.matrix_local).to_3x3().normalized(), mw @ b.head_local, mw @ b.tail_local


def right_axis(obj, l, r):
    v = rest(obj, r)[1] - rest(obj, l)[1]
    v.z = 0
    return v.normalized()


MAP = [(t, s) for t, s in MAP if N(t)]  # rig.bones null: this rig has no such bone
sr, tr = right_axis(src, "LeftArm", "RightArm"), right_axis(tgt, N("upper_arm.L"), N("upper_arm.R"))
yaw = math.atan2(tr.y, tr.x) - math.atan2(sr.y, sr.x)  # explicit Z turn (rotation_difference is ambiguous at 180 deg)
G = Matrix.Rotation(yaw, 3, "Z")
print("YAW_DEG", round(math.degrees(yaw), 1))
S = (rest(tgt, N("thigh.L"))[1] - rest(tgt, N("foot.L"))[1]).length / (rest(src, "LeftLeg")[1] - rest(src, "LeftFoot")[1]).length
print("SCALE", round(S, 5))

# Neck/head: the source carries a natural forward neck lean (~25 deg) that makes a
# big-headed chibi look like it is bowing. Their reference is how far the motion leans them forward or back most of
# the time (the median over the clip) instead of the rest pose, so only changes from it transfer. It was the first
# frame before: a head that hung down and to one side there kept the character looking up and leaning the other way
# for the rest of the clip (diver_intro 2026-12-25: 19-26 deg up, 5 deg sideways).
CALIB_MEDIAN = {"neck", "head"}
PROP_FOLLOW = {"prop.R": 0.0, "prop.L": 0.0}  # 0 = stay upright, 1 = follow the hand fully
# Arm correction for big-headed rigs: swing the whole arm outward about the chest
# forward axis (pivot = shoulder) when the hand comes inside MIN_LATERAL of the
# chest centre line or inside the head sphere. Angles are smoothed over time.
# held item: also keep a sphere (centre tip_up above the prop bone, radius tip_r) clear of the head
# held item, seen from the front (the chest's left-right / up plane): when the flame box and the face box overlap in
# height, the flame must sit beside the face by head_hw + flame_hw + margin. Sizes measured on the meshes (2026-10-10:
# the old spheres were too small and never fired; the flame sat at chin height, overlapping the face in 108 of 121
# frames from a front camera). Fix: first tilt the item outward about the grip (up to tilt_max deg), then swing the arm.
ARM_FIX = {"R": dict(min_lateral=4.5, prop="prop.R", tip_up=12.2, flame_hw=3.3, flame_hh=4.6, tilt_max=35),
           "L": dict(min_lateral=3.0)}  # rig units
FACE = dict(hw=5.9, hh=5.9, margin=0.5)  # face mesh half extents about head_c (hair and hat not counted)
ARM_MAX_DEG = 50  # never swing further than this (forward-pointing arms cannot reach the lateral target)
ARM_MIN_GAIN = 1.0  # rig units: a swing that cannot clear it and gains less than this is not made
# Bows on a big-headed rig: the head is most of what the viewer sees, so a head that tips as far as the torso
# reads as a much deeper bow (s2v_judge4 r1: torso 32 deg, measured as a light bow, read as "close to 90 deg").
# The head follows the bow by an adult's head share of the body height over this rig's (never more than 1).
HUMAN_HEAD_SHARE = 0.13
HEAD_CLEAR = 1.15  # x head radius (half of head bone length)
ARM_SMOOTH = 6  # frames, half window
# the character's own values (character.json): items[].follow, items[].tip, arm_fix, face
for _it in CHAR.get("items") or []:
    if _it.get("bone") and "follow" in _it:
        PROP_FOLLOW[_it["bone"]] = float(_it["follow"])
    _side = {"right": "R", "left": "L"}.get(_it.get("hand"))
    if _side and _it.get("bone") and (_it.get("tip") or ARM_FIX[_side].get("prop") != _it["bone"]):
        ARM_FIX[_side].update({"prop": _it["bone"], **{k: v for k, v in (_it.get("tip") or {}).items()
                                                      if k in ("tip_up", "flame_hw", "flame_hh", "tilt_max")}})
_af = CHAR.get("arm_fix") or {}
for _side in ("R", "L"):
    ARM_FIX[_side].update(_af.get(_side) or {})
ARM_MAX_DEG = int(_af.get("max_deg", ARM_MAX_DEG))
HEAD_CLEAR = float(_af.get("head_clear", HEAD_CLEAR))
ARM_SMOOTH = int(_af.get("smooth_frames", ARM_SMOOTH))
FACE.update(CHAR.get("face") or {})
if _af.get("off"):
    ARM_FIX = {}  # character.json "arm_fix": {"off": true} -- a character the torch-arm fixes do not fit
if MATRIX:
    ARM_FIX = {}  # the big-head arm fixes are written against the Mini_rig chain (pose[] of parents at rest)
print("CHARACTER", CHAR.get("name", "(no character.json)"), "PROP_FOLLOW", PROP_FOLLOW, "ARM_FIX", ARM_FIX,
      "BONES", {t: N(t) for t, _ in MAP} if MATRIX else "(Mini_rig names)")
corr = {}
sc.frame_set(f0)
for t, s in MAP:
    rs, hs, ts = rest(src, s)
    rt, ht, tt = rest(tgt, N(t))
    if t in CALIB_MEDIAN:
        ahead, ups = Vector((0.0, 0.0, 1.0)).cross(tr), []
        for f in range(f0, f1 + 1, 5):
            sc.frame_set(f)
            ups.append(math.asin(max(-1.0, min(1.0, (
                G @ (SW @ src.pose.bones[s].matrix).to_3x3().normalized() @ (G @ rs).inverted() @ ahead).z))))
        sc.frame_set(f0)
        up = sorted(ups)[len(ups) // 2]
        print("CALIB", t, "leans", round(math.degrees(up), 1), "deg most of the time (first frame",
              round(math.degrees(ups[0]), 1), "deg): taken as straight")
        lean = Matrix.Rotation(up, 3, tr)
        corr[t] = (lean @ G @ rs).inverted() @ rt
        continue
    if t == "hips":
        # No direction matching for the hips: the source Hips bone does not lie along the body (the BVH import
        # points it down and forward, to between its three children), so matching it onto an upright target hips
        # bone turned that bone about 155 deg for the whole clip. The spine and limbs carry their own rotations and
        # looked right, but everything weighted to the hips alone (belt, knife, sheath) went round with it
        # (機能紹介5, 2026-10-12: 152-154 deg). Only the source's change from its rest pose transfers, so the
        # target bone may point either way (いちご's points down, たいまつ探検家's up).
        corr[t] = (G @ rs).inverted() @ rt
        continue
    Q = (G @ (ts - hs)).normalized().rotation_difference((tt - ht).normalized()).to_matrix()
    corr[t] = (Q @ G @ rs).inverted() @ rt  # R_t(f) = (G @ R_s(f)) @ corr
arm_log = {s: [] for s in ARM_FIX}
prop_log = {}  # (prop name, frame) -> prop world matrix, so the swung arm can re-key it upright
src_hip_rest = G @ rest(src, "Hips")[1]
tgt_hip_rest = tgt.data.bones[N("hips")].head_local.copy()
for _bn, _m in KEPT.items():  # rig.keep_pose, held for the whole clip
    _pb = tgt.pose.bones[_bn]
    _pb.matrix_basis = _m
    _pb.keyframe_insert("location", frame=f0)
    _pb.keyframe_insert("rotation_euler" if len(_pb.rotation_mode) == 3 else "rotation_quaternion"
                        if _pb.rotation_mode == "QUATERNION" else "rotation_axis_angle", frame=f0)
    _pb.keyframe_insert("scale", frame=f0)
for _bn, _props in (RIG.get("set") or {}).items():
    for _k, _v in _props.items():
        tgt.pose.bones[_bn][_k] = _v
        tgt.pose.bones[_bn].keyframe_insert(f'["{_k}"]', frame=f0)
print("RIG kept", len(KEPT), "set", RIG.get("set") or {})


# --swim FILE.json: the body floats, leans forward and swims a breaststroke that is worked out here (Kimodo has no
# water): both hands reach ahead, sweep out and back, the legs draw up, kick, and the body glides. {"ranges": [{"t0",
# "t1", "tilt" deg forward, "look" deg the head is turned back up so the face looks ahead, "lift" and "bob" in body
# heights, "speed" body heights per second (mean) the way the character faces, "stroke" seconds of one stroke}]}.
# A range that starts at 0 or ends with the clip is swum from / to that end; elsewhere it eases from / to the motion
# of the sentence over "ease" seconds. Afterwards the character stays where the swim took it.
SWIM_DEF = {"tilt": 64.0, "look": 34.0, "lift": 0.45, "bob": 0.025, "speed": 0.4, "stroke": 2.0, "ease": 1.0}
SWIM_LOOK = {"neck": 0.5, "head": 1.0}
# One stroke: phase -> the direction of each part in the body's own frame (out to its side, front, toward the head).
# The hands stay in front of the chest, never past the head: a short arm would go into a big head there.
STROKE = {
    "upper_arm": [(0.00, (0.45, 0.75, 0.45)), (0.22, (0.45, 0.75, 0.45)), (0.42, (0.95, 0.35, 0.20)),
                  (0.58, (0.85, 0.05, -0.50)), (0.74, (0.65, 0.45, -0.60)), (0.88, (0.45, 0.75, 0.30))],
    "forearm": [(0.00, (0.05, 0.85, 0.50)), (0.22, (0.05, 0.85, 0.50)), (0.42, (0.85, 0.50, 0.20)),
                (0.58, (0.60, 0.20, -0.80)), (0.74, (-0.05, 0.95, -0.10)), (0.88, (0.00, 0.90, 0.40))],
    "thigh": [(0.00, (0.05, 0.05, -1.0)), (0.50, (0.05, 0.05, -1.0)), (0.74, (0.55, 0.65, -0.55)),
              (0.84, (0.65, 0.25, -0.75)), (0.94, (0.10, 0.00, -1.0))],
    "shin": [(0.00, (0.02, -0.05, -1.0)), (0.50, (0.02, -0.10, -1.0)), (0.74, (0.25, -0.65, -0.70)),
             (0.84, (0.65, -0.15, -0.75)), (0.94, (0.08, 0.00, -1.0))],
    "foot": [(0.00, (0.00, 0.20, -1.0)), (0.50, (0.00, 0.20, -1.0)), (0.74, (0.50, 0.30, -0.80)),
             (0.84, (0.70, 0.30, -0.65)), (0.94, (0.05, 0.20, -1.0))],
}
STROKE["hand"] = STROKE["forearm"]
KICK_AT = 0.76  # phase where the legs start to push
SWIM_AT = {}  # frame -> (weight, turn of the whole body, move of the hips, {bone: its matrix before the turn})


def stroke_dir(part, ph):
    keys = STROKE[part]
    for (p0, a), (p1, b) in zip(keys, keys[1:] + [(1.0, keys[0][1])]):
        if p0 <= ph <= p1:
            u = (ph - p0) / (p1 - p0)
            return Vector(a).lerp(Vector(b), u * u * (3 - 2 * u)).normalized()


def stroke_push(ph):
    """The speed over one stroke: up fast at the kick, then slowing until the next one."""
    q = (ph - KICK_AT) % 1.0
    up = min(1.0, q / 0.16)
    return 0.35 + 1.5 * up * up * (3 - 2 * up) * (1.0 - max(0.0, q - 0.16) / 0.84) ** 1.6


def plan_swim():
    fps_s = 30.0
    zs = [z for b in tgt.data.bones for z in (b.head_local.z, b.tail_local.z)]
    height, sec = max(zs) - min(zs), (f1 - f0 + 1) / fps_s
    mean = sum(stroke_push(k / 100) for k in range(100)) / 100
    ranges = [{**SWIM_DEF, **r} for r in json.load(open(SWIM, encoding="utf-8"))["ranges"]]
    hips = src.pose.bones[dict(MAP)["hips"]]
    rest_of = {t: tgt.data.bones[N(t)].matrix_local.to_3x3().normalized() for t, _ in MAP}
    for r in ranges:  # the way the character faces: the mean over the range, so a sway of the hips does not steer it
        way = Vector()
        for f in range(max(f0, f0 + int(r["t0"] * fps_s)), min(f1, f0 + int(r["t1"] * fps_s)) + 1, 5):
            sc.frame_set(f)
            way += (TWi @ (G @ (SW @ hips.matrix).to_3x3().normalized() @ corr["hips"])) @ rest_of["hips"].inverted() @ Vector((0, 1, 0))
        way.z = 0.0
        r["way"] = way.normalized() if way.length > 1e-4 else Vector((0, 1, 0))
    gone = Vector()
    for f in range(f0, f1 + 1):
        t, w_all, turn, move, limbs = (f - f0) / fps_s, 0.0, Matrix.Identity(3), Vector(), {}
        for r in ranges:
            up = 1.0 if r["t0"] <= 0 else (t - r["t0"]) / r["ease"]
            down = 1.0 if r["t1"] >= sec - 0.1 else (r["t1"] - t) / r["ease"]
            w = max(0.0, min(1.0, up, down))
            w = w * w * (3 - 2 * w)
            if w <= 0:
                continue
            ph = ((t - r["t0"]) / r["stroke"]) % 1.0
            w_all, side = w, r["way"].cross(Vector((0, 0, 1)))  # side: the character's right; a negative turn leans forward
            # the chest rises a little as the hands sweep, and sinks into the glide
            rise = 5.0 * math.sin(math.tau * (ph - 0.25))
            turn = Matrix.Rotation(-math.radians((r["tilt"] - rise) * w), 3, side)
            gone += r["way"] * (r["speed"] * height * w / fps_s * stroke_push(ph) / mean)
            move = Vector((0, 0, height * w * (r["lift"] + r["bob"] * math.sin(math.tau * (ph - 0.3)))))
            face = Vector((0, 1, 0)).rotation_difference(r["way"]).to_matrix()
            for bone, rest3 in rest_of.items():
                part, _, s = bone.partition(".")
                if part in STROKE and s:
                    d = stroke_dir(part, ph)
                    d = side * (d.x if s == "R" else -d.x) + r["way"] * d.y + Vector((0, 0, d.z))
                    now = face @ rest3
                    limbs[bone] = (now @ Vector((0, 1, 0))).rotation_difference(d).to_matrix() @ now
                elif not s:
                    limbs[bone] = Matrix.Rotation(math.radians(r["look"] * SWIM_LOOK.get(bone, 0.0)), 3, side) @ face @ rest3
        SWIM_AT[f] = (w_all, turn, move + gone, limbs)
    print("SWIM ranges", len(ranges), "moved", round(gone.length, 1), "body height", round(height, 1))


RAISED = {"R": {}, "L": {}}  # side -> frame -> how far (0-1) the arm is opened for a raised hand
ASIDE = {"R": {}, "L": {}}  # side -> frame -> how far (0-1) the arm is kept beside the body on its way up and down
WAVE = {"R": {}, "L": {}}  # side -> frame -> how far the raised forearm is swung outward from its own middle (rad)


def plan_wave():
    """character.json arm_fix.R/L "raised_open" (0-1): an arm whose hand is held up above the elbow (a wave) goes this
    far toward "the whole arm up at a slant beside the head", so that a short arm shows beside a wide helmet. It opens
    0.3 s before the hand comes up and closes 0.3 s after, so the hand goes up and down outside the body.
    "raised_swing": times the side-to-side swing of a raised forearm is made as large (Kimodo's wave can be a few
    degrees, which short arms do not show). The middle is the mean over 0.8 s.
    "raised_up": [upper arm, forearm] how steeply each goes up in that pose (default 0.6, 1.0); lower for a helmet so
    wide that the raised arm would go into it.
    "raised_front": how much of it goes forward (default 0): beside a wide helmet the hand is behind its rim when seen
    from the front, so the arm comes forward until the hand is in front of the rim."""
    sb, names = src.pose.bones, dict(MAP)
    at = lambda bone: G @ (SW @ sb[names[bone]].head)
    for side in WAVE:
        cfg = ARM_FIX.get(side) or {}
        if not cfg.get("raised_open") or f"hand.{side}" not in names:
            continue
        ang, up = [], []
        for f in range(f0, f1 + 1):
            sc.frame_set(f)
            out = at(f"upper_arm.{side}") - at("upper_arm.L" if side == "R" else "upper_arm.R")
            out.z = 0.0
            v = at(f"hand.{side}") - at(f"forearm.{side}")
            ang.append(math.atan2(v.dot(out.normalized()), v.z))
            up.append(max(0.0, min(1.0, v.normalized().z / 0.6)))
        held = [max(up[max(0, i - 9):i + 10]) for i in range(len(up))]
        wide = [max(up[max(0, i - 22):i + 23]) for i in range(len(up))]
        for i, a in enumerate(ang):
            near = held[max(0, i - 7):i + 8]
            w = sum(near) / len(near)
            RAISED[side][f0 + i] = w * w * (3 - 2 * w)
            near = wide[max(0, i - 7):i + 8]
            w = sum(near) / len(near)
            ASIDE[side][f0 + i] = w * w * (3 - 2 * w)
            near = ang[max(0, i - 12):i + 13]
            d = (a - sum(near) / len(near)) * (cfg.get("raised_swing", 1.0) - 1.0)
            WAVE[side][f0 + i] = max(-math.radians(22), min(math.radians(22), d)) * up[i]


def opened(f, t, pm):
    """The bone matrix with the opening of a raised arm on it (plan_wave)."""
    part, _, side = t.partition(".")
    w = RAISED.get(side, {}).get(f, 0.0) if part in ("upper_arm", "forearm", "hand") else 0.0
    aside = ASIDE.get(side, {}).get(f, 0.0) if part in ("upper_arm", "forearm", "hand") else 0.0
    if w <= 0 and aside <= 0:
        return pm
    sb, names = src.pose.bones, dict(MAP)
    at = lambda bone: G @ (SW @ sb[names[bone]].head)
    el, ha = at(f"forearm.{side}"), at(f"hand.{side}")
    out = at(f"upper_arm.{side}") - at("upper_arm.L" if side == "R" else "upper_arm.R")
    out.z = 0.0
    out.normalize()
    now = (el - at(f"upper_arm.{side}")) if part == "upper_arm" else (ha - el)
    goal = out + Vector((0, 0, ARM_FIX[side].get("raised_up", (0.6, 1.0))[0 if part == "upper_arm" else 1]))
    goal += Vector((0, 0, 1 if side == "R" else -1)).cross(out) * ARM_FIX[side].get("raised_front", 0.0)
    # beside the body first (same height, but outward instead of in front of the chest), then up at a slant from there:
    # the straight way from the raised arm to an arm held in front would lead the hand across the chin
    now = now.normalized()
    level = math.sqrt(max(0.0, 1.0 - now.z ** 2))
    beside = out * max(level, 0.45) + Vector((0, 0, now.z))
    way = now.lerp(beside, aside).normalized()
    way = Matrix.Identity(3).to_quaternion().slerp(way.rotation_difference(goal), ARM_FIX[side]["raised_open"] * w) @ way
    q = now.rotation_difference(way).to_matrix()
    swing = WAVE[side].get(f, 0.0) * w * (0.4 if part == "upper_arm" else 1.0)
    q = Matrix.Rotation(swing, 3, Vector((0, 0, 1)).cross(out)) @ q
    return Matrix.Translation(pm.translation) @ (q @ pm.to_3x3()).to_4x4()


def kept_out(f, t, pm):
    """character.json arm_fix.R/L "forearm_out": the least outward share (-1..1) of the way the forearm points. A short
    arm whose elbow is already out at the side cannot be swung clear of a wide body from the shoulder (ARM_FIX): there the
    forearm itself is turned outward until it has this share."""
    part, _, side = t.partition(".")
    least = (ARM_FIX.get(side) or {}).get("forearm_out") if part in ("forearm", "hand") else None
    if least is None:
        return pm
    sb, names = src.pose.bones, dict(MAP)
    at = lambda bone: G @ (SW @ sb[names[bone]].head)
    out = at(f"upper_arm.{side}") - at("upper_arm.L" if side == "R" else "upper_arm.R")
    out.z = 0.0
    out.normalize()
    out = TWi @ out
    now = pm.to_3x3().col[1].normalized()
    have = now.dot(out)
    if have >= least:
        return pm
    rest = now - out * have
    if rest.length < 1e-4:
        return pm
    way = out * least + rest.normalized() * math.sqrt(1.0 - least * least)
    return Matrix.Translation(pm.translation) @ (now.rotation_difference(way).to_matrix() @ pm.to_3x3()).to_4x4()


def swum(f, t, pm):
    """The bone matrix with the swim of the frame on it: the hips are moved, every bone goes to the stroke's pose."""
    pm = kept_out(f, t, opened(f, t, pm))
    if f not in SWIM_AT:
        return pm
    w, turn, move, limbs = SWIM_AT[f]
    head = pm.translation + (move if t == "hips" else Vector())
    m = pm.to_3x3()
    if t in limbs:
        m = turn @ m.to_quaternion().slerp(limbs[t].to_quaternion(), w).to_matrix()
    return Matrix.Translation(head) @ m.to_4x4()  # not swimming now: it stays where an earlier swim took it


def key_matrix(f):
    """rig.bones: one frame through PoseBone.matrix. The scene is updated before each bone, so its head is where
    its (constraint-driven) parent puts it now; only the hips control is moved. Returns pose[] like the Mini_rig path."""
    pose = {}
    for t, s in MAP:
        pbs = src.pose.bones[s]
        rot_w = G @ (SW @ pbs.matrix).to_3x3().normalized() @ corr[t]
        pb = tgt.pose.bones[N(t)]
        pb.rotation_mode = "QUATERNION"
        if t == "hips":
            head = tgt_hip_rest + TWf @ ((G @ (SW @ pbs.head) - src_hip_rest) * S)
        else:
            bpy.context.view_layer.update()
            pb.location = (0.0, 0.0, 0.0)
            head = pb.matrix.translation.copy()
        pm = swum(f, t, Matrix.Translation(head) @ (TWi @ rot_w).to_4x4())
        pb.matrix = pm
        pose[t] = pm
        pb.keyframe_insert("rotation_quaternion", frame=f)
        if t == "hips":
            pb.keyframe_insert("location", frame=f)
        else:
            pb.location = (0.0, 0.0, 0.0)
    return pose


if SWIM:
    plan_swim()
plan_wave()
for f in range(f0, f1 + 1):
    sc.frame_set(f)
    if MATRIX:
        key_matrix(f)
        continue
    pose = {b.name: b.matrix_local.copy() for b in tgt.data.bones if b.name not in dict(MAP)}  # unmapped stay at rest
    for t, s in MAP:
        pbs = src.pose.bones[s]
        rot_w = G @ (SW @ pbs.matrix).to_3x3().normalized() @ corr[t]
        bone = tgt.data.bones[t]
        prest, ppose = bone.parent.matrix_local, pose[bone.parent.name]
        if t == "hips":
            head = tgt_hip_rest + TWf @ ((G @ (SW @ pbs.head) - src_hip_rest) * S)
        else:
            head = (ppose @ prest.inverted() @ bone.matrix_local).translation
        pm = swum(f, t, Matrix.Translation(head) @ (TWi @ rot_w).to_4x4())
        pose[t] = pm
        basis = (prest.inverted() @ bone.matrix_local).inverted() @ ppose.inverted() @ pm
        pb = tgt.pose.bones[t]
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = basis.to_quaternion()
        pb.keyframe_insert("rotation_quaternion", frame=f)
        if t == "hips":
            pb.location = basis.translation
            pb.keyframe_insert("location", frame=f)
    # arm correction: find the outward swing needed this frame (applied after smoothing)
    crest = tgt.data.bones["chest"].matrix_local.to_3x3()
    cdelta = pose["chest"].to_3x3() @ crest.inverted()
    right_ax, fwd_ax, up_ax = cdelta @ Vector((1, 0, 0)), cdelta @ Vector((0, 1, 0)), cdelta @ Vector((0, 0, 1))
    hb = tgt.data.bones["head"]
    head_c = (pose["head"] @ Matrix.Translation((0, hb.length * 0.5, 0))).translation
    head_r = hb.length * 0.5 * HEAD_CLEAR
    chest_c = pose["chest"].translation
    for side, cfg in ARM_FIX.items():
        sgn = 1 if side == "R" else -1
        sh = pose[f"upper_arm.{side}"].translation
        hand = pose[f"hand.{side}"].translation
        prop_head = None
        if cfg.get("prop"):
            pr = tgt.data.bones[cfg["prop"]]
            prop_head = (pose[pr.parent.name] @ pr.parent.matrix_local.inverted() @ pr.matrix_local).translation
            tip_up = Vector((0, 0, cfg["tip_up"]))  # props are kept upright (PROP_FOLLOW = 0), also after the arm swing
        # how far short of its clearance (rig units, 0 = fine): the hand from the chest line and the head ...
        def hand_short(ang):
            h = sh + Matrix.Rotation(ang, 3, fwd_ax) @ (hand - sh)
            return max(0.0, cfg["min_lateral"] - sgn * (h - chest_c).dot(right_ax)) + max(0.0, head_r - (h - head_c).length)

        def tip_at(ang, tilt):
            return sh + Matrix.Rotation(ang, 3, fwd_ax) @ (prop_head - sh) + Matrix.Rotation(tilt, 3, fwd_ax) @ tip_up

        # ... and the flame from the side of the face (0 when it is above or below the face)
        def tip_short(ang, tilt):
            if prop_head is None:
                return 0.0
            v = tip_at(ang, tilt) - head_c
            if abs(v.dot(up_ax)) >= FACE["hh"] + cfg["flame_hh"]:
                return 0.0
            return max(0.0, FACE["hw"] + cfg["flame_hw"] + FACE["margin"] - sgn * v.dot(right_ax))

        def least(steps, short):
            """(value, what is left): the first step that clears it; when none does, the smallest step that gets
            as close as any. The old code jumped to the largest step there: with the hand in front of the chest and
            0.1-0.5 short of min_lateral (s2v_judge4, seed 0, frames 51-55) no swing about the forward axis could
            reach it, so the arm opened the full 50 deg for nothing, and the tilt was skipped on those frames."""
            costs = [short(x) for x in steps]
            best = min(costs)
            return next((x, c) for x, c in zip(steps, costs) if c <= best + 0.1)
        d = 1 if sgn * (sh + Matrix.Rotation(0.05, 3, fwd_ax) @ (hand - sh) - chest_c).dot(right_ax) > sgn * (hand - chest_c).dot(right_ax) else -1
        need, tilt = 0.0, 0.0
        # first tilt the held item outward about the grip: the arm keeps its shape
        if tip_short(0.0, 0.0) > 0:
            side_of = lambda t: sgn * (tip_at(0.0, t) - head_c).dot(right_ax)
            td = 1 if side_of(0.05) > side_of(0.0) else -1
            tilt, _ = least([td * math.radians(2.5 * k) for k in range(0, int(cfg.get("tilt_max", 0) / 2.5) + 1)],
                            lambda t: tip_short(0.0, t))
        # then swing the arm, only when that buys at least ARM_MIN_GAIN
        now = hand_short(0.0) + tip_short(0.0, tilt)
        if now > 0:
            ang, left = least([d * math.radians(2 * k) for k in range(0, ARM_MAX_DEG // 2 + 1)],
                              lambda a: hand_short(a) + tip_short(a, tilt))
            if left <= 0.1 or now - left >= ARM_MIN_GAIN:
                need = ang * (1.0 - SWIM_AT[f][0] if f in SWIM_AT else 1.0)  # a swimming arm has its own path
        arm_log[side].append((f, need, sh.copy(), fwd_ax.copy(), pose[f"upper_arm.{side}"].copy(), pose["chest"].copy(), tilt))
    # Held props: keep the prop bone upright (rest orientation) and only turn it
    # with the hips' heading, so wrist twist from the motion does not swing the
    # item behind the body. PROP_FOLLOW blends back toward following the hand.
    hip_delta = (pose["hips"].to_3x3() @ tgt.data.bones["hips"].matrix_local.to_3x3().inverted()).to_euler()
    yaw_m = Matrix.Rotation(hip_delta.z, 3, "Z")
    for pn, follow in PROP_FOLLOW.items():
        bone = tgt.data.bones.get(pn)
        if bone is None:
            continue
        prest, ppose = bone.parent.matrix_local, pose[bone.parent.name]
        hand_follow = (ppose @ prest.inverted() @ bone.matrix_local)
        upright = yaw_m @ bone.matrix_local.to_3x3()
        q = upright.to_quaternion().slerp(hand_follow.to_quaternion(), follow)
        pm = Matrix.Translation(hand_follow.translation) @ q.to_matrix().to_4x4()
        basis = (prest.inverted() @ bone.matrix_local).inverted() @ ppose.inverted() @ pm
        prop_log[(pn, f)] = pm
        pb = tgt.pose.bones[pn]
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = basis.to_quaternion()
        pb.keyframe_insert("rotation_quaternion", frame=f)
# apply smoothed arm swings (max-hold then box blur so the arm starts moving before it would hit)
def _smooth(raw):
    n = len(raw)
    held = [max(raw[max(0, i - ARM_SMOOTH):i + ARM_SMOOTH + 1], key=abs) for i in range(n)]
    return [sum(held[max(0, i - ARM_SMOOTH):i + ARM_SMOOTH + 1]) / len(held[max(0, i - ARM_SMOOTH):i + ARM_SMOOTH + 1]) for i in range(n)]


for side, rows in arm_log.items():
    sm, st = _smooth([r[1] for r in rows]), _smooth([r[6] for r in rows])
    bone = tgt.data.bones[f"upper_arm.{side}"]
    pb = tgt.pose.bones[bone.name]
    for (f, _, sh, fwd, pm, ppose, _t), ang, tl in zip(rows, sm, st):
        if abs(ang) < 1e-4 and abs(tl) < 1e-4:
            continue
        rot = Matrix.Translation(sh) @ Matrix.Rotation(ang, 4, fwd) @ Matrix.Translation(-sh)
        if abs(ang) >= 1e-4:
            basis = (bone.parent.matrix_local.inverted() @ bone.matrix_local).inverted() @ ppose.inverted() @ (rot @ pm)
            pb.rotation_quaternion = basis.to_quaternion()
            pb.keyframe_insert("rotation_quaternion", frame=f)
        pn = ARM_FIX[side].get("prop")
        if pn and (pn, f) in prop_log:
            # the hand moved with the arm: move the prop with it; keep it upright except for the outward tilt
            sc.frame_set(f)
            hand_w = tgt.pose.bones[f"hand.{side}"].matrix.copy()  # armature space, like pose[]
            old = prop_log[(pn, f)]
            new = Matrix.Translation((rot @ old).translation) @ (Matrix.Rotation(tl, 3, fwd) @ old.to_3x3()).to_4x4()
            pbone = tgt.data.bones[pn]
            pbasis = (pbone.parent.matrix_local.inverted() @ pbone.matrix_local).inverted() @ hand_w.inverted() @ new
            ppb = tgt.pose.bones[pn]
            ppb.rotation_quaternion = pbasis.to_quaternion()
            ppb.keyframe_insert("rotation_quaternion", frame=f)
    print("ARM_FIX", side, "frames corrected", sum(1 for a in sm if abs(a) > 1e-4), "max_deg", round(math.degrees(max(map(abs, sm), default=0)), 1),
          "tilt frames", sum(1 for t in st if abs(t) > 1e-4), "tilt max_deg", round(math.degrees(max(map(abs, st), default=0)), 1))
def pitch_axis(name):
    """The axis a bone is turned about to pitch it (bow, nod), in the bone's own space: the rig's left-right axis,
    pointing to the character's right (armature -X), so a positive turn leans forward. たいまつ探検家's bones have
    their local X there, and the fixes below were written as turns about local X; いちご's bones have local X the
    other way, so its bows were made deeper instead of shallower (ochakai 2026-10-12: 62 deg became about 100)."""
    return (tgt.data.bones[name].matrix_local.to_3x3().inverted() @ Vector((-1.0, 0.0, 0.0))).normalized()


def head_follow():
    """How much of a head movement a big-headed rig takes over: an adult's head share of the height over this rig's."""
    hb = tgt.data.bones[N("head")]
    low = min(min(b.head_local.z, b.tail_local.z) for b in tgt.data.bones)
    return min(1.0, HUMAN_HEAD_SHARE / (hb.length / (hb.tail_local.z - low)))


if BOW:
    # bow_scale.py (補正): extra torso pitch per source frame, positive = more forward lean (the file holds negative
    # values: a too-deep bow made shallower). Applied to the first spine bone (the hips' child that is not a leg,
    # Kimodo Spine1 in MAP); its local X is the rig's left-right axis and a positive turn about it leans forward,
    # the same convention as the head bone below (there the sign is flipped because nod deg are negative = down).
    # "head_deg" (nod_boost.py's sign: positive = head up) turns the head bone back by the same share, so the head
    # does not hang at the full depth over a shallower torso. It is keyed before --nod, which multiplies onto it.
    # Held items: turning the spine back would tip them back with the arm (bow_fix1: the torch fell 33 deg behind
    # the head), so they are re-keyed to the orientation ARM_FIX / PROP_FOLLOW gave them, at the hand's new place.
    bow = json.load(open(BOW, encoding="utf-8"))
    deg, hdeg = bow["deg"], bow.get("head_deg") or []
    SPINE, HEAD = N("spine") or N("chest"), N("head")  # rig.bones: a rig without a spine bone bows at the chest
    pb, hpb = tgt.pose.bones[SPINE], tgt.pose.bones[HEAD]
    props = [pn for pn in PROP_FOLLOW if tgt.data.bones.get(pn) is not None]
    n_bow = n_prop = 0
    for i, d in enumerate(deg):
        f = f0 + i
        hd = hdeg[i] if i < len(hdeg) else 0.0
        if (abs(d) < 1e-3 and abs(hd) < 1e-3) or f > f1:
            continue
        sc.frame_set(f)
        saves = {pn: tgt.pose.bones[pn].matrix.copy() for pn in props}  # armature space, before the turn
        if abs(d) >= 1e-3:
            pb.rotation_quaternion = pb.rotation_quaternion @ Quaternion(pitch_axis(SPINE), math.radians(d))
            pb.keyframe_insert("rotation_quaternion", frame=f)
        if abs(hd) >= 1e-3:
            hpb.rotation_quaternion = hpb.rotation_quaternion @ Quaternion(pitch_axis(HEAD), math.radians(-hd))
            hpb.keyframe_insert("rotation_quaternion", frame=f)
        if abs(d) >= 1e-3:
            bpy.context.view_layer.update()
            for pn, save in saves.items():
                pbone = tgt.data.bones[pn]
                hand_w = tgt.pose.bones[pbone.parent.name].matrix.copy()
                grip = (hand_w @ pbone.parent.matrix_local.inverted() @ pbone.matrix_local).translation
                new = Matrix.Translation(grip) @ save.to_3x3().to_4x4()
                pbasis = (pbone.parent.matrix_local.inverted() @ pbone.matrix_local).inverted() @ hand_w.inverted() @ new
                ppb = tgt.pose.bones[pn]
                ppb.rotation_quaternion = pbasis.to_quaternion()
                ppb.keyframe_insert("rotation_quaternion", frame=f)
                n_prop += 1
        n_bow += 1
    print("BOW_SCALE frames", n_bow, "max_deg", round(max(map(abs, deg), default=0), 1),
          "head_max_deg", round(max(map(abs, hdeg), default=0), 1), "prop_rekeyed", n_prop)
    # body shape (補正): on a big-headed rig the head follows the bow only in part (HUMAN_HEAD_SHARE). Measured on
    # the keyed pose: how much further the head tips than when the range began; the share that is
    # too much is turned back about the head bone's X, fading over 0.2 s at both ends. --nod multiplies onto it.
    # (the tip is the angle from straight up, not a signed pitch: the hips bone's own forward is not the way the
    # character faces on this rig, so a signed measure against it came out near zero)
    follow = head_follow()

    def head_tip():  # the head bone's axis from straight up, degrees
        return math.degrees((hpb.matrix.to_3x3() @ Vector((0, 1, 0))).angle(Vector((0, 0, 1))))
    fps_b, n_head, back_max = float(bow.get("fps", 30.0)), 0, 0.0
    for r in (bow.get("ranges") or []) if follow < 0.999 else []:
        a, b = f0 + int(round(r["t0"] * fps_b)), min(f1, f0 + int(round(r["t1"] * fps_b)) - 1)
        fade = max(1, int(0.2 * fps_b))
        sc.frame_set(a)
        base = head_tip()
        for f in range(a + 1, b + 1):
            sc.frame_set(f)
            back = (1.0 - follow) * max(0.0, head_tip() - base) * min(1.0, (f - a) / fade, (b - f) / fade)
            if back < 1e-3:
                continue
            hpb.rotation_quaternion = hpb.rotation_quaternion @ Quaternion(pitch_axis(HEAD), math.radians(-back))
            hpb.keyframe_insert("rotation_quaternion", frame=f)
            n_head, back_max = n_head + 1, max(back_max, back)
    print("BOW_HEAD follow", round(follow, 2), "frames", n_head, "turned back max_deg", round(back_max, 1))
if NOD:
    # nod_boost.py (補正): extra head pitch per source frame, negative = head down. The head bone's local X
    # is the rig's left-right axis and a positive turn about it tips the face forward (+Z up -> +Y front).
    deg = json.load(open(NOD, encoding="utf-8"))["deg"]
    pb = tgt.pose.bones[N("head")]
    n_nod = 0
    for i, d in enumerate(deg):
        f = f0 + i
        if abs(d) < 1e-3 or f > f1:
            continue
        sc.frame_set(f)
        pb.rotation_quaternion = pb.rotation_quaternion @ Quaternion(pitch_axis(N("head")), math.radians(-d))
        pb.keyframe_insert("rotation_quaternion", frame=f)
        n_nod += 1
    print("NOD_BOOST frames", n_nod, "max_deg", round(max(map(abs, deg), default=0), 1))
# Head carried to one side, up or down (補正): people hold the head a few degrees off straight while they walk, wave or
# nod; on a big head the same angle reads as a neck that is bent all the time (diver_intro 2026-12-25). The head keeps
# the share of it that a bow keeps (head_follow; character.json "head_side": 0..1 sets it, 1 = as the motion has it).
# Sideways: every frame. Up and down: only the slow part (HEAD_SLOW seconds), and at most HEAD_UP_MAX degrees of it, so
# a nod stays whole and a scripted look up still looks up; not in a bow. Measured on the keyed pose, after --bow and
# --nod; turning is not touched.
HEAD_SLOW, HEAD_UP_MAX = 1.0, 15.0
side_keep = float(CHAR.get("head_side", head_follow()))
if side_keep < 0.999:
    hpb, hrest = tgt.pose.bones[N("head")], tgt.data.bones[N("head")].matrix_local.to_3x3().inverted()
    z = Vector((0.0, 0.0, 1.0))
    front = z.cross((TWi @ tr).normalized())  # the way the rig faces at rest, armature space
    frames = list(range(f0, f1 + 1))
    free = [1.0 - (SWIM_AT[f][0] if f in SWIM_AT else 0.0) for f in frames]  # swimming sets its own head
    still = list(free)
    if BOW:
        for r in json.load(open(BOW, encoding="utf-8")).get("ranges") or []:
            for i in range(max(0, int(r["t0"] * 30)), min(len(still), int(r["t1"] * 30) + 1)):
                still[i] = 0.0
    ups = []
    for f in frames:
        sc.frame_set(f)
        face = (hpb.matrix.to_3x3().normalized() @ hrest @ front).normalized()
        ups.append(math.degrees(math.asin(max(-1.0, min(1.0, face.z)))))
    reach = int(3 * HEAD_SLOW * 30)
    bell = [math.exp(-0.5 * (k / (HEAD_SLOW * 30)) ** 2) for k in range(-reach, reach + 1)]
    was = now = 0.0
    slow_was = slow_now = 0.0
    for i, f in enumerate(frames):
        near = [(bell[k - i + reach], k) for k in range(max(0, i - reach), min(len(frames), i + reach + 1))]
        weight = sum(w * still[k] for w, k in near)
        slow = sum(w * still[k] * ups[k] for w, k in near) / weight if weight > 1e-3 else 0.0
        part = (1.0 - side_keep) * free[i]
        lower = part * weight / sum(w for w, _ in near) * max(-HEAD_UP_MAX, min(HEAD_UP_MAX, slow))
        if part < 1e-3:
            continue
        sc.frame_set(f)
        m = hpb.matrix.to_3x3().normalized()
        face = (m @ hrest @ front).normalized()
        flat = Vector((face.x, face.y, 0.0))
        if flat.length < 0.2:
            continue
        side = flat.normalized().cross(z)  # the head's own right, level
        tilt = math.asin(max(-1.0, min(1.0, (m @ hrest @ z).dot(side))))
        was, now = max(was, abs(tilt)), max(now, abs(tilt) * (1.0 - part))
        slow_was, slow_now = max(slow_was, abs(slow)), max(slow_now, abs(slow - lower))
        turn = Quaternion(m.inverted() @ side, -math.radians(lower)) @ Quaternion(m.inverted() @ face, -tilt * part)
        hpb.rotation_quaternion = hpb.rotation_quaternion @ turn
        hpb.keyframe_insert("rotation_quaternion", frame=f)
    print("HEAD_SIDE keep", round(side_keep, 2), "sideways max_deg", round(math.degrees(was), 1), "->",
          round(math.degrees(now), 1), "| up/down, slow part max_deg", round(slow_was, 1), "->", round(slow_now, 1))
# Held objects (items[].object, 2026-10-23). Out of the two-hand spans the item stands upright (tip_axis up), turned
# only with the hips' heading, like PROP_FOLLOW for prop bones (follow 1 = stays as the hand turns it). In a span of
# --grip two_hands it turns about the grip so its line from the holding hand to items[].two_hands.grip (an empty on
# the item) runs toward the other hand as the motion puts it; the other arm is switched to IK (two_hands.ik: a
# custom property, e.g. Rigify's IK_FK) and its hand follows the grip empty (the rig's own IK target constraint).
# The switch and the turn fade in over blend_sec before the span and out after it.
SRC_FPS = 30  # the BVH's frame rate (script2video FPS)
for it in ITEMS:
    ob = bpy.data.objects[it["object"]]
    ob.rotation_mode = "QUATERNION"
    tip = Vector(it.get("tip_axis", (0.0, 0.0, 1.0))).normalized()
    R_rest = it["_rest"].to_3x3().normalized()
    R0 = (R_rest @ tip).rotation_difference(Vector((0.0, 0.0, 1.0))).to_matrix() @ R_rest
    follow = float(it.get("follow", 0.0))
    th = it.get("two_hands") or {}
    gob = bpy.data.objects.get(th.get("grip", ""))
    own = {"right": "R", "left": "L"}.get(it.get("hand"), "R")
    other = {"right": "R", "left": "L"}.get(th.get("hand"), "L" if own == "R" else "R")
    if gob and th.get("grip_shift"):
        # the hands further apart (deer_spear2 2026-10-23: at 0.48 m the thrust pushed the shaft through the body):
        # the grip empty moves along the item's tip axis, in the item's own units
        gob.location = gob.location + tip * float(th["grip_shift"])
        bpy.context.view_layer.update()
    g_dir = (ob.matrix_world.inverted() @ gob.matrix_world).translation.normalized() if gob else None
    spans = [(f0 + round(a * SRC_FPS), f0 + round(b * SRC_FPS)) for a, b in GRIP.get("two_hands") or []] if gob else []
    BL = max(1, round(float(th.get("blend_sec", 0.3)) * SRC_FPS))
    ik = th.get("ik") or {}
    hips_rest = tgt.data.bones[N("hips")].matrix_local.to_3x3()

    def weight(f):
        return max([min(1.0, max(0.0, min((f - (a - BL)) / BL, (b + BL - f) / BL))) for a, b in spans] or [0.0])
    # two_hands.ik_own (both arms in IK, deer_spear2 2026-10-23): with only the other arm in IK the holding hand stayed
    # at the hip where the motion left it, and the other hand fell 0.6-0.8 m short of the grip. Instead the item is
    # placed by the body: its middle between the grips at the middle of the two hands of the motion, its tip along
    # the facing (aim "forward") or the hands' line; the holding hand's IK target (ik_own.target) is keyed so the
    # item, still a child of the hand, lands there; the other hand takes the grip as before.
    ik_own = th.get("ik_own") or {}
    # items[].carry (deer_spear2 2026-10-23: the walk's arm swing pushed the upright shaft through the arm and leg):
    # out of the two-hand spans the holding arm is in IK too, its hand held still in front of the hips at
    # carry.offset = [to the hand's side, forward, up] metres from the hips, the item upright in it.
    carry = it.get("carry") or {}
    mw = tgt.matrix_world
    if ik_own:
        # the item in the holding hand's IK target's space, from the rest pose (both captured there)
        K = (mw.inverted() @ it["_rest"]).inverted() @ tgt.data.bones[ik_own["target"]].matrix_local
        half = (gob.matrix_world.translation - ob.matrix_world.translation).length * 0.5 if gob else 0.0
        scl_w = it["_rest"].to_scale()

    # the body's left, frame by frame from the thighs, averaged over +-body_smooth_sec: the thighs swing with each
    # step, and a carry hand and an elbow placed by the raw line wobbled in and out at every step (deer_spear2 walk:
    # the elbow's outward share went -0.56, -0.14, -0.69, -0.28, +0.20 on successive steps)
    _lefts = {}
    for _f in range(f0, f1 + 1):
        sc.frame_set(_f)
        _l = mw @ tgt.pose.bones[N("thigh.L")].head - mw @ tgt.pose.bones[N("thigh.R")].head
        _l.z = 0.0
        _lefts[_f] = _l.normalized() if _l.length > 1e-6 else Vector((1.0, 0.0, 0.0))
    _hw = int(float(it.get("body_smooth_sec", 0.4)) * SRC_FPS)
    left_sm = {}
    for _f in _lefts:
        _s = sum((_lefts[g] for g in range(max(f0, _f - _hw), min(f1, _f + _hw) + 1)), Vector())
        left_sm[_f] = _s.normalized() if _s.length > 1e-6 else _lefts[_f]

    def body():
        """(forward, toward the holding hand's side), horizontal unit vectors from the thighs, smoothed."""
        left = left_sm.get(sc.frame_current) or Vector((1.0, 0.0, 0.0))
        return left.cross(Vector((0.0, 0.0, 1.0))), (-left if own == "R" else left)

    # carry.sway: this share of the motion's own swing of the holding hand (about its mean, in the body's frame) is
    # kept on the carried hand, which otherwise stood dead still against the hips
    sway = float(carry.get("sway", 0.0))
    if sway:
        _rel = {}
        for _f in range(f0, f1 + 1):
            if weight(_f) > 0:
                continue
            sc.frame_set(_f)
            _fw, _out = body()
            _v = mw @ tgt.pose.bones[N(f"hand.{own}")].head - mw @ tgt.pose.bones[N("hips")].head
            _rel[_f] = Vector((_v.dot(_out), _v.dot(_fw), _v.z))
        _mean = sum(_rel.values(), Vector()) / max(1, len(_rel))

    def sway_at():
        if not sway or sc.frame_current not in _rel:
            return Vector()
        fw, out = body()
        dv = (_rel[sc.frame_current] - _mean) * sway
        return out * dv.x + fw * dv.y + Vector((0.0, 0.0, dv.z))

    def aim_dir():
        d = mw @ tgt.pose.bones[N(f"hand.{other}")].head - mw @ tgt.pose.bones[N(f"hand.{own}")].head
        if th.get("aim_bias"):  # m along the facing: steadies the line when the hands come close (the thrust's end)
            d = d + body()[0] * float(th["aim_bias"])
        if th.get("aim") == "forward":
            # a spear: Kimodo's "both hands in front" keeps the hands side by side, which laid the item across
            # the body like a staff (deer_spear 2026-10-23). Aim it the way the body faces, tilted by pitch_deg, and
            # turned in by diag_deg (tip toward the other side, the butt out past the holding hip: the shaft along
            # the middle of the body went through it on the thrust)
            fwd, out = body()
            a = math.radians(float(th.get("diag_deg", 0.0)))
            h = fwd * math.cos(a) - out * math.sin(a)
            p = math.radians(float(th.get("pitch_deg", 0.0)))
            d = h * math.cos(p) + Vector((0.0, 0.0, math.sin(p)))
        return d
    # two_hands.wrist_relax: {"R": forearm bone, "L": forearm bone} (the lower forearm, next to the hand). The hand
    # targets turn about the shaft to the roll closest to the forearm's own (the rest pose's straight wrist). The other
    # hand's copy of the grip empty's rotation (its IK target's COPY_ROTATION) is switched off for that.
    relax = th.get("wrist_relax") or {}
    elbow = th.get("elbow") or {}  # {"R": pole bone, "L": pole bone, "down": m, "out": m}; needs the rig's pole switch on
    rest_off = {}
    for _side, _tb in ((own, ik_own.get("target")), (other, ik.get("target"))):
        if relax.get(_side) and _tb:
            rest_off[_side] = (tgt.data.bones[relax[_side]].matrix_local.to_3x3().inverted()
                               @ tgt.data.bones[_tb].matrix_local.to_3x3()).to_quaternion()
    if relax and ik.get("target"):
        for c in tgt.pose.bones[ik["target"]].constraints:  # the grip is keyed on the target itself (see below)
            if c.type in ("COPY_ROTATION", "COPY_LOCATION"):
                c.influence = 0.0
                c.keyframe_insert("influence", frame=f0)
    # the arm's reach (armature units): upper arm + forearm, all their segments
    arm_len = {s: sum(b.length for b in tgt.data.bones if b.name.startswith((f"DEF-upper_arm.{s}", f"DEF-forearm.{s}"))
                      and b.name.split(".")[1] == s)
               for s in "LR"}

    def roll_score(qh, axis, side):
        """(how far from a straight wrist it stays, the turn about axis) for the hand target qh."""
        if side not in rest_off:
            return 0.0, 0.0
        qn = tgt.pose.bones[relax[side]].matrix.to_3x3().normalized().to_quaternion() @ rest_off[side]
        return min(((Quaternion(axis, r) @ qh).rotation_difference(qn).angle, r)
                   for r in (math.radians(5 * k) for k in range(-36, 36)))

    def best_roll(qh, axis, side):
        """The turn about axis (radians) that brings the hand target qh closest to the forearm's straight wrist."""
        return roll_score(qh, axis, side)[1]

    def search_pole(side, hand_w, score):
        """elbow.search: try the side's IK pole from straight down to +-search deg about the shoulder-hand line (15
        deg steps), key the one with the lowest score() (+ a little for leaving straight down)."""
        mi_ = mw.inverted()
        sh = mw @ tgt.pose.bones[N(f"upper_arm.{side}")].head
        la = (hand_w - sh).normalized()
        down = Vector((0.0, 0.0, -1.0))
        down = (down - la * down.dot(la)).normalized()
        pbp = tgt.pose.bones[elbow[side]]
        best = None
        lim = elbow["search"]
        lim = int(lim.get(side, 90) if isinstance(lim, dict) else lim)  # per side: the holding hand's elbow goes back
        pen = elbow.get("penalty", 0.15)
        pen = float(pen.get(side, 0.15) if isinstance(pen, dict) else pen)
        for deg in range(-lim, lim + 1, 15):
            pw = (sh + hand_w) * 0.5 + (Quaternion(la, math.radians(deg)) @ down) * float(elbow.get("down", 0.6))
            pbp.matrix = Matrix.Translation(mi_ @ pw) @ pbp.matrix.to_3x3().to_4x4()
            bpy.context.view_layer.update()
            s = score() + pen * abs(math.radians(deg))
            if best is None or s < best[0]:
                best = (s, pw)
        pbp.matrix = Matrix.Translation(mi_ @ best[1]) @ pbp.matrix.to_3x3().to_4x4()
        pbp.keyframe_insert("location", frame=f)
        bpy.context.view_layer.update()
    # two_hands.mode "slide" (2026-10-23, user: 武器を中心に動きが作られてるので擦り合わせがおかしい): the body leads,
    # the item follows. In a two-hand span both arms keep the motion's own (FK) pose; only the holding hand's wrist
    # turns so the shaft runs toward where the motion put the other hand (mixed with the facing by aim_mix), and the
    # other hand slides on the shaft: its IK target is the shaft point nearest to the motion's hand (between
    # slide_min and slide_max m from the holding grip), turned about the shaft for the straightest wrist.
    slide = th.get("mode") == "slide"
    if slide:
        # the item's turn relative to the holding hand's FK control, both at the rest pose
        S_rel = {"q": (mw.to_3x3().normalized() @ tgt.data.bones[N(f"hand.{own}")].matrix_local.to_3x3())
                 .to_quaternion().inverted() @ it["_rest"].to_3x3().normalized().to_quaternion()}
        _fk = relax.get(own)
        rest_fk = (tgt.data.bones[_fk].matrix_local.to_3x3().inverted()
                   @ tgt.data.bones[N(f"hand.{own}")].matrix_local.to_3x3()).to_quaternion() if _fk else None

    def carry_pose(qu):
        fwd, out = body()
        hips_w = mw @ tgt.pose.bones[N("hips")].head
        co = carry.get("offset", (0.3, 0.3, 0.0))
        p_c = hips_w + out * co[0] + fwd * co[1] + Vector((0.0, 0.0, co[2])) + sway_at()
        tilt = float(carry.get("tilt_out_deg", 0.0))
        t = Quaternion(fwd, math.radians(abs(tilt)))
        if ((t @ Vector((0.0, 0.0, 1.0))).dot(out) < 0) != (tilt < 0):
            t = t.inverted()
        return p_c, t @ qu

    def slide_frame(f, w, qu):
        mi = mw.inverted()
        m3 = mw.to_3x3().normalized()
        if carry:  # the holding arm leaves the carry (IK) for the motion's own arm (FK) as the grip comes in
            p_c, q_c = carry_pose(qu)
            pbt = tgt.pose.bones[ik_own["target"]]
            pbt.rotation_mode = "QUATERNION"
            pbt.matrix = mi @ Matrix.LocRotScale(p_c, q_c, scl_w) @ K
            pbt.keyframe_insert("location", frame=f)
            pbt.keyframe_insert("rotation_quaternion", frame=f)
        for k, wk in ((ik, w), (ik_own, (1.0 - w) if carry else 0.0)):
            if k:
                pbk = tgt.pose.bones[k["bone"]]
                pbk[k["prop"]] = k["off"] + (k["on"] - k["off"]) * wk
                pbk.keyframe_insert(f'["{k["prop"]}"]', frame=f)
        ob.matrix_basis = it["_basis"]
        bpy.context.view_layer.update()
        # the holding wrist: turn the hand so the shaft points at the other hand (the motion's)
        hb = tgt.pose.bones[N(f"hand.{own}")]
        Hq = (m3 @ hb.matrix.to_3x3().normalized()).to_quaternion()
        origin = ob.matrix_world.translation.copy()
        qf = Hq @ S_rel["q"]
        lk = mw @ tgt.pose.bones[N(f"hand.{other}")].head
        d = (lk - origin).normalized()
        mix = float(th.get("aim_mix", 0.0))
        if mix > 0:
            th_aim, th["aim"] = th.get("aim"), "forward"
            d = (d * (1.0 - mix) + aim_dir().normalized() * mix).normalized()
            th["aim"] = th_aim
        q0 = (qf @ tip).rotation_difference(d) @ qf
        fq = (m3 @ tgt.pose.bones[relax[own]].matrix.to_3x3().normalized()).to_quaternion() @ rest_fk \
            if rest_fk is not None else Hq
        Sinv = S_rel["q"].inverted()
        Hw = min(((Quaternion(d, math.radians(5 * k5)) @ q0) @ Sinv for k5 in range(-36, 36)),
                 key=lambda h: h.rotation_difference(fq).angle)
        Hw = Hq.slerp(Hw, w)
        hb.rotation_mode = "QUATERNION"
        hb.matrix = Matrix.Translation(hb.matrix.translation) @ (m3.inverted() @ Hw.to_matrix()).to_4x4()
        hb.keyframe_insert("rotation_quaternion", frame=f)
        bpy.context.view_layer.update()
        # the other hand slides on the shaft
        if gob and ik.get("target"):
            spear_w = ob.matrix_world
            origin = spear_w.translation.copy()
            ax = (spear_w.to_3x3().normalized() @ tip).normalized()
            tt = min(max((lk - origin).dot(ax), float(th.get("slide_min", 0.3))), float(th.get("slide_max", 1.0)))
            G = gob.matrix_world.copy()
            G.translation = G.translation + ax * (tt - (G.translation - origin).dot(ax))
            Ga = mi @ G
            Gn = Matrix.LocRotScale(Ga.translation, Ga.to_3x3().normalized().to_quaternion(), None)
            axis_a = (mi.to_3x3() @ ax).normalized()
            piv = mi @ (origin + ax * tt)
            sh_a = tgt.pose.bones[N(f"upper_arm.{other}")].head.copy()

            def grip_at(r):
                return Matrix.Translation(piv) @ Matrix.Rotation(r, 4, axis_a) @ Matrix.Translation(-piv) @ Gn

            def score_grip():
                qn = tgt.pose.bones[relax[other]].matrix.to_3x3().normalized().to_quaternion() @ rest_off[other]
                return min((grip_at(math.radians(5 * k5)).to_quaternion().rotation_difference(qn).angle
                            + 3.0 * max(0.0, (grip_at(math.radians(5 * k5)).translation - sh_a).length
                                        - arm_len[other] * 0.98), math.radians(5 * k5)) for k5 in range(-36, 36))
            if elbow.get(other) and elbow.get("search"):
                search_pole(other, mw @ Gn.translation, lambda: score_grip()[0])
            pbo = tgt.pose.bones[ik["target"]]
            pbo.rotation_mode = "QUATERNION"
            pbo.matrix = grip_at(score_grip()[1])
            pbo.keyframe_insert("location", frame=f)
            pbo.keyframe_insert("rotation_quaternion", frame=f)
        ob.matrix_basis = it["_basis"]
        ob.keyframe_insert("location", frame=f)
        ob.keyframe_insert("rotation_quaternion", frame=f)
    n2 = 0
    for f in range(f0, f1 + 1):
        sc.frame_set(f)
        w = weight(f)
        hd = (tgt.pose.bones[N("hips")].matrix.to_3x3() @ hips_rest.inverted()).to_euler()
        qu = (Matrix.Rotation(hd.z, 3, "Z") @ R0).to_quaternion()  # upright, turned with the hips
        if slide and w > 0:
            slide_frame(f, w, qu)
            n2 += 1
            continue
        # two_hands.rear_slide (item units along tip_axis): in the two-hand spans the item slides forward in the
        # holding hand, so that hand holds it near the butt and the thrust reaches far (user: 軸の手を柄に寄せて大きく突く)
        rs = float(th.get("rear_slide", 0.0)) * w
        basis_f = it["_basis"] @ Matrix.Translation(tip * rs) if rs else it["_basis"]
        if ik_own and (w > 0 or carry):
            fwd, out = body()
            hips_w = mw @ tgt.pose.bones[N("hips")].head
            co = carry.get("offset", (0.3, 0.3, 0.0))
            p_carry = hips_w + out * co[0] + fwd * co[1] + Vector((0.0, 0.0, co[2])) + sway_at()
            # carry.tilt_out_deg: the tip leans out past the shoulder (negative: in, so the butt clears the leg)
            tilt = float(carry.get("tilt_out_deg", 0.0))
            t = Quaternion(fwd, math.radians(abs(tilt)))
            if ((t @ Vector((0.0, 0.0, 1.0))).dot(out) < 0) != (tilt < 0):
                t = t.inverted()
            q_carry = t @ qu
            p, qw = p_carry, q_carry
            if w > 0:
                d = aim_dir().normalized()
                mid = (mw @ tgt.pose.bones[N(f"hand.{other}")].head + mw @ tgt.pose.bones[N(f"hand.{own}")].head) * 0.5
                Ru = qu.to_matrix()
                q_aim = ((Ru @ tip).rotation_difference(d).to_matrix() @ Ru).to_quaternion()
                # the item's origin at the holding grip, moved out by side (m). forward_min / up_min: the hands'
                # middle at least this far in front of / above the hips (deer_spear2: at the motion's own height the
                # shaft went through the thigh, higher up through the belly; a thrust that reaches further keeps its
                # own reach, a fixed push on top of it took the other hand off the grip)
                hp = mw @ tgt.pose.bones[N("hips")].head
                ahead = (mid - hp).dot(fwd)
                ahead2 = min(max(ahead, float(th.get("forward_min", -1e9))), float(th.get("forward_max", 1e9)))
                mid = mid + fwd * (ahead2 - ahead)  # forward_max: no further than the other arm reaches the grip
                mid.z += max(0.0, float(th.get("up_min", -1e9)) - (mid.z - hp.z))  # likewise above the hips
                p_aim = mid - d * half + out * float(th.get("side", 0.0))
                if th.get("front_slide"):  # the holding grip where the motion put that hand (the other one slides)
                    p_aim = mw @ tgt.pose.bones[N(f"hand.{own}")].head + out * float(th.get("side", 0.0))
                p, qw = (p_carry.lerp(p_aim, w), q_carry.slerp(q_aim, w)) if carry else (p_aim, q_aim)
            pbt = tgt.pose.bones[ik_own["target"]]
            pbt.rotation_mode = "QUATERNION"
            pbt.matrix = mw.inverted() @ Matrix.LocRotScale(p, qw, scl_w) @ K
            pbt.keyframe_insert("location", frame=f)
            pbt.keyframe_insert("rotation_quaternion", frame=f)
            n2 += 1
        for k, wk in ((ik, w), (ik_own, 1.0 if carry else w)):
            if k:
                pbk = tgt.pose.bones[k["bone"]]
                pbk[k["prop"]] = k["off"] + (k["on"] - k["off"]) * wk
                pbk.keyframe_insert(f'["{k["prop"]}"]', frame=f)
        if elbow and ik_own and (w > 0 or carry):
            # two_hands.elbow: the IK pole of each arm below the shoulder-hand line (down m) and a little out (out m),
            # so the elbows hang under the shaft and the forearms come up to it, as in a spear stance; left to the
            # rig's own pole-less IK the elbows stuck out sideways, the forearms ran along the shaft and only a bent
            # wrist could close the fist round it (user, 2026-10-23: 肩の前後と肘の角度で槍を支える)
            bpy.context.view_layer.update()
            mi = mw.inverted()
            fwd_, out_ = body()
            for side_, hand_w, on in ((own, mw @ pbt.matrix.translation, True),
                                      (other, gob.matrix_world.translation.copy() if gob else None, w > 0)):
                if not on or hand_w is None or not elbow.get(side_):
                    continue
                sh = mw @ tgt.pose.bones[N(f"upper_arm.{side_}")].head
                pw = (sh + hand_w) * 0.5 + Vector((0.0, 0.0, -float(elbow.get("down", 0.6)))) \
                    + (out_ if side_ == own else -out_) * float(elbow.get("out", 0.15))
                if side_ == own and w == 0 and carry.get("elbow"):
                    # carrying: the elbow hangs down, a little back and out ([out, forward, down] m from the
                    # shoulder-hand middle), not tucked into the side
                    ce = carry["elbow"]
                    pw = (sh + hand_w) * 0.5 + out_ * float(ce[0]) + fwd_ * float(ce[1]) - Vector((0.0, 0.0, float(ce[2])))
                pbp = tgt.pose.bones[elbow[side_]]
                pbp.matrix = Matrix.Translation(mi @ pw) @ pbp.matrix.to_3x3().to_4x4()
                pbp.keyframe_insert("location", frame=f)
        if relax and ik_own and w > 0:  # in the carry the turn moved the hand in against the arm (walk: 18 -> 85 points)
            # the hands turn about the shaft to where the wrist is least twisted (a round shaft looks the same at
            # any roll). Before, the holding hand took the item's roll and the other hand copied the grip empty's
            # turn, and the wrists spun up to 125 deg as the aim changed (deer_spear2 2026-10-23, 「ぐりんぐりん」).
            bpy.context.view_layer.update()
            mi = mw.inverted()
            axis = (mi.to_3x3() @ (qw @ tip)).normalized()  # the shaft, armature space
            pivot = mi @ p
            A = pbt.matrix.copy()
            qA = A.to_3x3().normalized().to_quaternion()
            if elbow.get(own) and elbow.get("search"):  # the holding arm's elbow, as for the other arm below
                search_pole(own, mw @ A.translation, lambda: roll_score(qA, axis, own)[0])
            r = best_roll(qA, axis, own) * w  # fades in with the grip
            pbt.matrix = Matrix.Translation(pivot) @ Matrix.Rotation(r, 4, axis) @ Matrix.Translation(-pivot) @ A
            pbt.keyframe_insert("location", frame=f)
            pbt.keyframe_insert("rotation_quaternion", frame=f)
            if w > 0 and ik.get("target"):
                ob.matrix_basis = basis_f  # the item as it will be keyed (slid forward in the hand)
                bpy.context.view_layer.update()
                pbo = tgt.pose.bones[ik["target"]]
                pbo.rotation_mode = "QUATERNION"
                # the other hand's whole grip (wrist place and turn, from the grip empty) turns about the shaft; the
                # wrist sits beside the shaft, so it moves round it with the turn and the arm's reach is scored too
                G = mi @ gob.matrix_world
                if th.get("front_slide"):
                    # the shaft runs through the other hand: the grip moves along the shaft to the point nearest
                    # where the motion put that hand (slide_min..slide_max m in front of the holding grip)
                    ax_w = (qw @ tip).normalized()
                    lk = mw @ tgt.pose.bones[N(f"hand.{other}")].head
                    t_near = min(max((lk - p).dot(ax_w), float(th.get("slide_min", 0.3))), float(th.get("slide_max", 1.2)))
                    shift = t_near - (gob.matrix_world.translation - p).dot(ax_w)
                    G = Matrix.Translation(mi.to_3x3() @ (ax_w * shift)) @ G
                    pivot = mi @ (p + ax_w * t_near)
                Gn = Matrix.LocRotScale(G.translation, G.to_3x3().normalized().to_quaternion(), None)
                sh_a = tgt.pose.bones[N(f"upper_arm.{other}")].head.copy()

                def grip_at(r):
                    return Matrix.Translation(pivot) @ Matrix.Rotation(r, 4, axis) @ Matrix.Translation(-pivot) @ Gn

                def score_grip():
                    """(score, roll): the straightest wrist, the arm's shortfall (armature units) weighed in."""
                    qn = tgt.pose.bones[relax[other]].matrix.to_3x3().normalized().to_quaternion() @ rest_off[other]
                    out_s = None
                    for k5 in range(-36, 36):
                        r = math.radians(5 * k5)
                        M = grip_at(r)
                        s = M.to_quaternion().rotation_difference(qn).angle \
                            + 3.0 * max(0.0, (M.translation - sh_a).length - arm_len[other] * 0.98)
                        if out_s is None or s < out_s[0]:
                            out_s = (s, r)
                    return out_s
                if elbow.get(other) and elbow.get("search"):
                    # the elbow too: the forearm's own roll comes from where the elbow points, and no turn of the
                    # fist about the shaft can undo it (a straight-down elbow left 65 deg of twist)
                    search_pole(other, gob.matrix_world.translation.copy(), lambda: score_grip()[0])
                pbo.matrix = grip_at(score_grip()[1])
                pbo.keyframe_insert("location", frame=f)
                pbo.keyframe_insert("rotation_quaternion", frame=f)
        ob.matrix_basis = basis_f  # where the hand alone puts it (slid forward in two-hand spans)
        bpy.context.view_layer.update()
        loc, qf, scl = ob.matrix_world.decompose()
        q = qu.slerp(qf, follow)
        if ik_own:
            q = qf if carry else q.slerp(qf, w)  # the hand carries it to where it was placed
        elif w > 0:
            d = aim_dir()
            if d.length > 1e-4:
                R = q.to_matrix()
                q = q.slerp(((R @ g_dir).rotation_difference(d.normalized()).to_matrix() @ R).to_quaternion(), w)
                n2 += 1
        ob.matrix_world = Matrix.LocRotScale(loc, q, scl)
        ob.keyframe_insert("location", frame=f)
        ob.keyframe_insert("rotation_quaternion", frame=f)
    print("ITEM", it["object"], "follow", follow, "two_hands spans", spans, "frames", n2)
if MATRIX:  # camera_rules.find_bones reads it (the names it would guess on a Rigify rig are widget or pole bones)
    tgt["anim_bones"] = json.dumps({k: N(k) for k in ("hips", "head", "thigh.L", "thigh.R")})
    # style_rules (anime, on twos) leaves these smooth: where the body is (the hips' travel) and the held item's hand
    # target. On twos they stepped while the following camera glided, so the walk shook on screen (deer_spear2).
    _smooth = [f'pose.bones["{N("hips")}"].location']
    for _it in ITEMS:
        _t = ((_it.get("two_hands") or {}).get("ik_own") or {}).get("target")
        if _t:
            _smooth += [f'pose.bones["{_t}"].location', f'pose.bones["{_t}"].rotation_quaternion']
    tgt["anim_smooth"] = json.dumps(_smooth)
print("BAKED", f1 - f0 + 1)

bpy.data.objects.remove(src, do_unlink=True)
sc.render.fps = 30
sc.frame_start, sc.frame_end = f0, f1
for _name in CHAR.get("hide_in_render", ["base"]):  # stands and the like that are not part of the picture
    base = bpy.data.objects.get(_name)
    if base:
        base.hide_render = base.hide_viewport = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# the fill light hangs on CamFollow: it goes with the character
cf = bpy.data.objects.get("CamFollow")
if cf:
    c = cf.constraints.new("COPY_LOCATION")
    c.target, c.subtarget, c.use_z = tgt, N("hips"), False
if SHOTS or RENDER:
    import camera_rules
    camera_rules.apply(tgt, json.load(open(SHOTS, encoding="utf-8")) if SHOTS else
                       {"shots": [{"start": 0, "shot": "follow", "angle": "front", "height": "eye"}]})
bpy.ops.wm.save_as_mainfile(filepath=OUT, copy=False)
print("SAVED", OUT)

if RENDER:
    import render_quality
    render_quality.render(RENDER, QUALITY)