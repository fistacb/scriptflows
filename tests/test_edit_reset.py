"""Edits applied to a clip, then taken off again, leave the motion and the scene as they were (inside Blender).

  blender -b runs\\s2v_phase5_r1\\clip01.blend --python tests\\test_edit_reset.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import camera_rules  # noqa: E402

sc = bpy.context.scene
arm = bpy.data.objects["Mini_rig"]
SHOT = [{"start": 0, "shot": "follow", "angle": "front", "height": "eye"}]


def pose(frame):
    sc.frame_set(frame)
    return [round(v, 5) for b in ("hips", "hand.L", "head") for v in arm.pose.bones[b].matrix.translation]


end0, act0, before = sc.frame_end, arm.animation_data.action.name, [pose(f) for f in (1, 200, 271, 500)]
edit = {"time_map": [[0, 0], [9, 9], [11, 9], [20, 18]], "fades": [{"kind": "dip", "start": 5, "sec": 1}]}
camera_rules.apply(arm, {"shots": SHOT, "scenery": {"grade": "sepia", "air": "fog"}, "edit": edit})
assert sc.frame_end == end0 + 60 and arm.animation_data.action.name == "Rule_Time", (sc.frame_end, arm.animation_data.action.name)
assert pose(271) == pose(300) == pose(330), "the freeze does not hold the pose"  # 9 s .. 11 s of the video
after_freeze = pose(271 + 60)
camera_rules.apply(arm, {"shots": SHOT, "scenery": {}})  # a re-shoot without edits
assert sc.frame_end == end0 and arm.animation_data.action.name == act0, (sc.frame_end, arm.animation_data.action.name)
assert [pose(f) for f in (1, 200, 271, 500)] == before, "the motion changed"
assert after_freeze == before[2], "frame 271 of the motion should show 2 s later in the video"
assert sc.compositing_node_group is None and "Rule_Time" not in bpy.data.actions
assert not [o.name for o in bpy.data.objects if o.name.startswith("Rule_")]
print("ok: edit reset test passed")
