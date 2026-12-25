import bpy
for o in bpy.data.objects:
    if o.type=="MESH" and (o.name.startswith("torch") or o.name.startswith("hand_R") or o.name.startswith("knife") or o.name.startswith("pack")):
        print("VG", o.name, [g.name for g in o.vertex_groups], len(o.data.vertices))