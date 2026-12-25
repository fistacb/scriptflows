"""Scenery rules (情景): light, color grade and air of a scene, and their changes during it.

Called by camera_rules.apply() after the camera is placed:
    scenery_rules.apply(spec, c, fwd, H)
spec (written by script2video.write_shots; seconds are from the clip start):
    {"scenery": {"light": "dusk", "grade": "normal", "air": "mist",
                 "change": [{"start": 9.0, "sec": 4.0, "light": "night", "air": "fog"}]}}
    The old form {"light": "dusk"} still works.
A change goes from the state before it to the new words over "sec" seconds (0 = a cut).

One technique = one word in scenery_vocab.py + one function here (registered in LIGHTS / GRADES / AIRS).
  light rule(c, fwd, H): adds lights named "Rule_..." and may set the sky with _world().
  grade rule() / air rule(H): returns the knobs of the one grade group / the one box of air (see GRADE0 / AIR0).
The layer does the rest: a word that only appears in a change is built too, and the values are keyed across.
Everything added is named "Rule_..." and reset() takes it out again, so a saved clip can be re-shot.
Nothing here goes through Kimodo or the text encoder.
"""
import math
import os
import random
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scenery_vocab  # noqa: E402

PREFIX = "Rule_"
GRADE_GROUP = PREFIX + "Grade"
AIR_NAME = PREFIX + "Air"
SKY = PREFIX + "Sky"
AIR_BOX = (40.0, 2.0, 8.0)  # the box of air around the character's start, in body heights: half width, below, above
EEVEE_KEYS = ("use_volume_custom_range", "volumetric_start", "volumetric_end")


# ---------------------------------------------------------------- light rules (default: change nothing)

def _background():
    w = bpy.context.scene.world
    return w, (next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None) if w and w.use_nodes else None)


_LOOK = None  # what the last _world() call asked the camera to see


def _world(color, strength, look=None):
    """The sky as a light (color, strength). look = (r, g, b, strength): what the camera sees instead, when the
    sky that lights the scene well is not the sky one wants to look at (a day sky dim enough for the ground reads
    as grey: 機能紹介4 2026-10-11, "草原と森は青空が欲しい")."""
    global _LOOK
    _LOOK = look
    w = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is None:
        bg = w.node_tree.nodes.new("ShaderNodeBackground")
        out = next((n for n in w.node_tree.nodes if n.type == "OUTPUT_WORLD"), None) \
            or w.node_tree.nodes.new("ShaderNodeOutputWorld")
        w.node_tree.links.new(bg.outputs[0], out.inputs[0])
    bg.inputs["Color"].default_value = (*color, 1.0)
    bg.inputs["Strength"].default_value = strength


def _light(kind, name, energy, color, pos, target, size=None):
    ld = bpy.data.lights.new(name, kind)
    ld.energy, ld.color = energy, color
    if size is not None and kind == "AREA":
        ld.size = size
    ob = bpy.data.objects.new(name, ld)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = pos
    ob.rotation_euler = (target - pos).to_track_quat("-Z", "Y").to_euler()
    return ob


def _sun(name, energy, color, elev_deg, azim_dir):
    d = Vector((azim_dir.x * math.cos(math.radians(elev_deg)), azim_dir.y * math.cos(math.radians(elev_deg)),
                math.sin(math.radians(elev_deg))))
    return _light("SUN", name, energy, color, d * 10, Vector((0, 0, 0)))


def light_keep(c, fwd, H):
    """変えない（既定）。"""


def light_day(c, fwd, H):
    """昼：白っぽい太陽と明るい空。"""
    _world((0.55, 0.65, 0.8), 0.35, look=(0.2, 0.46, 0.95, 1.3))
    _sun("Rule_Sun", 2.5, (1.0, 0.96, 0.9), 55, (fwd + Vector((fwd.y, -fwd.x, 0))).normalized())


def light_dusk(c, fwd, H):
    """夕方：低いオレンジの太陽、暗めの青い空。"""
    _world((0.25, 0.3, 0.5), 0.35, look=(0.8, 0.45, 0.32, 0.8))
    _sun("Rule_Sun", 3.0, (1.0, 0.55, 0.25), 8, Vector((fwd.y, -fwd.x, 0)))


