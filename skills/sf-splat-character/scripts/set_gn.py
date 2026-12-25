# set_gn.py -- the splat's GN binding (splat_bind) on or off
#   blender -b IN.blend --python set_gn.py -- on|off OUT.blend
# retarget_kimodo.py needs it OFF (it reads mesh bounds; the point cloud has none) -> target_nogn.blend.
# key_mouth.py turns it back ON.
import bpy, sys
a = sys.argv[sys.argv.index("--") + 1:]
sp = next(o for o in bpy.data.objects if "mouth_inputs" in o.keys())
m = sp.modifiers["splat_bind"]
m.show_viewport = m.show_render = (a[0] == "on")
bpy.ops.wm.save_as_mainfile(filepath=a[1]); print("SET_GN", sp.name, a[0])
