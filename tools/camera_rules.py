"""Shot rules: a fixed vocabulary, camera placed from the bones of the generated motion.

Called from retarget_kimodo.py after the retarget, before the render:
    import camera_rules
    camera_rules.apply(arm, json.load(open(shots_json)))
shots_json:
    {"shots": [{"start": 0.0, "shot": "wide", "angle": "front", "height": "eye"}, ...],
     "scenery": {...}}
start is in seconds from the clip start; a shot lasts until the next one (the last one until frame_end).
"scenery" (light, color grade, air and their changes) is handed on to scenery_rules.py, where the light
presets live since 2026-10-11; "edit" (time map, fades) to edit_rules.py; "cast" (material states) to cast_rules.py;
"effects" to fx_rules.py; "stage" (the place and its props) to stage_rules.py.

To add a word: add it to shot_vocab.py (the planner's schema reads it from there), then write one
function below and register it in SHOTS. apply() checks the two match.
Nothing here goes through Kimodo or the text encoder.
"""
import json
import math
import os
import re
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cast_rules  # noqa: E402
import edit_rules  # noqa: E402
import face_rules  # noqa: E402
import fx_rules  # noqa: E402
import scenery_rules  # noqa: E402
import stage_rules  # noqa: E402
import style_rules  # noqa: E402
import shot_vocab  # noqa: E402

CAM_NAME = "ShotCam"
LENS = 40.0  # mm on a 36 mm sensor
ANGLE_DEG = {"front": 0.0, "front_left": 40.0, "front_right": -40.0, "back": 180.0}
HEIGHT_DEG = {"eye": 6.0, "low": -12.0, "high": 30.0}
SMOOTH_SEC = 1.0  # moving average for anything the camera follows, so it does not shake with the steps (one walk cycle)
BASE_SEC = 2.0  # the same for the height of the picture: the lowest point of the body jumps with every step and kick

HEAD_RE = re.compile(r"head(?!.*(end|top|nub))", re.I)
HIPS_RES = [re.compile(r, re.I) for r in (r"hips", r"pelvis", r"hip$", r"^root$")]  # in this order: root does not move with the body
LEFT_RE = re.compile(r"(left|\.l$|_l$|^l_|\bl\b)", re.I)
RIGHT_RE = re.compile(r"(right|\.r$|_r$|^r_|\br\b)", re.I)
THIGH_RE = re.compile(r"(upleg|thigh|upperleg|upper_leg|hip)", re.I)


# ---------------------------------------------------------------- sampling the motion

def find_bones(arm):
    named = json.loads(arm.get("anim_bones") or "{}")  # retarget_kimodo.py writes it for a rig with rig.bones
    if named:
        return named.get("head"), named.get("hips"), named.get("thigh.L"), named.get("thigh.R")
    names = [b.name for b in arm.pose.bones]
    head = next((n for n in names if HEAD_RE.search(n)), None)
    hips = next((n for r in HIPS_RES for n in names if r.search(n)), None) or arm.pose.bones[0].name
    lt = next((n for n in names if THIGH_RE.search(n) and LEFT_RE.search(n)), None)
    rt = next((n for n in names if THIGH_RE.search(n) and RIGHT_RE.search(n)), None)
    return head, hips, lt, rt