def light_night(c, fwd, H):
    """夜：弱い青の月明かり。たいまつなど既存の明かりが目立つ。"""
    _world((0.05, 0.07, 0.15), 0.08)
    _sun("Rule_Moon", 0.4, (0.6, 0.7, 1.0), 40, (fwd - Vector((fwd.y, -fwd.x, 0))).normalized())


def light_dramatic(c, fwd, H):
    """劇的：横からの強いキーライトと後ろからの縁取り、周りは暗く。"""
    _world((0.02, 0.02, 0.03), 0.05)
    side = Vector((fwd.y, -fwd.x, 0))
    t = c + Vector((0, 0, 0.7 * H))
    key = _light("AREA", "Rule_Key", 90 * H * H, (1.0, 0.9, 0.8), t + (side * 1.2 + fwd * 0.8) * 2.0 * H + Vector((0, 0, 0.8 * H)), t, 0.6 * H)
    rim = _light("AREA", "Rule_Rim", 160 * H * H, (0.7, 0.8, 1.0), t + (-fwd * 1.5 - side * 0.5) * 2.0 * H + Vector((0, 0, 0.6 * H)), t, 0.4 * H)
    # in mist or fog these lamps stand inside the air and showed as a bright square behind the character
    # (機能紹介 2026-10-11): they light the air only a little
    key.data.volume_factor = rim.data.volume_factor = 0.1


LIGHTS = {"keep": light_keep, "day": light_day, "dusk": light_dusk, "night": light_night, "dramatic": light_dramatic}


# ---------------------------------------------------------------- grade rules (色味, over the finished picture)
# One group in the compositor (post_group): saturation -> multiply by a tint -> exposure. A rule returns the knobs it changes.
# The picture is still scene-linear there (before AgX), so a tint is a plain multiply and never above 1.

GRADE0 = {"sat": 1.0, "tint": (1.0, 1.0, 1.0), "exposure": 0.0}


def grade_normal():
    """そのまま（既定）。"""
    return {}


def grade_warm():
    """暖色：青を引いてオレンジに寄せる。"""
    return {"sat": 1.05, "tint": (1.0, 0.88, 0.7), "exposure": 0.15}


def grade_cool():
    """寒色：赤を引いて青に寄せ、少し色を抜く。"""
    return {"sat": 0.8, "tint": (0.72, 0.88, 1.0), "exposure": 0.2}


def grade_sea():
    """海の色：赤を落として青緑に寄せる。"""
    return {"sat": 0.95, "tint": (0.62, 0.95, 1.08), "exposure": 0.15}


def grade_sepia():
    """セピア：色を抜いてから茶色に染める。"""
    return {"sat": 0.0, "tint": (1.0, 0.8, 0.55), "exposure": 0.3}


def grade_mono():
    """モノクロ：色を完全に抜く。"""
    return {"sat": 0.0}


GRADES = {"normal": grade_normal, "warm": grade_warm, "cool": grade_cool, "sea": grade_sea, "sepia": grade_sepia, "mono": grade_mono}


# ---------------------------------------------------------------- air rules (空気, a box of volume around the character)
# One box of volume around the character (AIR_BOX). "depth" is how much of the light is lost over one body
# height H (optical depth per H), so the same word looks the same on a 40-unit and on a 1.7-unit character.
# "ambient" is the color deep air ends at when no light reaches it (a dark cave still shows its fog).

AIR0 = {"depth": 0.0, "color": (0.8, 0.85, 0.9), "anisotropy": 0.0, "ambient": (0.03, 0.04, 0.055)}


def air_clear(H):
    """何もない（既定）。"""
    return {}


def air_mist(H):
    """薄いもや：カメラの距離（約2.7H）で1割ほどかすむ。"""
    return {"depth": 0.04, "anisotropy": 0.3}


def air_fog(H):
    """濃い霧：カメラの距離で人物が3割かすみ、背景は沈む。"""
    return {"depth": 0.13, "anisotropy": 0.3}


