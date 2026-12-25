"""Cast state rules (キャストの材質の状態): stone, half-transparent, glowing; per beat.

Called by camera_rules.apply() after the scenery:
    cast_rules.apply(arm, spec, ground, H)
spec (written by script2video.write_shots; seconds are of the video):
    {"cast": {"state": "stone", "change": [{"start": 5.0, "state": "normal"}]},
     "effects": [{"kind": "unstone", "start": 5.0, "sec": 2.0}]}      (the sweeps are read here, see below)

One mixing point for every material of the character (演出の層/README.md「重ねる順番」2): the node group
"Rule_Cast" sits between each material's own shader and its output, in this order:
    the material -> mixed to a solid look (stone or moulded plastic) where the mask says so
                 -> mixed to transparent (ghost) -> plus emission (glow)
One state = one word in cast_vocab.py + one function here returning the group's knobs (see CAST0).
A state changes with a cut at the start of its beat. The effects "unstone" / "petrify" (fx_rules.py) turn the cut
into a sweep: the stone mask is a height (the "front") with noise, and the effect moves the front from the feet up.
Character-specific: materials listed in character.json "cast": {"exclude_materials": [...]} are left alone.
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cast_vocab  # noqa: E402
import scenery_rules  # noqa: E402

GROUP = scenery_rules.PREFIX + "Cast"
SWEEPS = {"unstone": 0.0, "petrify": 1.0}  # effect -> "below": 0 = stone above the front (it melts from the feet), 1 = stone below it
FRONT_ALL, FRONT_LO, FRONT_HI = -1.0, -0.1, 1.2  # the front in body heights above the ground; FRONT_ALL: everything is above it
LIGHT_OFF = -20.0  # exposure stops for the character's own lights while it is stone
CAST0 = {"stone": 0.0, "plastic": 0.0, "ghost": 0.0, "glow": 0.0, "lights": 1.0}


def state_normal():
    """そのまま（既定）。"""
    return {}


def state_stone():
    """石像：全部の材質を石に、持っている明かりを消す。"""
    return {"stone": 1.0, "lights": 0.0}


def state_plamo():
    """プラモデル風：石と同じ混ぜ口を、つやのある灰色のプラスチックに切り替える（2026-10-11、スマホの付箋
    「プラモ風のスタイルから始めて」から）。境目の動かし方は石と同じなので、unstone / petrify がそのまま効く。"""
    return {"stone": 1.0, "plastic": 1.0, "lights": 0.0}


def state_ghost():
    """半透明：6割透ける。"""
    return {"ghost": 0.6}


def state_glow():
    """光をまとう：淡い金色の発光を足す。"""
    return {"glow": 0.15}


STATES = {"normal": state_normal, "stone": state_stone, "plamo": state_plamo, "ghost": state_ghost, "glow": state_glow}


# ---------------------------------------------------------------- the group

def _group(ground, H):
    g = bpy.data.node_groups.new(GROUP, "ShaderNodeTree")
    g.interface.new_socket("Shader", in_out="INPUT", socket_type="NodeSocketShader")
    g.interface.new_socket("Shader", in_out="OUTPUT", socket_type="NodeSocketShader")
    N, L = g.nodes.new, g.links.new
    gin, gout = N("NodeGroupInput"), N("NodeGroupOutput")

    def value(name, v):
        n = N("ShaderNodeValue")
        n.name = n.label = name
        n.outputs[0].default_value = v
        return n

    def math(op, a, b=None):
        n = N("ShaderNodeMath")
        n.operation = op
        for sock, x in zip(n.inputs, (a, b)):
            if x is None:
                continue
            if isinstance(x, (int, float)):
                sock.default_value = x
            else:
                L(x, sock)
        return n.outputs[0]

    stone, front, below = value("stone", 0.0), value("front", FRONT_ALL), value("below", 0.0)
    plastic = value("plastic", 0.0)  # which solid look the "stone" slot shows: 0 = stone, 1 = moulded plastic
    ghost, glow = value("ghost", 0.0), value("glow", 0.0)
    # mask: 1 where the surface is stone. height above the ground in body heights, with noise so the front is ragged
    geo, sep, noise = N("ShaderNodeNewGeometry"), N("ShaderNodeSeparateXYZ"), N("ShaderNodeTexNoise")
    L(geo.outputs["Position"], sep.inputs[0])
    L(geo.outputs["Position"], noise.inputs["Vector"])
    noise.inputs["Scale"].default_value = 6.0 / H
    zrel = math("DIVIDE", math("SUBTRACT", sep.outputs["Z"], ground), H)
    zrel = math("ADD", zrel, math("MULTIPLY", math("SUBTRACT", noise.outputs[0], 0.5), 0.25))
    above = math("GREATER_THAN", zrel, front.outputs[0])
    side = math("ABSOLUTE", math("SUBTRACT", above, below.outputs[0]))  # below = 1 flips it
    mask = math("MULTIPLY", side, stone.outputs[0])
    # stone: grey, rough, a little mottled and bumpy
    bsdf, bump, ramp = N("ShaderNodeBsdfPrincipled"), N("ShaderNodeBump"), N("ShaderNodeMapRange")
    noise2 = N("ShaderNodeTexNoise")
    L(geo.outputs["Position"], noise2.inputs["Vector"])
    noise2.inputs["Scale"].default_value = 25.0 / H
    noise2.inputs["Detail"].default_value = 6.0
    L(noise2.outputs[0], ramp.inputs["Value"])
    ramp.inputs["To Min"].default_value, ramp.inputs["To Max"].default_value = 0.22, 0.5
    comb = N("ShaderNodeCombineColor")
    for i in range(3):
        L(ramp.outputs[0], comb.inputs[i])
    L(comb.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.92
    L(noise2.outputs[0], bump.inputs["Height"])
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.02 * H
    L(bump.outputs[0], bsdf.inputs["Normal"])
    mix_stone, mix_ghost, add, transp, emit = (N("ShaderNodeMixShader"), N("ShaderNodeMixShader"), N("ShaderNodeAddShader"),
                                               N("ShaderNodeBsdfTransparent"), N("ShaderNodeEmission"))
    toy, mix_solid = N("ShaderNodeBsdfPrincipled"), N("ShaderNodeMixShader")
    toy.inputs["Base Color"].default_value = (0.62, 0.63, 0.66, 1.0)
    toy.inputs["Roughness"].default_value = 0.28
    L(plastic.outputs[0], mix_solid.inputs[0]); L(bsdf.outputs[0], mix_solid.inputs[1]); L(toy.outputs[0], mix_solid.inputs[2])
    L(mask, mix_stone.inputs[0]); L(gin.outputs[0], mix_stone.inputs[1]); L(mix_solid.outputs[0], mix_stone.inputs[2])
    L(ghost.outputs[0], mix_ghost.inputs[0]); L(mix_stone.outputs[0], mix_ghost.inputs[1]); L(transp.outputs[0], mix_ghost.inputs[2])
    emit.inputs["Color"].default_value = (1.0, 0.85, 0.5, 1.0)
    # the glow is thinned by the ghost too, so a glowing ghost stays see-through
    L(math("MULTIPLY", glow.outputs[0], math("SUBTRACT", 1.0, ghost.outputs[0])), emit.inputs["Strength"])
    L(mix_ghost.outputs[0], add.inputs[0]); L(emit.outputs[0], add.inputs[1])
    L(add.outputs[0], gout.inputs[0])
    return g


def knobs():
    """The group's value sockets by name (fx_rules.py keys "front" and "below" for the sweeps). None when not built."""
    g = bpy.data.node_groups.get(GROUP)
    return (g, {n.name: n.outputs[0] for n in g.nodes if n.type == "VALUE"}) if g else (None, {})


