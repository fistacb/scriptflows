"""Face rules inside Blender (顔): mouth shapes and blinks keyed on the character's shape keys.

Called by camera_rules.apply():
    face_rules.reset(spec)     before anything else (a re-shoot starts from a face without keys)
    face_rules.apply(spec)     -> a log line ("" when the clip has no face part)
spec["face"] (written by script2video.write_shots; seconds are of the video):
    {"mouth": [{"start": 6.0, "end": 6.14, "shape": "a"}, ...],     from mouth_rules.py; gaps = the mouth at rest
     "blink": [2.1, 6.4, ...]}                                       when a blink starts
spec["character"]["shape_keys"] (character.json): the object that carries the keys and their names:
    {"object": "face_parts", "mouth": {"a": "A", "i": "I", "u": "U", "e": "E", "o": "O", "closed": "Close"}, "blink": "Blink"}
A character without "shape_keys" (or without that object in the file) is left alone.

Mouth: only one mouth key is 1 at a time (adding two breaks the shape); from one shape to the next the two cross
over MOUTH_CROSS frames (their values always add up to 1 or less). At rest every mouth key is 0 (the face as modelled).
"""
import bpy

MOUTH_CROSS = 2      # frames one mouth shape takes to give way to the next
BLINK = (2, 1, 4)    # frames: closing, closed, opening


def _keys(spec):
    sk = (spec.get("character") or {}).get("shape_keys") or {}
    ob = bpy.data.objects.get(sk.get("object", ""))
    if ob is None or ob.type != "MESH" or ob.data.shape_keys is None:
        return None, sk
    return ob.data.shape_keys, sk


def _names(sk, kb):
    mouth = {shape: name for shape, name in (sk.get("mouth") or {}).items() if name in kb}
    blink = sk.get("blink") if sk.get("blink") in kb else None
    return mouth, blink


def reset(spec):
    """Every mouth and blink key back to 0, without animation."""
    keys, sk = _keys(spec)
    if keys is None:
        return
    kb = keys.key_blocks
    mouth, blink = _names(sk, kb)
    names = set(mouth.values()) | ({blink} if blink else set())
    names |= {sk[k] for k in ("blink_left", "blink_right") if sk.get(k) in kb}  # one-eye keys: not used yet, kept open
    ad = keys.animation_data
    if ad and ad.action:
        act = ad.action
        fcs = list(act.fcurves) if hasattr(act, "fcurves") and len(act.fcurves) else [
            fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags for fc in cb.fcurves]
        for fc in fcs:
            if any(fc.data_path == f'key_blocks["{n}"].value' for n in names):
                try:
                    act.fcurves.remove(fc)
                except Exception:
                    for layer in getattr(act, "layers", []):
                        for strip in layer.strips:
                            for cb in strip.channelbags:
                                if fc in list(cb.fcurves):
                                    cb.fcurves.remove(fc)
    for n in names:
        kb[n].value = 0.0


def _key(block, frame, value):
    block.value = value
    block.keyframe_insert("value", frame=frame)


def apply(spec):
    face = spec.get("face") or {}
    keys, sk = _keys(spec)
    if keys is None or not (face.get("mouth") or face.get("blink")):
        return ""
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    kb = keys.key_blocks
    mouth, blink = _names(sk, kb)

    def frame(t):
        return sc.frame_start + int(round(float(t) * fps))
    # mouth: the shape showing on every frame, then keys only where it changes
    shown = {}
    for m in face.get("mouth") or []:
        if m.get("shape") in mouth:
            for f in range(frame(m["start"]), max(frame(m["start"]) + 1, frame(m["end"]))):
                shown[f] = m["shape"]
    n_mouth = 0
    if shown and mouth:
        # a key's value on a frame = the share of the last MOUTH_CROSS frames that showed its shape, so the keys
        # cross linearly and never add up to more than 1, however short a shape is
        first, last = max(sc.frame_start, min(shown) - 1), min(sc.frame_end, max(shown) + MOUTH_CROSS)
        for shape, name in mouth.items():
            before = None
            for f in range(first, last + 1):
                v = sum(1.0 for g in range(f - MOUTH_CROSS + 1, f + 1) if shown.get(g) == shape) / MOUTH_CROSS
                if v != before or f == last:
                    if before is not None and v != before and f - 1 >= first:
                        _key(kb[name], f - 1, before)
                    _key(kb[name], f, v)
                before = v
        n_mouth = sum(1 for f in range(first, last + 1) if shown.get(f) != shown.get(f - 1))
    n_blink = 0
    if blink:
        down, hold, up = BLINK
        for t in face.get("blink") or []:
            f = frame(t)
            if f + down + hold + up > sc.frame_end:
                continue
            _key(kb[blink], f, 0.0)
            _key(kb[blink], f + down, 1.0)
            _key(kb[blink], f + down + hold, 1.0)
            _key(kb[blink], f + down + hold + up, 0.0)
            n_blink += 1
    ad = keys.animation_data
    if ad and ad.action:
        act = ad.action
        fcs = list(act.fcurves) if hasattr(act, "fcurves") and len(act.fcurves) else [
            fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags for fc in cb.fcurves]
        for fc in fcs:
            for k in fc.keyframe_points:
                k.interpolation = "LINEAR"
    return f"face mouth changes {n_mouth}, blinks {n_blink}"
