"""Stills of scenery words on a saved clip (the 見本 of a technique; also the quick look while tuning a rule).

  blender -b CLIP.blend --python scenery_stills.py -- OUT_DIR [--frames 60,240] [--only fog,sepia] [--spec FILE.json]
                                                          [--video 7,10]
Without --spec: every light / grade / air word, one at a time, on the follow / front_left / eye shot.
--spec: a JSON list of {"name": ..., "scenery": {...}, "shots": [...]} to render instead ("cast", "effects", "stage" and
"edit" may be given too, written as in clipNN_shots.json), each with its own "frames" if it has them.
Writes OUT_DIR\\NAME_fFFFF.png (50 % size, 16 samples) and prints the seconds each one took.
--video A,B: instead of stills, seconds A to B of every one as OUT_DIR\\NAME_FFFF-FFFF.mp4 (preview quality).
From PowerShell put the lists in quotes ("60,240"), or it passes them as two arguments.
"""
import json
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import camera_rules  # noqa: E402
import render_quality  # noqa: E402
import scenery_vocab  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
OUT = argv[0]
FRAMES = [int(x) for x in argv[argv.index("--frames") + 1].split(",")] if "--frames" in argv else [240]
ONLY = argv[argv.index("--only") + 1].split(",") if "--only" in argv else None
VIDEO = [float(x) for x in argv[argv.index("--video") + 1].split(",")] if "--video" in argv else None
SHOT = [{"start": 0, "shot": "follow", "angle": "front_left", "height": "eye"}]

if "--spec" in argv:
    specs = json.load(open(argv[argv.index("--spec") + 1], encoding="utf-8"))
else:
    specs = [{"name": f"{ch}_{w}", "scenery": {ch: w}} for ch, words in scenery_vocab.CHANNELS.items() for w in words]
os.makedirs(OUT, exist_ok=True)
sc = bpy.context.scene
arm = bpy.data.objects.get("Mini_rig") or next(o for o in sc.objects if o.type == "ARMATURE")  # as apply_shots.py
f0, f1, fps = sc.frame_start, sc.frame_end, sc.render.fps / sc.render.fps_base
if not VIDEO:
    sc.render.resolution_percentage = 50
    sc.eevee.taa_render_samples = 16
    sc.render.image_settings.media_type = "IMAGE"
    sc.render.image_settings.file_format = "PNG"
for sp in specs:
    if ONLY and not any(o in sp["name"] for o in ONLY):
        continue
    sc.frame_start, sc.frame_end = f0, f1  # the rules read the whole clip
    camera_rules.apply(arm, {"shots": sp.get("shots") or SHOT,
                             **{k: sp[k] for k in ("scenery", "cast", "effects", "edit", "stage", "character") if k in sp}})
    if VIDEO:
        t = time.time()
        sc.frame_start, sc.frame_end = f0 + int(round(VIDEO[0] * fps)), f0 + int(round(VIDEO[1] * fps)) - 1
        render_quality.render(os.path.join(OUT, sp["name"] + "_"), "preview")
        print("VIDEO", sp["name"], f"{time.time() - t:.1f}s")
        continue
    for f in sp.get("frames") or FRAMES:
        t = time.time()
        sc.frame_set(f)
        sc.render.filepath = os.path.join(OUT, f"{sp['name']}_f{f:04d}.png")
        bpy.ops.render.render(write_still=True)
        print("STILL", sp["name"], f, f"{time.time() - t:.1f}s")
