# face_stills.py - check a clip before shooting: gaze via the eye_L bone at rest (limits) + posed frames with the scene camera
#   blender -b CLIP.blend --python face_stills.py -- OUT_DIR [FRAMES e.g. 120,200,300] [CAMS.json]
# CAMS.json (optional): {"face": {"tb": [x,y,z] splat coords of the face centre, "fov": deg, "distance": m}}
#   default: centre between the eyeballs (eye_L/eye_R bone heads), fov 21, distance 0.78 (splat units)
# writes rest_gaze_<tag>.png (720x720, splat + eye objects only, pose cleared), f<N>.png (1920x1080), log.json
# a character without eye bones (eye_L / eye_R) gets the posed frames only
# NOTE: pose_position = REST ignores pose rotations, so gaze tests clear the action and the pose instead.
import os, sys, json, math, bpy
from mathutils import Vector, Matrix
a = sys.argv[sys.argv.index("--") + 1:]
OUT = os.path.abspath(a[0]); os.makedirs(OUT, exist_ok=True)   # absolute: Blender resolves a bare relative render path from the drive root
FR = [int(x) for x in a[1].split(",")] if len(a) > 1 and a[1] else [120, 200, 300]
sc = bpy.context.scene; r = sc.render
sp = next(o for o in bpy.data.objects if "mouth_inputs" in o.keys())
arm = sp.parent
HAS_EYES = "eye_L" in arm.pose.bones and "eye_R" in arm.pose.bones
if HAS_EYES: eL, eR = arm.pose.bones["eye_L"], arm.pose.bones["eye_R"]
else: print("NO EYE BONES: gaze stills skipped")
if not HAS_EYES and len(a) <= 2:
    v = {"tb": [0, 0, 0], "fov": 21, "distance": 0.78}
elif len(a) > 2:
    v = json.load(open(a[2]))["face"]
else:   # eyes centre in splat coords (the splat object's local space)
    imw = sp.matrix_world.inverted()
    c = (imw @ (arm.matrix_world @ arm.data.bones["eye_L"].head_local) + imw @ (arm.matrix_world @ arm.data.bones["eye_R"].head_local)) / 2
    v = {"tb": [c.x, c.y, c.z - 0.03], "fov": 21, "distance": 0.78}
cd = bpy.data.cameras.new("chk"); cam = bpy.data.objects.new("chk", cd); sc.collection.objects.link(cam)
cd.sensor_fit = "VERTICAL"; cd.clip_start = 0.05; cd.clip_end = 5000; cd.angle_y = math.radians(v["fov"])
r.image_settings.file_format = "PNG"; sc.eevee.taa_render_samples = 64; r.filter_size = 1.5
tb = Vector(v["tb"]); loc_l = tb + Vector((0, -v["distance"], 0)); rot_l = (tb - loc_l).to_track_quat("-Z", "Y")
scene_cam = sc.camera; LOG = {}
def shot(tag, res):
    bpy.context.view_layer.update()
    r.resolution_x, r.resolution_y = res; r.resolution_percentage = 100
    r.filepath = os.path.join(OUT, tag + ".png"); bpy.ops.render.render(write_still=True)
vis = {o.name: o.hide_render for o in sc.objects}
def gaze_tests():
    only = {sp.name, "splat_eye_L", "splat_eye_R"}
    global LOG
    act = arm.animation_data.action if arm.animation_data else None
    if act: arm.animation_data.action = None
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.rotation_euler = (0, 0, 0); pb.scale = (1, 1, 1)
    sc.frame_set(FR[0])
    for o in sc.objects: o.hide_render = o.name not in only
    M = sp.matrix_world; _, R, _ = M.decompose()
    cam.matrix_world = Matrix.LocRotScale(M @ loc_l, R @ rot_l, None); sc.camera = cam
    # eye_L local: X = up/down (+ up), Z = left/right (+ = character's left); over_left40 must stop at the limit (20)
    for tag, rx, rz in (("front", 0, 0), ("left20", 0, 20), ("right20", 0, -20), ("up12", 12, 0), ("down15", -15, 0), ("over_left40", 0, 40)):
        eL.rotation_euler = (math.radians(rx), 0, math.radians(rz)); shot("rest_gaze_" + tag, (720, 720))
        LOG["rest_gaze_" + tag] = {k: [round(math.degrees(x), 1) for x in (arm.data.bones[b.name].matrix_local.inverted() @ b.matrix).to_euler()]
                                   for k, b in (("L", eL), ("R", eR))}
    eL.rotation_euler = (0, 0, 0)
    if act: arm.animation_data.action = act
    for o in sc.objects: o.hide_render = vis[o.name]
if HAS_EYES: gaze_tests()
for f in FR:
    sc.frame_set(f); sc.camera = scene_cam; shot(f"f{f}", (1920, 1080))
json.dump(LOG, open(os.path.join(OUT, "log.json"), "w"), indent=1); print("STILLS_DONE", json.dumps(LOG))
