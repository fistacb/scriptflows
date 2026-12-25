# shoot_wrap.py - blender -b CLIP.blend --python shoot_wrap.py -- SHOTS.json --render OUT_PREFIX
# runs tools/apply_shots.py UNCHANGED (tools are read only); adds quality preset "splat720":
#   env SPLAT_RES (default 1280x720, e.g. 1920x1080), SPLAT_MAXF (frame cap, 0 = all), SPLAT_SAMPLES (EEVEE, default 32)
#   env ANIM_TOOLS (default: %SCRIPTFLOWS_DIR%\tools)
# prints one line "SPLATINFO {json}" (blender version, frames, render_sec, res, samples)
import os, sys, runpy, time, json
TOOLS = os.environ.get("ANIM_TOOLS") or os.path.join(os.environ.get("SCRIPTFLOWS_DIR", ""), "tools")
sys.path.insert(0, TOOLS)
import bpy, render_quality
render_quality.QUALITY["splat720"] = {"percent": 100, "samples": int(os.environ.get("SPLAT_SAMPLES", "32")), "crf": "HIGH"}
_orig = render_quality.render
def render(prefix, quality="preview"):
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = map(int, os.environ.get("SPLAT_RES", "1280x720").split("x"))
    n = int(os.environ.get("SPLAT_MAXF", "0"))
    if n and sc.frame_end - sc.frame_start + 1 > n:
        sc.frame_end = sc.frame_start + n - 1
    t = time.time()
    _orig(prefix, "splat720")
    print("SPLATINFO " + json.dumps(dict(blender=bpy.app.version_string, frames=sc.frame_end - sc.frame_start + 1,
          render_sec=round(time.time() - t, 1), res=[sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage],
          samples=sc.eevee.taa_render_samples)))
render_quality.render = render
runpy.run_path(os.path.join(TOOLS, "apply_shots.py"), run_name="__main__")