def air_water(H):
    """水の中：カメラの距離で2割ほど青くかすみ、遠くは青に沈む。光の筋は _shafts()。"""
    return {"depth": 0.09, "color": (0.18, 0.62, 0.85), "anisotropy": 0.2, "ambient": (0.004, 0.05, 0.09)}


AIRS = {"clear": air_clear, "mist": air_mist, "fog": air_fog, "water": air_water}
RULES = {"light": LIGHTS, "grade": GRADES, "air": AIRS}


# ---------------------------------------------------------------- reset

def _drop_action(idb):
    """Remove the keys this layer put on a datablock (only when the action is ours)."""
    ad = getattr(idb, "animation_data", None)
    if ad and ad.action and ad.action.name.startswith(PREFIX):
        act = ad.action
        idb.animation_data_clear()
        if act.users == 0:
            bpy.data.actions.remove(act)


def reset():
    """Back to the scene's own look before the words are applied: the clip .blend is saved with them in it,
    so a second pass (apply_shots.py, --reshoot) would stack suns, and "keep" could not undo a darkened sky."""
    sc = bpy.context.scene
    for o in [o for o in bpy.data.objects if o.name.startswith(PREFIX)]:
        data = o.data
        _drop_action(o)
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            _drop_action(data)
            (bpy.data.lights if isinstance(data, bpy.types.Light) else bpy.data.meshes).remove(data)
    for m in [m for m in bpy.data.materials if m.name.startswith(PREFIX) and m.users == 0]:
        _drop_action(m.node_tree)
        bpy.data.materials.remove(m)
    w, bg = _background()
    if bg is not None:
        _drop_action(w.node_tree)
        nt = w.node_tree
        if nt.nodes.get(SKY + "Mix") is not None:  # the camera's own sky: back to the plain background
            out = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
            nt.links.new(bg.outputs[0], out.inputs["Surface"])
            for name in ("Mix", "Look", "Path"):
                nt.nodes.remove(nt.nodes[SKY + name])
        if "rule_orig" in w:
            r, g, b, k = w["rule_orig"]
            bg.inputs["Color"].default_value = (r, g, b, 1.0)
            bg.inputs["Strength"].default_value = k
        else:
            w["rule_orig"] = [*bg.inputs["Color"].default_value[:3], bg.inputs["Strength"].default_value]
    for o in bpy.data.objects:  # the file's own lamps, dimmed under water (_apply_air)
        if o.type == "LIGHT" and "rule_lamp" in o.data:
            o.data.volume_factor, o.data.diffuse_factor = o.data["rule_lamp"]
            del o.data["rule_lamp"]
    if "rule_eevee" in sc:
        for k, v in sc["rule_eevee"].items():
            setattr(sc.eevee, k, bool(v) if isinstance(getattr(sc.eevee, k), bool) else v)
        del sc["rule_eevee"]
    g = sc.compositing_node_group
    if g is not None and g.name.startswith(GRADE_GROUP):
        sc.compositing_node_group = bpy.data.node_groups.get(sc.get("rule_comp", ""))  # the file's own, if it had one
        _drop_action(g)
        bpy.data.node_groups.remove(g)


# ---------------------------------------------------------------- the three channels

def _key(owner, prop, value, frame, idb):
    """Set a value, and key it when the channel changes during the clip. An action this creates is named
    "Rule_...", so reset() can tell it from the file's own animation."""
    setattr(owner, prop, value)
    if frame is None:
        return
    fresh = idb.animation_data is None or idb.animation_data.action is None
    owner.keyframe_insert(prop, frame=frame)
    if fresh:
        idb.animation_data.action.name = PREFIX + idb.name


