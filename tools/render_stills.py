import bpy, sys
argv = sys.argv[sys.argv.index("--") + 1:]
sc = bpy.context.scene
sc.render.resolution_percentage = 50; sc.eevee.taa_render_samples = 16
im = sc.render.image_settings; im.media_type = "IMAGE"; im.file_format = "PNG"
for fr in (1, 75, 150, 225, 300):
    sc.frame_set(fr)
    sc.render.filepath = argv[0] + f"_{fr:04d}.png"
    bpy.ops.render.render(write_still=True)
print("STILLS done")