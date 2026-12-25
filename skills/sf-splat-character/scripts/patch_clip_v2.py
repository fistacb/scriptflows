# patch_clip_v2.py - apply the bind normal fix + eye bones to a clip built BEFORE the fix (retarget/sway/mouth keys kept)
#   blender -b clip\X.blend --python patch_clip_v2.py -- CONFIG.json clip\X_v2.blend
# New builds (build_target.py) already have both; this is only for old clips.
import sys, os, json, bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splat_lib
a = sys.argv[sys.argv.index("--") + 1:]
C = json.load(open(a[0], encoding="utf-8")); OUT = a[1]
splat_lib.configure(C)
skj = C["rig_skeleton"] if os.path.isabs(C["rig_skeleton"]) else os.path.join(C["work"], C["rig_skeleton"])
arm = bpy.data.objects[C.get("rig", "Mini_rig")]
sp = next(o for o in bpy.data.objects if "mouth_inputs" in o.keys()); px = bpy.data.objects["splat_proxy"]
print("PATCH bind:", splat_lib.fix_bind(sp.modifiers["splat_bind"].node_group))
if C.get("eyes"): splat_lib.add_eyes(arm, sp, px, skj)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("PATCH_DONE", OUT)