def _materials(arm, exclude):
    import camera_rules
    mats = []
    for o in bpy.context.scene.objects:
        if o.type == "MESH" and camera_rules.belongs_to(o, arm):
            for m in o.data.materials:
                if m and m.use_nodes and m not in mats and m.name not in exclude:
                    mats.append(m)
    return mats


def _own_lights(arm):
    import camera_rules
    return [o for o in bpy.context.scene.objects if o.type == "LIGHT" and camera_rules.belongs_to(o, arm)]


def reset(arm):
    """Take the group out of every material again and give the lights their exposure back."""
    for m in bpy.data.materials:
        if not m.use_nodes:
            continue
        for n in [n for n in m.node_tree.nodes if n.type == "GROUP" and n.node_tree and n.node_tree.name.startswith(GROUP)]:
            src = n.inputs[0].links[0].from_socket if n.inputs[0].links else None
            dst = [l.to_socket for l in n.outputs[0].links]
            m.node_tree.nodes.remove(n)
            for d in dst:
                if src is not None:
                    m.node_tree.links.new(src, d)
    for g in [g for g in bpy.data.node_groups if g.name.startswith(GROUP)]:
        scenery_rules._drop_action(g)
        bpy.data.node_groups.remove(g)
    if "rule_cast_lights" in arm:
        for name, exposure in json.loads(arm["rule_cast_lights"]).items():
            ld = bpy.data.lights.get(name)
            if ld is not None:
                for fc in [fc for fc in _fcurves(ld) if fc.data_path == "exposure"]:
                    _remove_fc(ld, fc)
                ld.exposure = exposure
        del arm["rule_cast_lights"]


