import bpy
for o in bpy.data.objects:
    print("OBJ", o.name, o.type, "parent=", o.parent.name if o.parent else None, "mods=", [m.type+":"+(getattr(m,"object",None).name if getattr(m,"object",None) else "") for m in o.modifiers], "vg=", len(o.vertex_groups) if o.type=="MESH" else "", "dims=", tuple(round(d,3) for d in o.dimensions))
for a in [o for o in bpy.data.objects if o.type=="ARMATURE"]:
    print("ARM", a.name, "bones", len(a.data.bones))
    for b in a.data.bones:
        print("  B", b.name, "parent=", b.parent.name if b.parent else None, "head=", tuple(round(x,4) for x in b.head_local), "tail=", tuple(round(x,4) for x in b.tail_local))
print("SCENE", bpy.context.scene.frame_start, bpy.context.scene.frame_end, bpy.context.scene.render.fps, "unit", bpy.context.scene.unit_settings.scale_length)
print("ACTIONS", [a.name for a in bpy.data.actions])