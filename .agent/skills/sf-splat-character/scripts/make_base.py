# make_base.py - a Mini_rig base .blend made from nothing, for build_target.py (no outside character file needed).
#   blender -b --factory-startup --python make_base.py -- OUT_DIR [--name NAME]
# Writes OUT_DIR\base.blend and OUT_DIR\character.json.
# The bone names, parents and the IK helpers are the ones retarget_kimodo.py and the rules expect (Mini_rig).
# Bone positions are placeholders for a body about 40 units tall standing on z = 3 (build_target.py refits them).
# The scene: EEVEE 1920x1080 24 fps, AgX, a dark night world, the follow camera (CamFollow / CamTarget / Cam),
# a warm area fill that rides with the camera, a cool sun ("Moon") and a large ground plane at z = 3.
import bpy, json, math, os, sys
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
OUT = argv[0]
NAME = argv[argv.index("--name") + 1] if "--name" in argv else "splat character"
os.makedirs(OUT, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene

# --- render
sc.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1920, 1080, 100
sc.render.fps = 24
sc.frame_start, sc.frame_end = 1, 168
sc.view_settings.view_transform = "AgX"
try: sc.view_settings.look = "AgX - Medium High Contrast"
except Exception: pass
try: sc.eevee.taa_render_samples = 48
except Exception: pass
w = bpy.data.worlds.new("World"); sc.world = w; w.use_nodes = True
bg = w.node_tree.nodes.get("Background"); bg.inputs["Color"].default_value = (0.006, 0.008, 0.016, 1.0); bg.inputs["Strength"].default_value = 1.0

# --- Mini_rig
BONES = [  # name, parent, head, tail, deform
    ("root", None, (0, -0.5, 3.0), (0, 5.5, 3.0), False),
    ("hips", "root", (0, -0.5, 16.4), (0, -0.42, 20.04), True),
    ("spine", "hips", (0, -0.42, 20.04), (0, -0.32, 24.49), True),
    ("chest", "spine", (0, -0.32, 24.49), (0, -0.2, 29.88), True),
    ("neck", "chest", (0, -0.2, 29.88), (0, -0.2, 32.2), True),
    ("head", "neck", (0, -0.2, 32.2), (0, -0.1, 42.8), True),
]
for s, x in (("L", -1), ("R", 1)):
    BONES += [
        (f"upper_arm.{s}", "chest", (5.0 * x, -0.5, 28.8), (6.7 * x, -0.15, 25.0), True),
        (f"forearm.{s}", f"upper_arm.{s}", (6.7 * x, -0.15, 25.0), (6.7 * x, 0.9, 20.6), True),
        (f"hand.{s}", f"forearm.{s}", (6.7 * x, 0.9, 20.6), (6.7 * x, 1.5, 17.9), True),
        (f"prop.{s}", f"hand.{s}", (6.7 * x, 1.2, 19.3), (6.7 * x, 1.2, 22.3), True),
        (f"thigh.{s}", "hips", (2.4 * x, -0.5, 19.0), (3.15 * x, -0.5, 13.4), True),
        (f"shin.{s}", f"thigh.{s}", (3.15 * x, -0.5, 13.4), (3.9 * x, -0.5, 7.8), True),
        (f"foot.{s}", f"shin.{s}", (3.9 * x, -0.5, 7.8), (3.9 * x, 3.65, 4.05), True),
        (f"foot_ik.{s}", "root", (3.9 * x, -0.5, 7.8), (3.9 * x, 3.65, 4.05), False),
        (f"knee_pole.{s}", "root", (3.15 * x, 7.5, 13.4), (3.15 * x, 7.5, 14.9), False),
    ]
ad = bpy.data.armatures.new("Mini_rig"); ad.display_type = "OCTAHEDRAL"
arm = bpy.data.objects.new("Mini_rig", ad); sc.collection.objects.link(arm); arm.show_in_front = True
bpy.context.view_layer.objects.active = arm; arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
for n, par, h, t, dfm in BONES:
    e = ad.edit_bones.new(n); e.head = Vector(h); e.tail = Vector(t); e.use_deform = dfm
    if par: e.parent = ad.edit_bones[par]
bpy.ops.object.mode_set(mode="OBJECT")
for s in ("L", "R"):  # leg IK helpers, off (influence 0) like the other Mini_rig characters
    c = arm.pose.bones[f"shin.{s}"].constraints.new("IK")
    c.target = arm; c.subtarget = f"foot_ik.{s}"; c.pole_target = arm; c.pole_subtarget = f"knee_pole.{s}"; c.chain_count = 2; c.influence = 0.0
    c = arm.pose.bones[f"foot.{s}"].constraints.new("COPY_ROTATION")
    c.target = arm; c.subtarget = f"foot_ik.{s}"; c.influence = 0.0
HUMANOID = {"hips": "Hips", "spine": "Spine", "chest": "Chest", "neck": "Neck", "head": "Head",
            "upper_arm.L": "LeftUpperArm", "forearm.L": "LeftLowerArm", "hand.L": "LeftHand",
            "thigh.L": "LeftUpperLeg", "shin.L": "LeftLowerLeg", "foot.L": "LeftFoot",
            "upper_arm.R": "RightUpperArm", "forearm.R": "RightLowerArm", "hand.R": "RightHand",
            "thigh.R": "RightUpperLeg", "shin.R": "RightLowerLeg", "foot.R": "RightFoot"}
arm["mini_rig"] = 1; arm["skeleton"] = "mini_humanoid_v1"; arm["humanoid"] = json.dumps(HUMANOID)

# --- follow camera
fol = bpy.data.objects.new("CamFollow", None); sc.collection.objects.link(fol)
tgt = bpy.data.objects.new("CamTarget", None); sc.collection.objects.link(tgt); tgt.parent = fol; tgt.location = (0, 2, 27)
cd = bpy.data.cameras.new("Cam"); cd.lens = 34; cd.clip_start = 1.0; cd.clip_end = 5000.0; cd.sensor_width = 36
cam = bpy.data.objects.new("Cam", cd); sc.collection.objects.link(cam); cam.parent = fol; cam.location = (52, 90, 24)
tr = cam.constraints.new("TRACK_TO"); tr.target = tgt; tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"
sc.camera = cam

# --- lights
fd = bpy.data.lights.new("Fill", "AREA"); fd.energy = 70000; fd.color = (1.0, 0.75, 0.55)
fill = bpy.data.objects.new("Fill", fd); sc.collection.objects.link(fill); fill.parent = fol; fill.location = (45, 75, 45)
tf = fill.constraints.new("TRACK_TO"); tf.target = tgt; tf.track_axis = "TRACK_NEGATIVE_Z"; tf.up_axis = "UP_Y"
md = bpy.data.lights.new("Moon", "SUN"); md.energy = 0.7; md.color = (0.55, 0.65, 1.0); md.angle = math.radians(3)
moon = bpy.data.objects.new("Moon", md); sc.collection.objects.link(moon); moon.rotation_euler = (0.96, 0.0, 2.618)

# --- ground
bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0, 29.82, 3.0))
g = bpy.context.active_object; g.name = "Ground"; g.scale = (500, 560, 1)
gm = bpy.data.materials.new("ground"); gm.use_nodes = True
pb = gm.node_tree.nodes.get("Principled BSDF"); pb.inputs["Base Color"].default_value = (0.8, 0.8, 0.8, 1); pb.inputs["Roughness"].default_value = 0.9
g.data.materials.append(gm)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "base.blend"))
# arm_fix off: the arm/item corrections in retarget_kimodo are tuned for the big-headed torch character
# (right arm swung out so the torch clears the face); a new character starts without them.
json.dump({"name": NAME, "arm_fix": {"off": True}}, open(os.path.join(OUT, "character.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print("BASE DONE", os.path.join(OUT, "base.blend"), "bones", len(BONES))