def _fcurves(idb):
    ad = idb.animation_data
    if not ad or not ad.action:
        return []
    act = ad.action
    if hasattr(act, "fcurves") and len(act.fcurves):
        return list(act.fcurves)
    return [fc for layer in getattr(act, "layers", []) for strip in layer.strips for cb in strip.channelbags for fc in cb.fcurves]


def _remove_fc(idb, fc):
    for layer in idb.animation_data.action.layers:  # the light's own action (its flicker) stays, only our curve goes
        for strip in layer.strips:
            for cb in strip.channelbags:
                if any(x == fc for x in cb.fcurves):
                    cb.fcurves.remove(fc)
                    return


# ---------------------------------------------------------------- entry point

def normalize(spec):
    c = spec.get("cast") or {}
    out = {"state": c.get("state") if c.get("state") in STATES else cast_vocab.DEFAULT, "change": []}
    for x in sorted(c.get("change") or [], key=lambda x: float(x.get("start", 0))):
        if x.get("state") in STATES:
            out["change"].append({"start": float(x.get("start", 0)), "state": x["state"]})
    return out


def apply(arm, spec, ground, H, character=None):
    """ground: the floor's height under the character, H: its height. Returns a log line ("" when all is normal)."""
    assert set(STATES) == set(cast_vocab.STATES), "cast_vocab.py and the state rules differ"
    reset(arm)
    cast = normalize(spec)
    sweeps = [e for e in spec.get("effects") or [] if e.get("kind") in SWEEPS]
    if cast["state"] == "normal" and not cast["change"] and not sweeps:
        return ""
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    f0, n = sc.frame_start, sc.frame_end - sc.frame_start + 1
    g = _group(ground, H)
    exclude = set(((character or {}).get("cast") or {}).get("exclude_materials") or [])
    for m in _materials(arm, exclude):
        out = next((x for x in m.node_tree.nodes if x.type == "OUTPUT_MATERIAL" and x.is_active_output), None)
        if out is None or not out.inputs["Surface"].links:
            continue
        src = out.inputs["Surface"].links[0].from_socket
        node = m.node_tree.nodes.new("ShaderNodeGroup")
        node.node_tree = g
        node.name = GROUP
        m.node_tree.links.new(src, node.inputs[0])
        m.node_tree.links.new(node.outputs[0], out.inputs["Surface"])
    # the knobs per frame: the state of the beat, and stone kept on while a sweep runs across the cut
    steps = [(0, cast["state"])] + [(int(round(c["start"] * fps)), c["state"]) for c in cast["change"]]
    per = []
    for i in range(n):
        k = {**CAST0, **STATES[[s for a, s in steps if a <= i][-1]]()}
        if any(e["start"] * fps <= i < (e["start"] + e["sec"]) * fps for e in sweeps):
            k["stone"] = 1.0
        per.append(k)
    _, socks = knobs()
    lights = _own_lights(arm)
    arm["rule_cast_lights"] = json.dumps({o.data.name: o.data.exposure for o in lights})
    changing = any(per[i] != per[0] for i in range(n))
    for i in range(n):
        if i and per[i] == per[i - 1] and (i == n - 1 or per[i + 1] == per[i]):
            continue  # only the frames on both sides of a cut are keyed
        frame = f0 + i if changing else None
        for name in ("stone", "plastic", "ghost", "glow"):
            scenery_rules._key(socks[name], "default_value", per[i][name], frame, g)
        for o in lights:
            base = json.loads(arm["rule_cast_lights"])[o.data.name]
            o.data.exposure = base if per[i]["lights"] else LIGHT_OFF
            if frame is not None:
                o.data.keyframe_insert("exposure", frame=frame)
    if changing:
        for idb in [g] + [o.data for o in lights]:
            for fc in _fcurves(idb):
                if idb == g or fc.data_path == "exposure":
                    for kp in fc.keyframe_points:
                        kp.interpolation = "CONSTANT"
    return "cast " + " -> ".join(s if i == 0 else f"{s}@{a / fps:.1f}s" for i, (a, s) in enumerate(steps))