def _apply_light(words, c, fwd, H):
    """Every light word used is built once; returns set(word, frame). A light of another word than the current
    one stays in the scene with energy 0, so a change is a cross-fade of energies and of the sky."""
    w, bg = _background()
    orig = (*bg.inputs["Color"].default_value[:3], bg.inputs["Strength"].default_value) if bg else (0.0, 0.0, 0.0, 0.0)
    global _LOOK
    built = {}
    for word in words:
        before = {o.name for o in bpy.data.objects}
        _LOOK = None
        LIGHTS[word](c, fwd, H)
        made = [o for o in bpy.data.objects if o.name not in before]
        for o in made:
            o.name = f"{PREFIX}{word}_{o.name[len(PREFIX):]}"  # two words may both add a "Rule_Sun"
        w, bg = _background()
        sky = (*bg.inputs["Color"].default_value[:3], bg.inputs["Strength"].default_value) if bg else orig
        built[word] = {"lights": [(o.data, o.data.energy) for o in made], "sky": sky, "look": _LOOK or sky}
        if bg:
            bg.inputs["Color"].default_value, bg.inputs["Strength"].default_value = (*orig[:3], 1.0), orig[3]
    look_bg = None
    if bg and any(b["look"] != b["sky"] for b in built.values()):
        # the camera looks at its own background, everything else is lit by the first one
        nt = w.node_tree
        look_bg, mix, path = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeMixShader"), nt.nodes.new("ShaderNodeLightPath")
        look_bg.name, mix.name, path.name = SKY + "Look", SKY + "Mix", SKY + "Path"
        out = next(n for n in nt.nodes if n.type == "OUTPUT_WORLD")
        nt.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
        nt.links.new(bg.outputs[0], mix.inputs[1])
        nt.links.new(look_bg.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])

    def set_(word, frame):
        for wd, b in built.items():
            for ld, e in b["lights"]:
                _key(ld, "energy", e if wd == word else 0.0, frame, ld)
        if bg:
            r, g, b_, k = built[word]["sky"]
            _key(bg.inputs["Color"], "default_value", (r, g, b_, 1.0), frame, w.node_tree)
            _key(bg.inputs["Strength"], "default_value", k, frame, w.node_tree)
        if look_bg is not None:
            r, g, b_, k = built[word]["look"]
            _key(look_bg.inputs["Color"], "default_value", (r, g, b_, 1.0), frame, w.node_tree)
            _key(look_bg.inputs["Strength"], "default_value", k, frame, w.node_tree)
    return set_


