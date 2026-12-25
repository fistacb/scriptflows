# key_mouth.py -- key the splat mouth (node values mouth_sx / mouth_sz in group splat_bind) from shots.json face.mouth
#   blender -b IN.blend --python key_mouth.py -- SHOTS.json vowel|openclose|none OUT.blend
# also turns the splat_bind GN modifier on. Same frame rule and 2-frame cross as face_rules.py.
# The splat is the object that carries the custom property "mouth_inputs" (set by build_target.py).
import bpy, sys, json
a = sys.argv[sys.argv.index("--") + 1:]
SHOTS, MODE, OUT = a[0], a[1], a[2]
TABLE = {"a": (1.0, 1.0), "i": (1.3, 0.45), "u": (0.65, 0.6), "e": (1.15, 0.6), "o": (0.75, 0.85)}
CLOSED = (1.0, 0.15)
CROSS = 2
sp = next(o for o in bpy.data.objects if "mouth_inputs" in o.keys())
m = sp.modifiers["splat_bind"]; m.show_viewport = m.show_render = True
ng = m.node_group
if MODE == "none":   # no mouth on this character: only the GN goes back on
    bpy.ops.wm.save_as_mainfile(filepath=OUT); print("KEY_MOUTH none"); sys.exit(0)
nx, nz = ng.nodes["mouth_sx"].outputs[0], ng.nodes["mouth_sz"].outputs[0]
sc = bpy.context.scene
fps = sc.render.fps / sc.render.fps_base
frame = lambda t: sc.frame_start + int(round(float(t) * fps))
shown = {}
for mm in (json.load(open(SHOTS, encoding="utf-8")).get("face") or {}).get("mouth") or []:
    s = mm.get("shape")
    if s not in TABLE: continue
    v = TABLE[s] if MODE == "vowel" else (1.0, 1.0)
    for f in range(frame(mm["start"]), max(frame(mm["start"]) + 1, frame(mm["end"]))):
        shown[f] = v
val = lambda f: tuple(sum(shown.get(g, CLOSED)[i] for g in range(f - CROSS + 1, f + 1)) / CROSS for i in (0, 1))
prev = None; n = 0
for f in range(sc.frame_start, sc.frame_end + 1):
    v = val(f)
    if v != prev or f == sc.frame_end:
        if prev is not None and v != prev and f - 1 > sc.frame_start:
            nx.default_value, nz.default_value = prev
            nx.keyframe_insert("default_value", frame=f - 1); nz.keyframe_insert("default_value", frame=f - 1)
        nx.default_value, nz.default_value = v
        nx.keyframe_insert("default_value", frame=f); nz.keyframe_insert("default_value", frame=f); n += 1
    prev = v
act = ng.animation_data.action
fcs = list(act.fcurves) if hasattr(act, "fcurves") and len(act.fcurves) else [
    fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags for fc in cb.fcurves]
for fc in fcs:
    for k in fc.keyframe_points: k.interpolation = "LINEAR"
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print(f"KEY_MOUTH {MODE} frames_shown {len(shown)} changes {n} fcurves {len(fcs)} range {sc.frame_start}-{sc.frame_end}")