def sample(arm):
    """Per frame: hips, head, top, ground, facing (horizontal unit vector the character looks along)."""
    sc = bpy.context.scene
    head, hips, lt, rt = find_bones(arm)
    # body size from the skinned meshes only: a held item (torch) raised overhead must not change the framing
    meshes = [o for o in sc.objects if o.type == "MESH" and not o.hide_render
              and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    mw = arm.matrix_world
    out = []
    keep = sc.frame_current
    for f in range(sc.frame_start, sc.frame_end + 1):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        pb = arm.pose.bones
        p_hips = mw @ pb[hips].head
        p_neck = mw @ pb[head].head if head else None
        zs = []
        for o in meshes:
            e = o.evaluated_get(dg)
            zs += [(e.matrix_world @ Vector(c)).z for c in e.bound_box]
        if not zs:
            zs = [(mw @ b.head).z for b in pb] + [(mw @ b.tail).z for b in pb]
        top, ground = max(zs), min(zs)
        if p_neck is None:
            p_neck = Vector((p_hips.x, p_hips.y, top - 0.2 * (top - ground)))
        # face point: a bit below the middle of neck..top, so the closeup keeps the chin and some shoulder
        hl = max(0.05, top - p_neck.z)
        p_head = Vector((p_neck.x, p_neck.y, p_neck.z + 0.4 * hl))
        if lt and rt:
            side = (mw @ pb[lt].head) - (mw @ pb[rt].head)  # toward the character's left
            fwd = side.cross(Vector((0, 0, 1)))
        else:
            fwd = (mw.to_3x3() @ Vector((0, -1, 0)))  # Blender front view convention
        fwd.z = 0
        fwd = fwd.normalized() if fwd.length > 1e-6 else Vector((0, -1, 0))
        out.append({"hips": p_hips.copy(), "head": p_head, "head_len": hl, "top": top, "ground": ground, "fwd": fwd})
    sc.frame_set(keep)
    return out


def smooth(vals, n):
    if n <= 1:
        return [v.copy() for v in vals]
    out = []
    for i in range(len(vals)):
        a, b = max(0, i - n // 2), min(len(vals), i + n // 2 + 1)
        s = Vector((0, 0, 0))
        for v in vals[a:b]:
            s += v
        out.append(s / (b - a))
    return out


def steady(vals, n):
    """Twice the moving average of numbers, held level at both ends."""
    for _ in range(2):
        pad = [vals[0]] * (n // 2) + list(vals) + [vals[-1]] * (n // 2)
        w = 2 * (n // 2) + 1
        vals = [sum(pad[i:i + w]) / w for i in range(len(vals))]
    return vals


# ---------------------------------------------------------------- framing helpers

def vfov(cam):
    r = bpy.context.scene.render
    w, h = r.resolution_x * r.pixel_aspect_x, r.resolution_y * r.pixel_aspect_y
    half_h = math.atan(cam.data.sensor_width / 2 / cam.data.lens)  # sensor_fit AUTO: width is the long side
    return 2 * math.atan(math.tan(half_h) * h / w) if w >= h else 2 * half_h


def view_dir(fwd, angle, height, d_az=0.0, d_el=0.0):
    """Unit vector from the subject toward the camera. d_az / d_el: degrees added by clear_view()."""
    a = math.radians(ANGLE_DEG.get(angle, 0.0) + d_az)
    e = math.radians(HEIGHT_DEG.get(height, HEIGHT_DEG["eye"]) + d_el)
    x, y = fwd.x * math.cos(a) - fwd.y * math.sin(a), fwd.x * math.sin(a) + fwd.y * math.cos(a)
    return Vector((x * math.cos(e), y * math.cos(e), math.sin(e))).normalized()


def dist_for(cam, visible_h):
    return visible_h / 2 / math.tan(vfov(cam) / 2)


def mean(vals):
    s = Vector((0, 0, 0))
    for v in vals:
        s += v
    return s / len(vals)


FLOOR = None  # (height of the stage's floor, how high the camera stays above it), set by apply


def lift(p, ground):
    """The camera above the floor. The floor counts, not only the soles: at a landing the soles dip under it, and a
    low camera went into the sand with them (海底 2026-12-25). The margin clears the low swells of the ground."""
    z = ground + 0.15
    if FLOOR is not None:
        z = max(z, FLOOR[0] + FLOOR[1])
    return Vector((p.x, p.y, max(p.z, z)))


def unblock(p, t, ground, skip):
    """Keep the camera above the floor and in front of walls: if something (not the character)
    is between the subject and the camera, move the camera to just in front of it."""
    p = lift(p, ground)
    loc = first_hit(t, p, skip)
    if loc is None:
        return p
    return t + (p - t).normalized() * max(0.05, (loc - t).length - 0.2)


NOW = None  # the frame the sight lines are tested for (set by apply / hidden); None: every object counts


def unseen(ob):
    """True when a stage object does not show at frame NOW. Each scene's set is built in the same world and only
    shown during its scene (stage_rules.py); the sets of the other scenes must not stand in the camera's way
    (機能紹介4 2026-10-11: at the end of the forest the next scene's room wall pushed the camera onto the character)."""
    if NOW is None:
        return False
    if "rule_show" in ob:
        a, b = ob["rule_show"]
        return not a <= NOW <= b
    return any(a <= NOW < b for a, b in ob.get("rule_hide", []))


def first_hit(a, b, skip):
    """Where the straight line from a to b first meets something that is not the character (None: nothing)."""
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    o, d = a.copy(), b - a
    left = d.length
    if left < 1e-4:
        return None
    d.normalize()
    for _ in range(64):  # step through the character's own meshes (many small parts, each with a front and a back)
        hit, loc, _n, _i, ob, _m = sc.ray_cast(dg, o, d, distance=left)
        if not hit:
            return None
        if ob is not None and (ob.name in skip or unseen(ob)):
            step = (loc - o).length + 0.01
            o, left = loc + d * 0.01, left - step
            if left <= 0:
                return None
            continue
        return loc
    return None


# What a shot has to show (heights as a share of the body height above the ground; "head" is the face point).
# follow / wide / pan / dolly_in show the whole body, so the feet and knees count too.
SHOT_FIRST = 0  # the scene frame of the first frame of the shot being placed (for unseen())
MUST_SEE = {"closeup": ("head",), "medium": (0.5, "head")}
MUST_SEE_FULL = (0.06, 0.3, 0.5, "head")
CLEAR_EL = (0, 6, 12, 18, 24)  # degrees the camera may rise
CLEAR_AZ = (0, 10, 20, 30, 40)  # degrees it may swing (toward the front for front_left / front_right)
MAX_EL = 36.0


def hidden(shot, frames, s, skip, step):
    """How many of the points the shot has to show are behind something, over every step-th frame."""
    global NOW
    n = 0
    H = _height(s)
    # a prop is meant to be seen with the character: one standing low in front of it (a chest) is not "in the way"
    # (機能紹介4: the camera climbed and turned until the chest was out of the picture). Sets still count.
    skip = skip | {o.name for o in bpy.data.objects if o.name.startswith(scenery_rules.PREFIX + "Stage_prop")}
    for j in range(0, len(frames), step):
        NOW = SHOT_FIRST + j
        p, x = lift(frames[j][0], s[j]["base"]), s[j]
        # the floor under the character: the soles can sit below it (たいまつ探検家: 5 units), and a point under
        # the floor is hidden from everywhere
        floor = first_hit(x["hips"], x["hips"] - Vector((0, 0, 2 * H)), skip)
        low = (floor.z if floor is not None else x["ground"]) + 0.03 * H
        for k in MUST_SEE.get(shot, MUST_SEE_FULL):
            pt = x["head"] if k == "head" else Vector((x["hips"].x, x["hips"].y, max(low, x["ground"] + k * H)))
            if first_hit(pt, p, skip) is not None:
                n += 1
    return n


def clear_view(shot, angle, height, make, s, skip, step):
    """The camera direction for one shot: the words as given when nothing stands between the camera and the
    body; otherwise the smallest rise / swing that shows it all (s2v_judge4: from front_left a rock in the
    foreground hid the character from the waist down for 9 s; the old check only looked along the line to the
    middle of the body, which passed over the rock). make(d_az, d_el) -> the shot's frames.
    Returns (frames, d_az, d_el, hidden points left)."""
    base_a = ANGLE_DEG.get(angle, 0.0)
    signs = (-1,) if base_a > 0 and base_a < 180 else (1,) if base_a < 0 else (1, -1)
    cands = sorted({(abs(az) / 10 + el / 6 * 0.9, sg * az, el) for az in CLEAR_AZ for sg in signs for el in CLEAR_EL
                    if abs(az) <= abs(base_a) or base_a in (0.0, 180.0)
                    if HEIGHT_DEG.get(height, 6.0) + el <= MAX_EL})
    best = None
    for _cost, d_az, d_el in cands:
        frames = make(d_az, d_el)
        n = hidden(shot, frames, s, skip, step)
        if best is None or n < best[3]:
            best = (frames, d_az, d_el, n)
        if n == 0:
            break
    return best


# ---------------------------------------------------------------- shot rules
# Each rule gets the samples of its frames (s), the smoothed hips of those frames (sm) and the unit vector
# from the subject toward the camera (v, from the angle / height words, see clear_view), and returns a list
# of (camera position, look-at point), one per frame of the shot.

def _height(s):
    return max(x["top"] - x["ground"] for x in s)


def _facing(s):
    n = max(1, min(len(s), int(0.5 * bpy.context.scene.render.fps)))
    f = mean([x["fwd"] for x in s[:n]])
    f.z = 0
    return f.normalized() if f.length > 1e-6 else Vector((0, -1, 0))


def shot_follow(cam, s, sm, v):
    """追従：全身。カメラは向きを固定したまま、なめらかにした腰の位置について動く。"""
    H = _height(s)
    d = v * dist_for(cam, 1.35 * H)
    out = []
    for x, c in zip(s, sm):
        t = Vector((c.x, c.y, x["base"] + 0.5 * H))
        out.append((t + d, t))
    return out


def shot_wide(cam, s, sm, v):
    """引き：静止カメラ。ショット中に動く範囲ごと全身が入る。"""
    H = _height(s)
    right = Vector((0, 0, 1)).cross(v).normalized()
    xs = [c.dot(right) for c in sm]
    span = max(xs) - min(xs)
    r = bpy.context.scene.render
    aspect = r.resolution_x / r.resolution_y
    need = max(2.0 * H, (span + H) / aspect * 1.2)
    c = mean(sm)
    t = Vector((c.x, c.y, min(x["ground"] for x in s) + 0.5 * H))
    p = t + v * dist_for(cam, need)
    return [(p, t)] * len(s)


def shot_medium(cam, s, sm, v):
    """腰から上：向きを固定し、腰について動く。"""
    H = _height(s)
    d = v * dist_for(cam, 0.85 * H)
    out = []
    for x, c in zip(s, sm):
        t = Vector((c.x, c.y, x["base"] + 0.62 * H))  # 0.2H..1.05H: a big head keeps its hat in frame
        out.append((t + d, t))
    return out


def shot_closeup(cam, s, sm, v, head_sm=None):
    """寄り：顔。頭について動く。頭の大きさ（首から頭頂）の約2.2倍が画面の縦に入る。"""
    hl = max(x["head_len"] for x in s)
    d = v * dist_for(cam, 2.2 * hl)
    return [(h + d, h.copy()) for h in head_sm]


def shot_pan(cam, s, sm, v):
    """パン：カメラの位置は動かさず、向きだけで腰を追う。"""
    H = _height(s)
    t0 = Vector((sm[0].x, sm[0].y, s[0]["base"] + 0.5 * H))
    p = t0 + v * dist_for(cam, 1.7 * H)
    return [(p, Vector((c.x, c.y, x["base"] + 0.5 * H))) for x, c in zip(s, sm)]


def shot_dolly_in(cam, s, sm, v):
    """寄っていく：全身から腰上まで、ゆっくり近づく。注視点は腰と頭の間。"""
    H = _height(s)
    d0, d1 = dist_for(cam, 1.4 * H), dist_for(cam, 0.75 * H)
    out, n = [], max(1, len(s) - 1)
    for i, (x, c) in enumerate(zip(s, sm)):
        k = i / n
        k = k * k * (3 - 2 * k)  # ease in and out
        z = x["base"] + (0.5 + 0.18 * k) * H
        t = Vector((c.x, c.y, z))
        out.append((t + v * (d0 + (d1 - d0) * k), t))
    return out


SHOTS = {"follow": shot_follow, "wide": shot_wide, "medium": shot_medium, "closeup": shot_closeup,
         "pan": shot_pan, "dolly_in": shot_dolly_in}


# ---------------------------------------------------------------- entry point

def normalize(spec):
    """Unknown or missing words fall back to the defaults, so a bad plan never stops the render."""
    shots = spec.get("shots") or [{"start": 0.0}]
    out = []
    for s in sorted(shots, key=lambda x: float(x.get("start", 0))):
        n = {"start": max(0.0, float(s.get("start", 0))),
             "shot": s.get("shot") if s.get("shot") in SHOTS else "follow",
             "angle": s.get("angle") if s.get("angle") in ANGLE_DEG else "front",
             "height": s.get("height") if s.get("height") in HEIGHT_DEG else "eye"}
        if out and all(out[-1][k] == n[k] for k in ("shot", "angle", "height")):
            continue  # same shot continues: no cut
        out.append(n)
    out[0]["start"] = 0.0
    # A new place, or a cut in the light, starts a new shot even when the camera words stay the same: the camera's
    # way round what stands in its sight is worked out once per shot, and one shot over many scenes took the worst
    # scene's answer for all of them (機能紹介4 2026-10-11: 110 s filmed from 24 degrees up because of one room).
    cuts = [float(x.get("start", 0)) for x in (spec.get("stage") or {}).get("sets") or []]
    cuts += [float(c.get("start", 0)) for c in (spec.get("scenery") or {}).get("change") or []
             if not float(c.get("sec", 0)) and "light" in c]
    for t in sorted(set(cuts)):
        if t <= 0 or any(abs(x["start"] - t) < 1e-3 for x in out):
            continue
        prev = [x for x in out if x["start"] < t][-1]
        out.append({**prev, "start": t})
        out.sort(key=lambda x: x["start"])
    return out


def floor_under(s, skip):
    """(object, point) of whatever lies under the character at the first frame; (None, None) when nothing does."""
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    o, left = s[0]["hips"].copy(), 3 * _height(s)
    for _ in range(64):
        hit, loc, _n, _i, ob, _m = sc.ray_cast(dg, o, Vector((0, 0, -1)), distance=left)
        if not hit:
            break
        if ob is not None and ob.name in skip:
            left -= (o - loc).length + 0.01
            o = loc - Vector((0, 0, 0.01))
            continue
        return ob, loc.copy()
    return None, None


def extend_floor(s, skip):
    """A floor that is one flat quad is made as wide as the walk needs: in a long clip the character walked off
    the edge of the ground into the dark (機能紹介 2026-10-11, one 126 s clip; the ground is 500 units square).
    The floor is whatever lies under the character at the first frame. Returns a log note, or ""."""
    H = _height(s)
    floor = floor_under(s, skip)[0]
    if floor is None or floor.type != "MESH" or len(floor.data.vertices) != 4:
        return ""
    mw = floor.matrix_world
    vs = [mw @ v.co for v in floor.data.vertices]
    lo = Vector((min(v.x for v in vs), min(v.y for v in vs)))
    hi = Vector((max(v.x for v in vs), max(v.y for v in vs)))
    m = 15 * H  # the camera and the horizon need floor around the path too
    need_lo = Vector((min(x["hips"].x for x in s) - m, min(x["hips"].y for x in s) - m))
    need_hi = Vector((max(x["hips"].x for x in s) + m, max(x["hips"].y for x in s) + m))
    if need_lo.x >= lo.x and need_lo.y >= lo.y and need_hi.x <= hi.x and need_hi.y <= hi.y:
        return ""
    new_lo = Vector((min(lo.x, need_lo.x), min(lo.y, need_lo.y)))
    new_hi = Vector((max(hi.x, need_hi.x), max(hi.y, need_hi.y)))
    cx, cy, inv = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2, mw.inverted()
    for v, w in zip(floor.data.vertices, vs):
        v.co = inv @ Vector((new_lo.x if w.x < cx else new_hi.x, new_lo.y if w.y < cy else new_hi.y, w.z))
    floor.data.update()
    return f"floor {floor.name} widened to {new_hi.x - new_lo.x:.0f} x {new_hi.y - new_lo.y:.0f}"


USE_HOLD = 1.5  # seconds the camera stays on a used prop after its change is over
USE_EASE = 0.6  # seconds the camera takes to make room and to come back
USE_SWING = stage_rules.USE_SWING  # degrees the camera goes round to the side while the prop changes


HIT_SWING = 15.0  # degrees for a spell's impact: it lands away from the character, not in front of the lens
HIT_MARGIN = 1.12  # the impact's box and the body keep inside about 5%..95% of the picture


def _weight(f, f0, f1, fps):
    e = max(1.0, USE_EASE * fps)
    w = min(1.0, (f - (f0 - e)) / e, ((f1 + e) - f) / e)
    return w * w * (3 - 2 * w) if w > 0 else 0.0


def show_hit(cam, p, t, ground, H, hits_now):
    """The camera for a spell coming down: from the cast to the end of the blast both the character (feet to
    head) and the whole blast (fx_rules.reach: its width and height round the point on the floor) are in the
    picture. Looks at the middle of all of them and steps back as far as they need, never closer than before
    (impact_test 2026-10-21: the prop rule looked at the point only from the hit on, and stepped back at most
    1.45x; the ball flew off the left edge and the fireball stood half out of the picture). hits_now: [(w, point,
    side, up)]; the weight w of the strongest one eases the move in and out."""
    w = max(h[0] for h in hits_now)
    a = math.radians(HIT_SWING * w)
    d = p - t
    d = Vector((d.x * math.cos(a) - d.y * math.sin(a), d.x * math.sin(a) + d.y * math.cos(a), d.z))
    dv = d.normalized()
    right = Vector((0, 0, 1)).cross(dv).normalized()
    up = dv.cross(right).normalized()
    pts = [Vector((t.x, t.y, ground)) + right * s * 0.3 * H + Vector((0, 0, z * H)) for s in (-1, 1) for z in (0, 1.05)]
    flat = Vector((dv.x, dv.y, 0)).normalized()  # the blast is as deep as it is wide: its near side sits lower
    for _w, pos, side, high in hits_now:
        pts += [pos + right * s * side + Vector((0, 0, z * high)) for s in (-1, 1) for z in (0, 1)]
        pts += [pos + flat * s * side for s in (-1, 1)]
    xs, ys = [q.dot(right) for q in pts], [q.dot(up) for q in pts]
    zs = [q.dot(dv) for q in pts]
    c = right * (min(xs) + max(xs)) / 2 + up * (min(ys) + max(ys)) / 2 + dv * (min(zs) + max(zs)) / 2
    r = bpy.context.scene.render
    tv = math.tan(vfov(cam) / 2) / HIT_MARGIN
    th = tv * r.resolution_x * r.pixel_aspect_x / (r.resolution_y * r.pixel_aspect_y)
    need = max((q - c).dot(dv) + max(abs((q - c).dot(right)) / th, abs((q - c).dot(up)) / tv) for q in pts)
    dist = d.length + (max(d.length, need) - d.length) * w
    t2 = t + (c - t) * w
    return t2 + dv * dist, t2


LIDDED = ("chest",)  # props that stand up like a wall in front of the character once used
BY_PROP = 3.0  # body heights: nearer than this the character is by the prop


def _by_prop(x, pos, path, f_use, f_end, first, fps, H):
    """The frames round a use in which the prop is there and the character is by it: (start, end, (first and last
    frame the view may touch)). The prop comes and goes with its scene, so the view must not ease into the next one."""
    lo = first + int(round(float(x.get("from", 0)) * fps))
    hi = first + (int(round(float(x["to"]) * fps)) if x.get("to") is not None else len(path)) - 1

    def near(f):
        q = path[min(len(path) - 1, max(0, f - first))]
        return math.hypot(q.x - pos.x, q.y - pos.y) < BY_PROP * H
    a, b = f_use, min(hi, f_end)
    while a > lo and near(a - 1):
        a -= 1
    while b < hi and near(b + 1):
        b += 1
    return a, b, (lo, hi)


def show_use(p, t, f, uses, fps, H, cam=None, ground=None):
    """While a prop changes (a chest opens), the camera looks at the point between the character and the prop
    and steps back, so both are in the picture (機能紹介4 2026-10-11: the chest opened below the edge of the
    frame). Eased in and out; nothing changes outside those moments. A use with a reach (side, up) is a spell
    coming down: show_hit, with every such use of that moment together (an impact and its shatter)."""
    hits_now = [(w, pos, *reach) for f0, f1, pos, reach in uses if reach
                for w in (_weight(f, f0, f1, fps),) if w > 0]
    if hits_now and cam is not None:
        return show_hit(cam, p, t, t.z - 0.5 * H if ground is None else ground, H, hits_now)
    for f0, f1, pos, reach in uses:
        if reach:
            continue
        w = _weight(f, f0, f1, fps)
        if w <= 0:
            continue
        mid = (t + Vector((pos.x, pos.y, pos.z + 0.3 * H))) / 2
        t2 = t + (mid - t) * w
        far = 1.0 + 0.45 * w * min(1.0, (pos - t).length / (1.5 * H))
        # and round to the side: a prop in front of the character stands between it and a front camera, and what
        # it does faces the character (the chest's lid came up like a wall in front of the lens)
        a = math.radians(USE_SWING * w)
        d = (p - t) * far
        d = Vector((d.x * math.cos(a) - d.y * math.sin(a), d.x * math.sin(a) + d.y * math.cos(a), d.z))
        return t2 + d, t2
    return p, t


def belongs_to(o, arm):
    """The character itself: skinned to the rig, or parented under it (held items, flames)."""
    if any(m.type == "ARMATURE" and m.object == arm for m in getattr(o, "modifiers", [])):
        return True
    p = o.parent
    while p is not None:
        if p == arm:
            return True
        p = p.parent
    return False


def apply(arm, spec):
    assert set(SHOTS) == set(shot_vocab.SHOTS), "shot_vocab.py and the rules differ"
    assert set(ANGLE_DEG) == set(shot_vocab.ANGLES) and set(HEIGHT_DEG) == set(shot_vocab.HEIGHTS)
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    shots = normalize(spec)
    scenery_rules.reset()  # a re-shoot: the last pass's box of air must not stand in the camera's sight lines
    edit_rules.reset(arm)
    cast_rules.reset(arm)
    style_rules.reset(arm)  # after cast: its group sits on the toon's output
    stage_rules.reset()
    face_rules.reset(spec)
    timed = edit_rules.apply_time(arm, spec)  # freeze / slow first: the camera films the re-timed motion
    s = sample(arm)
    n_sm = max(1, int(SMOOTH_SEC * fps))
    hips_sm = smooth([x["hips"] for x in s], n_sm)
    head_sm = smooth([x["head"] for x in s], n_sm)

    cam = bpy.data.objects.get(CAM_NAME)
    if cam is None:
        cam = bpy.data.objects.new(CAM_NAME, bpy.data.cameras.new(CAM_NAME))
        sc.collection.objects.link(cam)
    cam.data.lens = LENS
    cam.data.sensor_fit = "AUTO"
    cam.data.clip_start = 0.05
    cam.animation_data_clear()
    cam.constraints.clear()
    cam.rotation_mode = "QUATERNION"
    sc.camera = cam

    skip = {o.name for o in sc.objects if belongs_to(o, arm)} | {cam.name}
    grown = extend_floor(s, skip)
    # the stage before the camera: the camera then keeps out of its rocks and walls
    own_stage = [o for o in sc.objects if o.type == "MESH" and o.name not in skip and not o.hide_render
                 and not o.name.startswith(scenery_rules.PREFIX)]
    floor = floor_under(s, skip)
    staged = stage_rules.apply(spec, s, hips_sm, (floor[0], floor[1].z if floor[1] is not None else s[0]["ground"]),
                               _height(s), own_stage)
    bpy.context.view_layer.update()
    total = len(s)
    starts = [min(total - 1, int(round(x["start"] * fps))) for x in shots] + [total]
    H_all = _height(s)
    global FLOOR
    FLOOR = (floor[1].z, 0.1 * H_all) if floor[1] is not None else None
    skip_props = skip | {o.name for o in bpy.data.objects if o.name.startswith(stage_rules.PREFIX + "prop")}
    # props that are used, and where they stand: the camera makes room for them while they change
    uses, stays = [], []
    for i, x in enumerate((spec.get("stage") or {}).get("props") or []):
        root = bpy.data.objects.get(f"{stage_rules.PREFIX}prop{i:02d}_{x.get('kind')}")
        if root is not None and x.get("use") is not None and x.get("show") != "stay":
            f_use = sc.frame_start + int(round(float(x["use"]) * fps))
            f_end = f_use + int(round((float(x.get("sec") or 1.0) + USE_HOLD) * fps))
            stay = (0, float("inf"))
            if x["kind"] in LIDDED and x.get("where", "front") == "front":
                # its lid stays up: as long as the character is by it, the camera stays at the side
                # (海底 2026-12-25: back in front, the open lid hid the character through the next sentence)
                f_use, f_end, stay = _by_prop(x, root.location, hips_sm, f_use, f_end, sc.frame_start, fps, H_all)
            uses.append((f_use, f_end, root.location.copy(), None))
            stays.append(stay)
    H0 = _height(s[: max(1, int(fps))])

    def at(frame):  # where the character is at a frame, for effects
        i = min(total - 1, max(0, frame - sc.frame_start))
        return {"c": hips_sm[i], "ground": s[i]["ground"], "H": H0, "fwd": s[i]["fwd"], "arm": arm,
                "floor": floor[1].z if floor[1] is not None else s[i]["ground"]}
    # where a spell comes down (impact, shatter): the camera keeps it and the character in the picture from the
    # cast (e["_from"]) until half a second after the blast
    for e, f0, f1, pt in fx_rules.hits(spec, at, fps):
        uses.append((e.get("_from", f0), f1 + int(round(0.5 * fps)), pt, fx_rules.reach(e, H0)))
        stays.append((0, float("inf")))
    log = []
    for i, sh in enumerate(shots):
        a, b = starts[i], starts[i + 1]
        if b <= a:
            continue
        rule = SHOTS[sh["shot"]]
        # the camera's own floor line: per shot, so a cut stays a cut, and without the kicks (海底 2026-12-25: a swimmer's
        # feet moved the whole picture up and down three times a second)
        for x, z in zip(s[a:b], steady([x["ground"] for x in s[a:b]], max(1, int(BASE_SEC * fps)))):
            x["base"] = z
        global SHOT_FIRST, NOW
        SHOT_FIRST = sc.frame_start + a
        kw = {"head_sm": head_sm[a:b]} if sh["shot"] == "closeup" else {}
        seg, fwd = s[a:b], _facing(s[a:b])
        frames, d_az, d_el, left = clear_view(
            sh["shot"], sh["angle"], sh["height"],
            lambda d_az, d_el: rule(cam, seg, hips_sm[a:b], view_dir(fwd, sh["angle"], sh["height"], d_az, d_el), **kw),
            seg, skip, max(1, int(fps / 6)))
        moved = (f" moved {d_az:+.0f} deg round, {d_el:+.0f} deg up" if d_az or d_el else "") + \
            (f", {left} points still hidden" if left else "")
        for j, (p, t) in enumerate(frames):
            f = sc.frame_start + a + j
            NOW = f
            p, t = show_use(p, t, f, [u for u, (f0, f1) in zip(uses, stays) if f0 <= f <= f1], fps, H_all, cam, s[a + j]["ground"])
            p = unblock(p, t, s[a + j]["base"], skip_props)  # a prop never pushes the camera: it is meant to be seen
            cam.location = p
            cam.rotation_quaternion = (t - p).to_track_quat("-Z", "Y")
            cam.keyframe_insert("location", frame=f)
            cam.keyframe_insert("rotation_quaternion", frame=f)
        log.append(f"{a / fps:5.2f}s {sh['shot']}/{sh['angle']}/{sh['height']}{moved}")
    # every frame is keyed; constant interpolation keeps cuts hard
    for fc in _fcurves(cam):
        for k in fc.keyframe_points:
            k.interpolation = "CONSTANT"

    log.append(scenery_rules.apply(spec, mean(hips_sm[: max(1, int(fps))]), _facing(s), H0, hips_sm))
    # order (演出の層/README.md): time -> look (style) -> materials (cast) -> things added (effects) -> over the picture (fades)
    log += [x for x in (style_rules.apply(arm, spec), cast_rules.apply(arm, spec, s[0]["ground"], H0, spec.get("character")), fx_rules.apply(spec, at),
                        timed, edit_rules.apply_fades(spec)) if x]
    log += [x for x in (staged, grown, face_rules.apply(spec)) if x]  # mouth and blinks: keys on the face's shape keys
    log += [x for x in (style_rules.finish(arm, spec),) if x]  # outline and twos last: after the face's keys and the cast
    print("camera_rules:", " | ".join(log))
    return cam


def _fcurves(ob):
    ad = ob.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    if hasattr(act, "fcurves") and len(act.fcurves):
        return list(act.fcurves)
    out = []  # Blender 4.4+ layered actions
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            for cb in strip.channelbags:
                out += list(cb.fcurves)
    return out