def post_group():
    """The one compositor group everything laid over the finished picture goes through, made on first use:
    saturation -> multiply by a tint -> exposure (the grade) -> mix to white (the flash effect, fx_rules.py)
    -> mix to black (fades, edit_rules.py).
    Returns (the group, {"sat", "tint", "exposure", "flash", "fade": the socket to set or key})."""
    sc = bpy.context.scene
    t = sc.compositing_node_group
    if t is None or not t.name.startswith(GRADE_GROUP):
        sc["rule_comp"] = t.name if t else ""
        t = bpy.data.node_groups.new(GRADE_GROUP, "CompositorNodeTree")
        t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        rl, sat = t.nodes.new("CompositorNodeRLayers"), t.nodes.new("CompositorNodeHueSat")
        tint, exp, fade = t.nodes.new("ShaderNodeMix"), t.nodes.new("CompositorNodeExposure"), t.nodes.new("ShaderNodeMix")
        flash = t.nodes.new("ShaderNodeMix")
        out = t.nodes.new("NodeGroupOutput")
        rl.scene = sc
        sat.name, tint.name, exp.name, fade.name, flash.name = "sat", "tint", "exposure", "fade", "flash"
        flash.data_type, flash.blend_type = "RGBA", "MIX"
        flash_in = _mix_in(flash)
        flash_in["Factor_Float"].default_value = 0.0
        flash_in["B_Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
        fade.data_type, fade.blend_type = "RGBA", "MIX"
        tint_in, fade_in = _mix_in(tint), _mix_in(fade)
        tint_in["Factor_Float"].default_value = 1.0
        fade_in["Factor_Float"].default_value = 0.0
        fade_in["B_Color"].default_value = (0.0, 0.0, 0.0, 1.0)
        t.links.new(rl.outputs["Image"], sat.inputs["Image"])
        t.links.new(sat.outputs["Image"], tint_in["A_Color"])
        t.links.new(tint.outputs[2], exp.inputs["Image"])  # outputs: float, vector, color, rotation
        t.links.new(exp.outputs["Image"], flash_in["A_Color"])
        t.links.new(flash.outputs[2], fade_in["A_Color"])
        t.links.new(fade.outputs[2], out.inputs[0])
        sc.compositing_node_group = t
        sc.render.use_compositing = True
    return t, {"sat": t.nodes["sat"].inputs["Saturation"], "tint": _mix_in(t.nodes["tint"])["B_Color"],
               "exposure": t.nodes["exposure"].inputs["Exposure"], "flash": _mix_in(t.nodes["flash"])["Factor_Float"],
               "fade": _mix_in(t.nodes["fade"])["Factor_Float"]}


def _mix_in(mix):
    return {i.identifier: i for i in mix.inputs}  # "Factor", "A" and "B" exist once per data type


def _apply_grade(words):
    if set(words) == {"normal"}:
        return lambda word, frame: None
    t, sock = post_group()

    def set_(word, frame):
        g = {**GRADE0, **GRADES[word]()}
        _key(sock["sat"], "default_value", g["sat"], frame, t)
        _key(sock["tint"], "default_value", (*g["tint"], 1.0), frame, t)
        _key(sock["exposure"], "default_value", g["exposure"], frame, t)
    return set_


def _apply_air(words, c, H):
    if set(words) == {"clear"}:
        return lambda word, frame: None  # no volume at all: EEVEE skips the volume pass
    sc = bpy.context.scene
    # A box around the character, not a volume on the world: a world volume has no end, so no sun and no
    # sky light got through it (2026-10-11: fog looked the same under day, dusk and night).
    mesh = bpy.data.meshes.new(AIR_NAME)
    lo, hi = Vector((-AIR_BOX[0] * H, -AIR_BOX[0] * H, -AIR_BOX[1] * H)), Vector((AIR_BOX[0] * H, AIR_BOX[0] * H, AIR_BOX[2] * H))
    vs = [(x, y, z) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    mesh.from_pydata(vs, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    box = bpy.data.objects.new(AIR_NAME, mesh)
    box.location = c
    box.display_type = "WIRE"
    box.hide_select = True
    sc.collection.objects.link(box)
    mat = bpy.data.materials.new(AIR_NAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    vol, out = nt.nodes.new("ShaderNodeVolumePrincipled"), nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(vol.outputs[0], out.inputs["Volume"])
    mesh.materials.append(mat)
    if "water" in words:
        # a studio lamp of the file's own stands inside the water: a glowing square in the picture and a bright pool on the sand
        for o in bpy.data.objects:
            if o.type == "LIGHT" and o.data.type != "SUN" and not o.name.startswith(PREFIX):
                o.data["rule_lamp"] = [o.data.volume_factor, o.data.diffuse_factor]
                o.data.volume_factor, o.data.diffuse_factor = 0.0, 0.02
    # the default range ends 100 units from the camera: on a 40-unit character the air would stop behind it
    sc["rule_eevee"] = {k: getattr(sc.eevee, k) for k in EEVEE_KEYS}
    sc.eevee.use_volume_custom_range = True
    sc.eevee.volumetric_start, sc.eevee.volumetric_end = 0.02 * H, 2.5 * AIR_BOX[0] * H

    def set_(word, frame):
        a = {**AIR0, **AIRS[word](H)}
        _key(vol.inputs["Density"], "default_value", a["depth"] / H, frame, nt)
        _key(vol.inputs["Color"], "default_value", (*a["color"], 1.0), frame, nt)
        _key(vol.inputs["Anisotropy"], "default_value", a["anisotropy"], frame, nt)
        # the air's own faint glow: with emission = ambient x density, deep air ends at the ambient color
        _key(vol.inputs["Emission Strength"], "default_value", a["depth"] / H, frame, nt)
        _key(vol.inputs["Emission Color"], "default_value", (*a["ambient"], 1.0), frame, nt)
    return set_


SHAFT = {"night": 0.2, "dusk": 0.6, "dramatic": 0.6}  # how bright the shafts of light are under a light word (else 1)


def _shafts(st, path, H, f0):
    """Shafts of light from the surface, standing along the path while the air is "water". Tapered open tubes that
    only glow, clear at the rim and toward the floor: a lamp in the volume gave noise, not a shaft."""
    if all(w != "water" for _a, _d, w in st["air"]):
        return
    import bmesh
    rnd = random.Random(7)
    mat = bpy.data.materials.new(PREFIX + "Shaft")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    new, link = nt.nodes.new, nt.links.new
    geo, sep, ramp, edge, soft, mul, amount, emit, clear, add, out = (new(k) for k in (
        "ShaderNodeTexCoord", "ShaderNodeSeparateXYZ", "ShaderNodeMath", "ShaderNodeLayerWeight", "ShaderNodeMath",
        "ShaderNodeMath", "ShaderNodeMath", "ShaderNodeEmission", "ShaderNodeBsdfTransparent", "ShaderNodeAddShader",
        "ShaderNodeOutputMaterial"))
    ramp.operation, ramp.inputs[1].default_value = "POWER", 1.5
    soft.operation, soft.inputs[1].default_value = "POWER", 3.0
    mul.operation = amount.operation = "MULTIPLY"
    inv = new("ShaderNodeMath")
    inv.operation, inv.inputs[0].default_value = "SUBTRACT", 1.0
    link(geo.outputs["Generated"], sep.inputs[0])
    link(sep.outputs["Z"], ramp.inputs[0])
    link(edge.outputs["Facing"], inv.inputs[1])
    link(inv.outputs[0], soft.inputs[0])
    link(ramp.outputs[0], mul.inputs[0])
    link(soft.outputs[0], mul.inputs[1])
    link(mul.outputs[0], amount.inputs[0])
    link(amount.outputs[0], emit.inputs["Strength"])
    emit.inputs["Color"].default_value = (0.45, 0.85, 1.0, 1.0)
    link(emit.outputs[0], add.inputs[0])
    link(clear.outputs[0], add.inputs[1])
    link(add.outputs[0], out.inputs["Surface"])
    mat.surface_render_method = "BLENDED"

    def word(ch, f):  # the word a channel has reached at a frame
        return [w for a, d, w in st[ch] if a + d <= f][-1]
    frames = sorted({x for ch in ("air", "light") for a, d, _w in st[ch] for x in (max(0, a - (0 if d else 1)), a + d)})
    for f in frames:
        v = 0.45 * SHAFT.get(word("light", f), 1.0) if word("air", f) == "water" else 0.0
        _key(amount.inputs[1], "default_value", v, f0 + f if len(frames) > 1 else None, nt)
    spots = []
    for _ in range(400):
        q, a, r = rnd.choice(path), rnd.uniform(0, math.tau), rnd.uniform(3.4, 9.0) * H  # clear of a camera 3 H away
        p = Vector((q.x + r * math.cos(a), q.y + r * math.sin(a), q.z))
        if len(spots) < 40 and all((p - o).length > 2.2 * H for o in spots) \
                and min(math.hypot(p.x - o.x, p.y - o.y) for o in path[::10]) > 3.3 * H:
            spots.append(p)
    for i, p in enumerate(spots):
        mesh = bpy.data.meshes.new(PREFIX + f"Shaft{i:02d}")
        bm = bmesh.new()
        w = rnd.uniform(0.25, 0.7) * H
        bmesh.ops.create_cone(bm, cap_ends=False, segments=24, radius1=1.5 * w, radius2=0.8 * w, depth=7.5 * H)
        bm.to_mesh(mesh)
        bm.free()
        mesh.materials.append(mat)
        for poly in mesh.polygons:
            poly.use_smooth = True
        ob = bpy.data.objects.new(PREFIX + f"Shaft{i:02d}", mesh)
        ob.location, ob.rotation_euler = p + Vector((0, 0, 3.2 * H)), (0.22, 0.12, 0.0)
        ob.visible_shadow = False
        bpy.context.scene.collection.objects.link(ob)


# ---------------------------------------------------------------- entry point

def normalize(spec):
    """Unknown or missing words fall back to the defaults, so a bad plan never stops the render."""
    sn = spec.get("scenery") or {"light": spec.get("light")}
    out = {ch: sn.get(ch) if sn.get(ch) in rules else scenery_vocab.DEFAULT[ch] for ch, rules in RULES.items()}
    out["change"] = []
    for c in sorted(sn.get("change") or [], key=lambda x: float(x.get("start", 0))):
        n = {"start": float(c.get("start", 0)), "sec": max(0.0, float(c.get("sec", 0)))}
        n.update({ch: c[ch] for ch, rules in RULES.items() if c.get(ch) in rules})
        if len(n) > 2:
            out["change"].append(n)
    return out


def steps(sn, ch, fps):
    """One channel as [(frame offset, transition frames, word)]; the first entry is the state at the start.
    A change that starts before the last one has finished waits for it (no jump in the middle of a fade)."""
    out, free = [(0, 0, sn[ch])], None
    for c in sn["change"]:
        if ch not in c or c[ch] == out[-1][2]:
            continue
        a, d = int(round(c["start"] * fps)), int(round(c["sec"] * fps))
        a = a if free is None else max(a, free)
        out.append((a, d, c[ch]))
        free = a + max(d, 1)
    return out


def _run(st, f0, set_):
    if len(st) == 1:
        return set_(st[0][2], None)
    for (_, _, prev), (a, d, word) in zip(st, st[1:]):
        set_(prev, f0 + a - (0 if d else 1))  # a cut: the old word on the frame before
        set_(word, f0 + a + d)


def _follow(path):
    """An empty that moves as the character does (path: its smoothed hips per frame). The lamps a light word
    stands around the character and the box of air are parented to it: in a long clip the character walks away
    from where they were put (機能紹介 2026-10-11, one 126 s clip: the dramatic lamps were left 50 s behind)."""
    sc = bpy.context.scene
    ob = bpy.data.objects.new(PREFIX + "Follow", None)
    sc.collection.objects.link(ob)
    step = max(1, int(sc.render.fps / 5))
    for i in sorted(set(range(0, len(path), step)) | {len(path) - 1}):
        ob.location = path[i] - path[0]
        ob.keyframe_insert("location", frame=sc.frame_start + i)
    for layer in ob.animation_data.action.layers:
        for strip in layer.strips:
            for cb in strip.channelbags:
                for fc in cb.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "LINEAR"
    return ob


def apply(spec, c, fwd, H, path=None):
    """c: where the character stands at the start, fwd: the way it faces, H: its height, path: where it is at
    every frame (the things placed around it then move with it). Returns a log line."""
    for ch, rules in RULES.items():
        assert set(rules) == set(scenery_vocab.CHANNELS[ch]), f"scenery_vocab.py and the {ch} rules differ"
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    sn = normalize(spec)  # the caller has reset the scene (camera_rules.apply: the stage is built before this)
    st = {ch: steps(sn, ch, fps) for ch in RULES}
    before = {o.name for o in bpy.data.objects}  # the stage's own lamps and meshes stay where they are
    used = {ch: list(dict.fromkeys(x[2] for x in st[ch])) for ch in RULES}
    _run(st["light"], sc.frame_start, _apply_light(used["light"], c, fwd, H))
    _run(st["grade"], sc.frame_start, _apply_grade(used["grade"]))
    _run(st["air"], sc.frame_start, _apply_air(used["air"], c, H))
    around = [o for o in bpy.data.objects if o.name.startswith(PREFIX) and o.name not in before and (
        o.type == "MESH" or (o.type == "LIGHT" and o.data.type != "SUN"))]
    if path and around and max((p - path[0]).length for p in path[::15]) > 0.5 * H:
        follow = _follow(path)
        for o in around:
            o.parent = follow
    _shafts(st, path or [c], H, sc.frame_start)  # after the follow: they stand still as the character passes
    return " ".join(f"{ch} " + " -> ".join(w if i == 0 else f"{w}@{a / fps:.1f}s+{d / fps:.1f}s"
                                           for i, (a, d, w) in enumerate(st[ch])) for ch in RULES)
