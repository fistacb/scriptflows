"""Stills of a saved clip with its shot list applied (camera_rules.apply), for comparing renders frame by frame.

  blender -b CLIP.blend --python tests\\style_stills.py -- SHOTS.json OUTDIR F [F ...]

Same render settings as render_quality "preview" (50 %, 16 samples), PNG. Used for the 画風 test (2026-10-16):
the same clip and shot list before and after a change must give the same pixels.
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import camera_rules  # noqa: E402
import render_quality  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
out = os.path.abspath(argv[1])  # a relative render path would be taken from the drive root
frames = [int(x) for x in argv[2:]]
arm = bpy.data.objects.get("Mini_rig") or next(o for o in bpy.context.scene.objects if o.type == "ARMATURE")
for p in argv[0].split("+"):  # A.json+B.json: applied one after the other, like a re-shoot of a saved clip
    camera_rules.apply(arm, json.load(open(p, encoding="utf-8")))
sc = bpy.context.scene
q = render_quality.QUALITY["preview"]
sc.eevee.taa_render_samples = q["samples"]
sc.render.resolution_percentage = q["percent"]
im = sc.render.image_settings
try:
    im.media_type = "IMAGE"
except (AttributeError, TypeError):
    pass
im.file_format = "PNG"
os.makedirs(out, exist_ok=True)
for f in frames:
    sc.frame_set(f)
    sc.render.filepath = os.path.join(out, f"f_{f:04d}.png")
    bpy.ops.render.render(write_still=True)
print("STILLS", out, frames)
