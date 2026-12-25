# Stick-figure preview of a BVH: full body 3/4 view, optional head close-up.
# blender --background --python preview_clip.py -- <bvh> <out_prefix> [head]
import bpy, mathutils, sys
argv = sys.argv[sys.argv.index("--") + 1:]
bvh, out = argv[0], argv[1]
head_mode = len(argv) > 2 and argv[2] == "head"
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_anim.bvh(filepath=bvh, global_scale=0.01, update_scene_fps=True, update_scene_duration=True)
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
sc = bpy.context.scene
mat = bpy.data.materials.new("m"); mat.diffuse_color = (0.9, 0.4, 0.1, 1)
for b in arm.data.bones:
    L = b.length
    if L < 0.01:
        continue
    bpy.ops.mesh.primitive_cylinder_add(radius=0.02, depth=L)
    o = bpy.context.object; o.data.materials.append(mat)
    o.parent = arm; o.parent_type = 'BONE'; o.parent_bone = b.name
    o.matrix_parent_inverse = mathutils.Matrix()
    o.location = (0, -L / 2, 0)
    o.rotation_euler = (1.5708, 0, 0)
# head marker sphere so nods read clearly
hb = arm.data.bones.get("Head")
if hb:
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.09)
    s = bpy.context.object; s.data.materials.append(mat)
    s.parent = arm; s.parent_type = 'BONE'; s.parent_bone = "Head"
    s.matrix_parent_inverse = mathutils.Matrix(); s.location = (0, -hb.length / 2, 0)
    bpy.ops.mesh.primitive_cone_add(radius1=0.03, depth=0.12)  # nose: shows facing
    n = bpy.context.object
    m2 = bpy.data.materials.new("n"); m2.diffuse_color = (0.1, 0.3, 0.9, 1); n.data.materials.append(m2)
    n.parent = arm; n.parent_type = 'BONE'; n.parent_bone = "Head"
    n.matrix_parent_inverse = mathutils.Matrix()
pts = []
for f in range(sc.frame_start, sc.frame_end + 1, 10):
    sc.frame_set(f)
    pts += [arm.matrix_world @ pb.head for pb in arm.pose.bones]
mn = mathutils.Vector([min(p[i] for p in pts) for i in range(3)])
mx = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
c = (mn + mx) / 2
bpy.ops.mesh.primitive_plane_add(size=40, location=(c.x, c.y, mn.z))
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
if head_mode:
    sc.frame_set(sc.frame_start)
    hp = arm.matrix_world @ arm.pose.bones["Head"].head
    target = hp; dist = 1.6; cam.data.lens = 50
else:
    target = c; dist = max(mx.x - mn.x, mx.y - mn.y, mx.z - mn.z, 2.0) * 1.9; cam.data.lens = 35
cam.location = target + mathutils.Vector((0.75, -0.65, 0.25)).normalized() * dist
cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()
sc.render.engine = 'BLENDER_WORKBENCH'; sc.display.shading.color_type = 'MATERIAL'
sc.render.resolution_x = 360; sc.render.resolution_y = 360
sc.render.image_settings.file_format = 'PNG'; sc.frame_step = 2
sc.render.filepath = out + "_"
bpy.ops.render.render(animation=True)
