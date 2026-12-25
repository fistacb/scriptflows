"""EEVEE batch render of the scene's frame range to one H.264 video (inside Blender).

Shared by retarget_kimodo.py and apply_shots.py, so a clip and its re-shoot always come out the same.
    import render_quality
    render_quality.render(prefix, "preview")   # -> prefix + "0001-0480.mp4"
script2video.py --quality picks the word. "preview" is what the judge loop looks at (fast);
"final" is for the video that goes out (full size, more samples). To add a level, add a line here.
"""
import bpy

QUALITY = {
    # percent of the scene's resolution, EEVEE samples, Blender's ffmpeg quality word
    "preview": {"percent": 50, "samples": 16, "crf": "HIGH"},
    "final": {"percent": 100, "samples": 64, "crf": "PERC_LOSSLESS"},
}


def render(prefix, quality="preview"):
    q = QUALITY.get(quality) or QUALITY["preview"]
    sc = bpy.context.scene
    sc.eevee.taa_render_samples = q["samples"]
    sc.eevee.shadow_pool_size = "1024"  # MB; with the default 512 a long seabed ran out ("Shadow buffer full", 2026-12-25)
    im = sc.render.image_settings
    im.media_type = "VIDEO"; im.file_format = "FFMPEG"
    sc.render.ffmpeg.format = "MPEG4"; sc.render.ffmpeg.codec = "H264"; sc.render.ffmpeg.constant_rate_factor = q["crf"]
    sc.render.resolution_percentage = q["percent"]
    sc.render.filepath = prefix
    bpy.ops.render.render(animation=True)
    print("RENDERED", prefix, quality, f"{q['percent']}% {q['samples']} samples")
