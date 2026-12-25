import bpy
a=bpy.data.objects["Mini_rig"]
print("MW", [list(r) for r in a.matrix_world])
for pb in a.pose.bones:
    for c in pb.constraints:
        print("CON", pb.name, c.type, c.name, getattr(c,"subtarget",""), getattr(c,"pole_subtarget",""), getattr(c,"chain_count",""), c.influence)
for n in ["Ground","base","CamFollow","Cam","CamTarget","TorchLight","eye0"]:
    o=bpy.data.objects[n]; print("LOC", n, tuple(round(x,3) for x in o.matrix_world.translation), "ptype", o.parent_type, o.parent_bone, "anim", bool(o.animation_data and o.animation_data.action), [c.type for c in o.constraints])
sc=bpy.context.scene; r=sc.render
print("RENDER", r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage, sc.camera.name if sc.camera else None, getattr(sc.eevee,"taa_render_samples",None))
cam=bpy.data.objects["Cam"]; print("CAMLOC", tuple(round(x,2) for x in cam.location), [c.type+":"+(c.target.name if c.target else "") for c in cam.constraints], cam.data.lens)
ad=bpy.data.objects["CamFollow"].animation_data
if ad and ad.action:
    print("CF range", ad.action.frame_range[:])