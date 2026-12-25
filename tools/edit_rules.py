"""Edit rules inside Blender (編集): the time map on the baked motion, and fades over the finished picture.

Called by camera_rules.apply():
    edit_rules.reset(arm)            before anything is read
    edit_rules.apply_time(arm, spec) before the camera samples the motion (the camera then films the re-timed motion)
    edit_rules.apply_fades(spec)     after the scenery
spec["edit"] (written by script2video.write_shots; seconds are of the video, after the time map):
    {"time_map": [[0, 0], [5, 5], [7, 5], [9, 6]],        knots (output sec, source sec) from edit_time.build
     "pose_hold": [[0, 3]],                                source spans shown in their last pose (a statue)
     "fades": [{"kind": "fade_in", "start": 0, "sec": 1}]}

One fade word = one function here, returning its keys [(seconds from "start", level)], level 1 = black.
The time words are functions in edit_time.py (they only bend the map; this file applies it).
Order of the layers (演出の層/README.md): time first, on the motion data; fades last, after the color grade.
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edit_time  # noqa: E402
import edit_vocab  # noqa: E402
import scenery_rules  # noqa: E402

TIME_ACTION = scenery_rules.PREFIX + "Time"


# ---------------------------------------------------------------- fade rules

def fade_in(sec):
    """明転：黒から絵へ。"""
    return [(0.0, 1.0), (sec, 0.0)]


def fade_out(sec):
    """暗転：その瞬間に真っ黒になるよう、sec 秒前から暗くなる。次の fade_in まで黒いまま。"""
    return [(-sec, 0.0), (0.0, 1.0)]


def fade_dip(sec):
    """暗転でつなぐ：その瞬間を真ん中に、黒くなって戻る。"""
    return [(-sec / 2, 0.0), (0.0, 1.0), (sec / 2, 0.0)]


FADES = {"fade_in": fade_in, "fade_out": fade_out, "dip": fade_dip}


# ---------------------------------------------------------------- time

def _fcurves(act):
    if hasattr(act, "fcurves") and len(act.fcurves):
        return list(act.fcurves)
    return [fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags
            for fc in cb.fcurves]  # Blender 4.4+ layered actions


def _assign(arm, act):
    ad = arm.animation_data
    ident = ad.action_slot.identifier if getattr(ad, "action_slot", None) else None
    ad.action = act
    if ident is not None and getattr(ad, "action_slot", None) is None:
        ad.action_slot = next((s for s in act.slots if s.identifier == ident), act.slots[0])


def reset(arm):
    """The motion back on its own clock (a saved clip is saved re-timed; a re-shoot starts from the original)."""
    if "rule_time" not in arm:
        return
    info = json.loads(arm["rule_time"])
    cur, orig = arm.animation_data.action, bpy.data.actions.get(info["action"])
    if orig is not None:
        _assign(arm, orig)
        bpy.context.scene.frame_end = info["frame_end"]
        if cur is not None and cur != orig and cur.name.startswith(TIME_ACTION):
            bpy.data.actions.remove(cur)
    del arm["rule_time"]


def apply_time(arm, spec):
    """Re-time the rig's baked motion with the map: frame n of the video shows the motion at to_src(n / fps).
    The scene gets as long as the video. Returns a log line ("" when the map changes nothing)."""
    knots = [tuple(k) for k in (spec.get("edit") or {}).get("time_map") or []]
    spans = [tuple(x) for x in (spec.get("edit") or {}).get("pose_hold") or []]
    if not knots or (edit_time.is_identity(knots) and not spans):
        return ""
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    f0 = sc.frame_start
    orig = arm.animation_data.action
    orig.use_fake_user = True  # it is not assigned while the re-timed copy is
    arm["rule_time"] = json.dumps({"action": orig.name, "frame_end": sc.frame_end})
    act = orig.copy()
    act.name = TIME_ACTION
    n_out = int(round(knots[-1][0] * fps))
    src = [f0 + edit_time.hold_pose(spans, edit_time.to_src(knots, n / fps)) * fps for n in range(n_out)]
    for fc in _fcurves(act):
        vals = [fc.evaluate(f) for f in src]
        fc.keyframe_points.clear()
        fc.keyframe_points.add(n_out)
        co = [x for n, v in enumerate(vals) for x in (f0 + n, v)]
        fc.keyframe_points.foreach_set("co", co)
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
        fc.update()
    _assign(arm, act)
    sc.frame_end = f0 + n_out - 1
    return f"time {knots[-1][1]:g}s -> {knots[-1][0]:g}s" + (f", pose held {spans}" if spans else "")


# ---------------------------------------------------------------- fades

def apply_fades(spec):
    """Keys the fade stage of the compositor group (after the grade). Returns a log line."""
    assert set(FADES) == set(edit_vocab.FADES), "edit_vocab.py and the fade rules differ"
    fades = [f for f in (spec.get("edit") or {}).get("fades") or [] if f.get("kind") in FADES]
    if not fades:
        return ""
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    tree, nodes = scenery_rules.post_group()
    keys = {}
    for f in sorted(fades, key=lambda x: float(x["start"])):
        for dt, level in FADES[f["kind"]](max(0.0, float(f.get("sec", edit_vocab.DEFAULT_SEC)))):
            keys[sc.frame_start + int(round((float(f["start"]) + dt) * fps))] = level  # a later fade wins a shared frame
    sock = nodes["fade"]
    for frame, level in sorted(keys.items()):
        scenery_rules._key(sock, "default_value", level, frame, tree)
    return "fades " + ", ".join(f"{f['kind']}@{float(f['start']):.1f}s" for f in fades)
