"""Effect rules (効果): things that happen at one moment, where the character is at that moment.

Called by camera_rules.apply() after the cast states:
    fx_rules.apply(spec, at)
spec["effects"] (written by script2video.write_shots; seconds are of the video):
    [{"kind": "sparkle", "start": 7.0, "sec": 2.5}]
at(frame) -> {"c": the hips, "ground": the floor's height, "H": the body height, "fwd": the facing} at that frame,
             and "arm" (the rig, for the hand bone) and "floor" (the floor the character stands on) for the spell words.

One effect = one word in fx_vocab.py + one function here: rule(e, f0, f1, at) with the effect's first and last
frame. Everything a rule adds is named "Rule_Fx..." (objects, lights, materials), so scenery_rules.reset() takes
it out again; what it keys on shared things (the cast group, the compositor group) goes with those.
Order of the layers (演出の層/README.md): effects add things after the materials, before the picture is graded.
"""
import math
import os
import random
import re
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cast_rules  # noqa: E402
import fx_vocab  # noqa: E402
import scenery_rules  # noqa: E402
import transform_rules  # noqa: E402

PREFIX = scenery_rules.PREFIX + "Fx_"


def _emissive(name, color, strength, alpha=1.0):
    """A material that only glows; returns (material, the strength socket, the alpha socket)."""
    m = bpy.data.materials.new(PREFIX + name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    emit, transp, mix, out = (nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeBsdfTransparent"),
                              nt.nodes.new("ShaderNodeMixShader"), nt.nodes.new("ShaderNodeOutputMaterial"))
    emit.inputs["Color"].default_value = (*color, 1.0)
    emit.inputs["Strength"].default_value = strength
    mix.inputs[0].default_value = alpha
    nt.links.new(transp.outputs[0], mix.inputs[1])
    nt.links.new(emit.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return m, emit.inputs["Strength"], mix.inputs[0]


def _ball(name, radius, mat, subdiv=1):
    import bmesh
    mesh = bpy.data.meshes.new(PREFIX + name)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=radius)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    for p in mesh.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(PREFIX + name, mesh)
    ob.visible_shadow = False
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _keys(owner, prop, pairs, idb=None):
    """pairs: [(frame, value)], linear in between."""
    for frame, value in pairs:
        setattr(owner, prop, value)
        owner.keyframe_insert(prop, frame=int(round(frame)))
    ad = (idb or owner.id_data).animation_data
    if ad and ad.action:
        for fc in cast_rules._fcurves(idb or owner.id_data):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"


def _appear(ob, f0, f1):
    """An effect object exists only while its effect runs."""
    for frame, hide in ((f0 - 1, True), (f0, False), (f1 + 1, True)):
        ob.hide_render = ob.hide_viewport = hide
        ob.keyframe_insert("hide_render", frame=frame)


# ---------------------------------------------------------------- the rules

def fx_unstone(e, f0, f1, at):
    """石が解ける：石の境目を足元から頭の上まで動かす（境目より上が石）。"""
    _sweep(e, f0, f1)


def fx_petrify(e, f0, f1, at):
    """石になる：石の境目を足元から頭の上まで動かす（境目より下が石）。"""
    _sweep(e, f0, f1)


def _sweep(e, f0, f1):
    g, socks = cast_rules.knobs()
    if g is None:
        return
    lo, hi, rest = cast_rules.FRONT_LO, cast_rules.FRONT_HI, cast_rules.FRONT_ALL
    for name, pairs in (("front", [(f0 - 1, rest), (f0, lo), (f1, hi), (f1 + 1, rest)]),
                        ("below", [(f0 - 1, 0.0), (f0, cast_rules.SWEEPS[e["kind"]]), (f1, cast_rules.SWEEPS[e["kind"]]), (f1 + 1, 0.0)])):
        for frame, v in pairs:
            scenery_rules._key(socks[name], "default_value", v, frame, g)
    for fc in cast_rules._fcurves(g):
        if any(n in fc.data_path for n in ('"front"', '"below"')):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"


def fx_lightning(e, f0, f1, at):
    """稲妻：高い位置からの青白い太陽の光が2回またたく。空も一瞬明るくなる。"""
    a = at(f0)
    side = Vector((a["fwd"].y, -a["fwd"].x, 0))
    sun = scenery_rules._sun(PREFIX + "Lightning", 0.0, (0.75, 0.85, 1.0), 60, (a["fwd"] * 0.4 + side).normalized())
    n = max(4, f1 - f0)
    _keys(sun.data, "energy", [(f0 - 1, 0.0), (f0, 9.0), (f0 + 0.25 * n, 0.5), (f0 + 0.4 * n, 6.0), (f1, 0.0)])


def fx_flash(e, f0, f1, at):
    """白フラッシュ：画面全体が白く飛んで戻る（描画後。色味のあと、暗転の前）。"""
    tree, socks = scenery_rules.post_group()
    for frame, v in ((f0 - 1, 0.0), (f0 + 1, 1.0), (f1, 0.0)):
        scenery_rules._key(socks["flash"], "default_value", v, frame, tree)


def fx_sparkle(e, f0, f1, at, count=28):
    """光の粒：人物のまわりを小さな光が回りながら舞い上がり、ふっと消える。"""
    a = at(f0)
    H, rnd = a["H"], random.Random(f0)
    mat, _strength, _alpha = _emissive("Sparkle", (1.0, 0.85, 0.45), 30.0)
    lamp = scenery_rules._light("POINT", PREFIX + "SparkleLight", 0.0, (1.0, 0.85, 0.5), a["c"] + Vector((0, 0, 0.3 * H)), a["c"])
    lamp.data.shadow_soft_size = 0.2 * H
    peak = 60.0 * H * H
    _keys(lamp.data, "energy", [(f0 - 1, 0.0), (f0 + 0.3 * (f1 - f0), peak), (f1, 0.0)])
    for i in range(count):
        ob = _ball(f"Sparkle{i:02d}", 0.012 * H * rnd.uniform(0.7, 1.5), mat)
        ang, r, z0 = rnd.uniform(0, math.tau), rnd.uniform(0.35, 0.6) * H, rnd.uniform(0.0, 0.5) * H
        t0 = f0 + rnd.uniform(0.0, 0.35) * (f1 - f0)
        t1 = min(f1, t0 + rnd.uniform(0.45, 0.65) * (f1 - f0))
        steps = 6
        for k in range(steps + 1):
            u = k / steps
            p = Vector((math.cos(ang + 2.2 * u) * r * (1 - 0.3 * u), math.sin(ang + 2.2 * u) * r * (1 - 0.3 * u),
                        z0 + (0.2 + 0.9 * u) * H))
            ob.location = Vector((a["c"].x, a["c"].y, a["ground"])) + p
            ob.keyframe_insert("location", frame=int(round(t0 + (t1 - t0) * u)))
            s = math.sin(math.pi * min(1.0, u * 1.15)) ** 0.5 if u < 1 else 0.0
            ob.scale = (s, s, s)
            ob.keyframe_insert("scale", frame=int(round(t0 + (t1 - t0) * u)))
        _appear(ob, int(t0), int(t1))


BUBBLES = {"small": 14, "medium": 30, "large": 90}


def fx_bubbles(e, f0, f1, at):
    """泡：人物のまわりから丸い泡が左右にゆれながら上がり、上で消える。縁だけが光る透明な玉。"""
    H, rnd = at(f0)["H"], random.Random(f0)
    mat, _strength, alpha = _emissive("Bubble", (0.75, 0.95, 1.0), 1.1)
    nt = mat.node_tree
    edge, power, floor = nt.nodes.new("ShaderNodeLayerWeight"), nt.nodes.new("ShaderNodeMath"), nt.nodes.new("ShaderNodeMath")
    power.operation, power.inputs[1].default_value = "POWER", 2.0
    floor.operation, floor.inputs[1].default_value = "ADD", 0.1
    nt.links.new(edge.outputs["Facing"], power.inputs[0])
    nt.links.new(power.outputs[0], floor.inputs[0])
    nt.links.new(floor.outputs[0], alpha)
    mat.surface_render_method = "BLENDED"
    span = f1 - f0
    for i in range(BUBBLES.get(e.get("size"), BUBBLES["medium"])):
        ob = _ball(f"Bubble{i:02d}", 0.022 * H * rnd.uniform(0.4, 1.0) ** 2 * rnd.choice((1.0, 1.0, 1.8)), mat, subdiv=3)
        t0 = f0 + rnd.uniform(0.0, 0.5) * span
        t1 = min(f1, t0 + rnd.uniform(0.4, 0.5) * span)
        a = at(int(t0))  # where the character is when this one leaves it
        ang, r = rnd.uniform(0, math.tau), rnd.uniform(0.2, 0.65) * H
        base = Vector((a["c"].x + r * math.cos(ang), a["c"].y + r * math.sin(ang), a["ground"] + rnd.uniform(0.2, 0.9) * H))
        phase, rise = rnd.uniform(0, math.tau), rnd.uniform(0.9, 1.5) * H
        for k in range(9):
            u = k / 8
            f = int(round(t0 + (t1 - t0) * u))
            ob.location = base + Vector((0.04 * H * math.sin(phase + 9 * u), 0.04 * H * math.cos(phase + 7 * u), rise * u))
            s = min(1.0, 0.3 + 4 * u) if u < 1 else 0.0
            ob.scale = (s, s, s * 0.9)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=f)
        _appear(ob, int(t0), int(t1))


def fx_dust(e, f0, f1, at, count=18):
    """土煙：足元から土ぼこりの玉が外へ広がりながら膨らみ、薄れて消える。"""
    a = at(f0)
    H, rnd = a["H"], random.Random(f0)
    mat, _strength, alpha = _emissive("Dust", (0.55, 0.47, 0.38), 0.35, alpha=0.0)
    _keys(alpha, "default_value", [(f0 - 1, 0.0), (f0 + 2, 0.35), (f1, 0.0)], mat.node_tree)
    base = Vector((a["c"].x, a["c"].y, a["ground"]))
    for i in range(count):
        ob = _ball(f"Dust{i:02d}", 0.09 * H * rnd.uniform(0.6, 1.4), mat, subdiv=2)
        ang = math.tau * (i + rnd.uniform(-0.3, 0.3)) / count
        d = Vector((math.cos(ang), math.sin(ang), 0))
        for u in (0.0, 0.35, 1.0):
            ob.location = base + d * H * rnd.uniform(0.7, 1.1) * (0.12 + 0.45 * u ** 0.6) + Vector((0, 0, H * (0.05 + 0.18 * u)))
            s = 0.4 + 1.6 * u ** 0.7
            ob.scale = (s, s, s * 0.7)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=int(round(f0 + (f1 - f0) * u)))
        _appear(ob, f0, f1)


# ---------------------------------------------------------------- spells (the words spell_rules.py adds)

# per size: the magic circle's radius and the ball's size (x body height), particles, the flash's peak, how far the ball flies
SIZE = {"small": {"circle": 0.42, "ball": 0.045, "count": 22, "flash": 0.3, "fly": 2.2},
        "medium": {"circle": 0.55, "ball": 0.065, "count": 34, "flash": 0.5, "fly": 2.8},
        "large": {"circle": 0.8, "ball": 0.11, "count": 52, "flash": 0.7, "fly": 3.6}}
HAND_RE = re.compile(r"hand|wrist", re.I)
FINGER_RE = re.compile(r"thumb|index|middle|ring|pinky|finger|prop|item", re.I)
SIDE_RE = {"left": re.compile(r"(left|\.l$|_l$|^l_|\bl\b)", re.I), "right": re.compile(r"(right|\.r$|_r$|^r_|\br\b)", re.I)}


def _spell(e):
    """(color, the size's numbers) of a spell effect; unknown words fall back to the defaults."""
    color = fx_vocab.COLORS.get(e.get("color"), fx_vocab.COLORS[fx_vocab.DEFAULT_COLOR])[1]
    return color, SIZE.get(e.get("size"), SIZE[fx_vocab.DEFAULT_SIZE])


def _hand_bone(arm, side):
    if arm is None:
        return None
    names = [b.name for b in arm.pose.bones if HAND_RE.search(b.name) and not FINGER_RE.search(b.name)
             and SIDE_RE.get(side, SIDE_RE["left"]).search(b.name)]
    return min(names, key=len) if names else None


def _hand_at(a, frame, side):
    """Where the casting hand is at a frame; in front of the chest when the rig has no hand bone."""
    arm, bone = a.get("arm"), _hand_bone(a.get("arm"), side)
    if bone is None:
        return Vector((a["c"].x, a["c"].y, a["ground"] + 0.62 * a["H"])) + a["fwd"] * 0.3 * a["H"]
    sc = bpy.context.scene
    keep = sc.frame_current
    sc.frame_set(frame)
    p = arm.matrix_world @ arm.pose.bones[bone].tail
    sc.frame_set(keep)
    return p.copy()


def _halo(ob, radius, color, f0, f1):
    """A faint larger shell round a glowing ball (EEVEE has no bloom here); it goes with the ball."""
    mat, _s, _a = _emissive("SpellHalo", color, 1.6, alpha=0.16)
    halo = _ball("SpellHalo", radius * 1.5, mat, subdiv=3)
    halo.parent = ob
    _appear(halo, f0, f1)  # showing and hiding does not pass from a parent to its children
    return halo


def _strip(bm, p, q, w):
    """A flat bar from p to q, w wide, in the XY plane."""
    d = (q - p).normalized()
    n = Vector((-d.y, d.x, 0)) * w / 2
    bm.faces.new([bm.verts.new(v) for v in (p - n, q - n, q + n, p + n)])


def _ring(bm, r0, r1, center=Vector((0, 0, 0)), seg=72):
    for i in range(seg):
        a0, a1 = math.tau * i / seg, math.tau * (i + 1) / seg
        bm.faces.new([bm.verts.new(center + Vector((math.cos(a) * r, math.sin(a) * r, 0)))
                      for a, r in ((a0, r0), (a1, r0), (a1, r1), (a0, r1))])


def _flat(name, mat, draw):
    import bmesh
    mesh = bpy.data.meshes.new(PREFIX + name)
    bm = bmesh.new()
    draw(bm)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    ob = bpy.data.objects.new(PREFIX + name, mesh)
    ob.visible_shadow = False
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _circle_outer(bm, R):
    """Two rings with marks between them where a real circle has its letters."""
    _ring(bm, 0.93 * R, R)
    _ring(bm, 0.75 * R, 0.79 * R)
    for i in range(24):
        a = math.tau * i / 24
        u, t = Vector((math.cos(a), math.sin(a), 0)), Vector((-math.sin(a), math.cos(a), 0))
        m = u * 0.87 * R
        if i % 3 == 0:  # a small diamond
            bm.faces.new([bm.verts.new(m + v) for v in (u * 0.05 * R, t * 0.03 * R, -u * 0.05 * R, -t * 0.03 * R)])
        elif i % 3 == 1:  # a stroke along the ring with a short one across it
            _strip(bm, m - t * 0.05 * R, m + t * 0.05 * R, 0.014 * R)
            _strip(bm, m - u * 0.035 * R, m + u * 0.035 * R, 0.014 * R)
        else:  # a slanted stroke
            _strip(bm, m - (u + t) * 0.035 * R, m + (u + t) * 0.035 * R, 0.016 * R)


def _circle_inner(bm, R):
    """A six-pointed star in the inner ring, a small ring on every point and one in the middle."""
    pts = [Vector((math.cos(math.tau * i / 6), math.sin(math.tau * i / 6), 0)) * 0.76 * R for i in range(6)]
    for i in range(6):
        _strip(bm, pts[i], pts[(i + 2) % 6], 0.03 * R)
        _ring(bm, 0.045 * R, 0.065 * R, pts[i] * (0.6 / 0.76), seg=20)
    _ring(bm, 0.26 * R, 0.3 * R)


def fx_spell_charge(e, f0, f1, at):
    """呪文の溜め：足元に属性の色の魔法陣が回りながら現れ、手元へ光の粒が集まって玉になる。"""
    a = at(f0)
    H, rnd = a["H"], random.Random(f0)
    color, k = _spell(e)
    n = max(4, f1 - f0)
    fade = max(3, int(0.4 * bpy.context.scene.render.fps))  # the circle stays a moment after the cast
    base = Vector((a["c"].x, a["c"].y, a.get("floor", a["ground"]) + 0.012 * H))
    R = k["circle"] * H
    mat, _s, alpha = _emissive("SpellCircle", color, 2.2, alpha=0.0)
    _keys(alpha, "default_value", [(f0 - 1, 0.0), (f0 + 0.2 * n, 1.0), (f1, 1.0), (f1 + fade, 0.0)], mat.node_tree)
    for name, draw, turn, lift in (("SpellCircleOuter", _circle_outer, 1.0, 0.0), ("SpellCircleInner", _circle_inner, -1.6, 0.004)):
        ob = _flat(name, mat, lambda bm: draw(bm, R))
        ob.location = base + Vector((0, 0, lift * H))
        for frame, s in ((f0, 0.15), (f0 + 0.25 * n, 1.0), (f1 + fade, 1.08)):
            ob.scale = (s, s, s)
            ob.keyframe_insert("scale", frame=int(round(frame)))
        ob.rotation_euler = (0, 0, 0)
        ob.keyframe_insert("rotation_euler", frame=f0)
        ob.rotation_euler = (0, 0, turn * math.radians(40) * (n + fade) / bpy.context.scene.render.fps)  # 40 deg a second
        ob.keyframe_insert("rotation_euler", frame=f1 + fade)
        for fc in cast_rules._fcurves(ob):
            if "rotation" in fc.data_path:
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
        _appear(ob, f0, f1 + fade)
    lamp = scenery_rules._light("POINT", PREFIX + "SpellCircleLight", 0.0, color, base + Vector((0, 0, 0.25 * H)), base)
    lamp.data.shadow_soft_size = 0.5 * R
    _keys(lamp.data, "energy", [(f0 - 1, 0.0), (f0 + 0.3 * n, 25.0 * H * H * k["circle"]), (f1, 40.0 * H * H * k["circle"]),
                                (f1 + fade, 0.0)])

    # the hand: an empty that goes with the hand bone, so what gathers there follows the gesture
    hand = bpy.data.objects.new(PREFIX + "SpellHand", None)
    bpy.context.scene.collection.objects.link(hand)
    bone = _hand_bone(a.get("arm"), e.get("hand"))
    if bone is not None:
        con = hand.constraints.new("COPY_LOCATION")
        con.target, con.subtarget, con.head_tail = a["arm"], bone, 1.0
    else:
        hand.location = _hand_at(a, f0, e.get("hand"))
    pmat, _s, _a = _emissive("SpellMote", color, 2.6)
    for i in range(k["count"]):
        ob = _ball(f"SpellMote{i:02d}", 0.017 * H * rnd.uniform(0.7, 1.5), pmat, subdiv=2)
        ob.parent = hand
        ang, el, r = rnd.uniform(0, math.tau), rnd.uniform(-1.2, 0.5), rnd.uniform(0.45, 0.8) * H * (0.8 + 0.5 * k["circle"])
        t0 = f0 + rnd.uniform(0.05, 0.7) * n
        t1 = min(f1, t0 + rnd.uniform(0.25, 0.35) * n)
        steps = 6
        for j in range(steps + 1):
            u = j / steps
            rr, aa = r * (1 - u) ** 1.3, ang + 2.6 * u  # a spiral inward, faster near the hand
            ob.location = (math.cos(aa) * math.cos(el) * rr, math.sin(aa) * math.cos(el) * rr, math.sin(el) * rr)
            s = min(1.0, 4 * u) * (1.0 - 0.6 * u)
            ob.scale = (s, s, s)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=int(round(t0 + (t1 - t0) * u)))
        _appear(ob, int(t0), int(t1))
    cmat, _s, _a = _emissive("SpellCore", color, 2.2)
    core = _ball("SpellCore", k["ball"] * H, cmat, subdiv=3)
    core.parent = hand
    _halo(core, k["ball"] * H, color, int(f0 + 0.3 * n), f1 - 1)
    for frame, s in ((f0 + 0.3 * n, 0.0), (f1 - 2, 0.9), (f1, 1.0)):
        core.scale = (s, s, s)
        core.keyframe_insert("scale", frame=int(round(frame)))
    _appear(core, int(f0 + 0.3 * n), f1 - 1)
    glow = scenery_rules._light("POINT", PREFIX + "SpellHandLight", 0.0, color, Vector((0, 0, 0)), Vector((0, 0, -1)))
    glow.parent = hand
    glow.data.shadow_soft_size = 0.1 * H
    _keys(glow.data, "energy", [(f0 + 0.3 * n - 1, 0.0), (f1, 45.0 * H * H * k["ball"] / 0.065), (f1 + 1, 0.0)])


def _flash(color, f0, dur, peak):
    """The flash of fx_flash, in a color: the color is keyed around the flash and is white again after it."""
    tree, socks = scenery_rules.post_group()
    tint = scenery_rules._mix_in(tree.nodes["flash"])["B_Color"]
    white, lit = (1.0, 1.0, 1.0, 1.0), (*(0.12 + 0.88 * c for c in color), 1.0)
    for frame, v in ((f0 - 1, white), (f0, lit), (f0 + dur, lit), (f0 + dur + 1, white)):
        scenery_rules._key(tint, "default_value", v, int(round(frame)), tree)
    for frame, v in ((f0 - 1, 0.0), (f0 + 1, peak), (f0 + dur, 0.0)):
        scenery_rules._key(socks["flash"], "default_value", v, int(round(frame)), tree)


def _cast_path(e, f0, a):
    """(from, to) of a spell_cast's ball: from the hand toward the character's facing. To chest height, or down to
    the floor when an impact or shatter follows it (e["_hit"], set by hits())."""
    H = a["H"]
    _color, k = _spell(e)
    p0 = _hand_at(a, f0, e.get("hand"))
    p1 = p0 + a["fwd"].normalized() * k["fly"] * H
    if e.get("_hit"):
        p1.z = a.get("floor", a["ground"]) + max(k["ball"], 0.08) * H
    else:
        p1.z = p0.z + (a["ground"] + 0.55 * H - p0.z) * 0.6  # from a raised hand it comes down to chest height
    return p0, p1


def fx_spell_cast(e, f0, f1, at):
    """呪文の発動：属性の色のフラッシュ（描画後）と、手元から人物の向きへ飛ぶ光の玉と尾。"""
    a = at(f0)
    H = a["H"]
    color, k = _spell(e)
    n = max(4, f1 - f0)
    _flash(color, f0, 0.45 * n, k["flash"])
    p0, p1 = _cast_path(e, f0, a)
    hit = e.get("_hit", False)  # an impact or shatter follows: the ball comes down onto that spot and does not go out
    mat, _s, _a = _emissive("SpellBall", color, 2.6)
    tmat, _s, _a = _emissive("SpellTail", color, 1.6)
    r = k["ball"] * H
    tail = 7
    for i in range(tail + 1):  # the ball, then the tail: the same path a frame later each, smaller and smaller
        ob = _ball("SpellBall" if i == 0 else f"SpellTail{i}", r * (1.0 if i == 0 else 0.85 * (1 - i / (tail + 1))),
                   mat if i == 0 else tmat, subdiv=3)
        for j in range(n + 1):
            u = j / n
            ob.location = p0 + (p1 - p0) * (1 - (1 - u) ** 1.6)  # fast out of the hand, slower at the end
            s = (1.0 + 0.5 * u) * (1.0 if hit or u < 0.8 else max(0.0, (1 - u) / 0.2))  # grows a little, then goes out
            ob.scale = (s, s, s)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=f0 + j + i)
        _appear(ob, f0 + i, f1 + i)
        if i == 0:
            _halo(ob, r, color, f0, f1)
            lamp = scenery_rules._light("POINT", PREFIX + "SpellBallLight", 0.0, color, Vector((0, 0, 0)), Vector((0, 0, -1)))
            lamp.parent = ob
            lamp.data.shadow_soft_size = r
            _keys(lamp.data, "energy", [(f0 - 1, 0.0), (f0, 140.0 * H * H * k["ball"] / 0.065), (f1, 0.0)])


# ---------------------------------------------------------------- where a spell comes down: impact, shatter
# (着弾と破砕_計画.md, 2026-10-21). Both happen where the spell_cast before them came down (its ball is then sent
# down to the floor), else in front of the character. Made in the anime look in both styles: hard bands of colour,
# no soft gradients; with the style anime they also get the black outline and move on twos (style_rules.py).

# per size, in body heights: the fireball's reach, how many balls and sparks; the cracked ground's radius
HIT = {"small": {"r": 0.32, "balls": 3, "sparks": 10, "ground": 0.45, "flash": 0.08},
       "medium": {"r": 0.5, "balls": 4, "sparks": 16, "ground": 0.7, "flash": 0.12},
       "large": {"r": 0.8, "balls": 6, "sparks": 26, "ground": 1.0, "flash": 0.18}}
HIT_AFTER = 1.0  # seconds after a cast's end that an impact / shatter still belongs to that cast
HIT_FRONT = 2.5  # body heights in front of the character when there is no cast to come down from
SHATTER_GROUP = "VoronoiShatter"  # Shatter It (GPLv3, github.com/gyomh/shatter-it): its voronoi cut, without the add-on
SHATTER_BLEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "shatter_it",
                             "voronoi_cut2.blend")
GRAVITY = 6.0  # body heights per second squared (a body of 1.7 m: about 10 m/s2)


def _frames(e, sc, fps):
    f0 = sc.frame_start + int(round(float(e["start"]) * fps))
    return f0, f0 + max(2, int(round(float(e.get("sec") or fx_vocab.SEC[e["kind"]]) * fps)))


def hits(spec, at, fps=None):
    """[(effect, f0, f1, the point on the floor)] of the impact and shatter words, and marks every spell_cast that
    one of them comes down from (e["_hit"]: its ball then flies down to that point). Used by apply() and by
    camera_rules (the camera keeps the point in the picture)."""
    sc = bpy.context.scene
    fps = fps or sc.render.fps / sc.render.fps_base
    casts, out = [], []
    for e in sorted(spec.get("effects") or [], key=lambda x: float(x.get("start", 0))):
        if e.get("kind") not in ("spell_cast", "impact", "shatter"):
            continue
        f0, f1 = _frames(e, sc, fps)
        if e["kind"] == "spell_cast":
            casts.append((e, f0, f1))
            continue
        near = [c for c in casts if c[1] <= f0 <= c[2] + HIT_AFTER * fps]
        if near:
            ce, cf0, _cf1 = near[-1]
            ce["_hit"] = True
            e["_from"] = cf0  # the camera keeps the point in the picture from the cast on (camera_rules)
            p = _cast_path(ce, cf0, at(cf0))[1]
            a = at(cf0)
        else:
            a = at(f0)
            p = a["c"] + a["fwd"].normalized() * HIT_FRONT * a["H"]
        out.append((e, f0, f1, Vector((p.x, p.y, a.get("floor", a["ground"])))))
    return out


def reach(e, H):
    """(to the side, up) from the point on the floor that an impact or shatter fills, for the camera: the side
    balls sit up to 0.6 R out and swell to about 0.75 R, the main ball rises to about 1.5 R; the cracked ground
    spreads to its own radius."""
    k = HIT.get(e.get("size"), HIT[fx_vocab.DEFAULT_SIZE])
    side, up = 1.3 * k["r"] * H, 1.5 * k["r"] * H
    if e.get("kind") == "shatter":
        side = max(side, 1.2 * k["ground"] * H)
    return side, up


def _banded(name, color, dark):
    """An explosion's material: white core, the colour, a dark rim, in hard steps (Layer Weight facing -> constant
    ColorRamp). Keys: "heat" (0 hot: mostly white .. 1 burnt out: mostly dark) and "gone" (0 whole .. 1 dissolved
    into noise holes). Returns (material, heat socket, gone socket)."""
    m = bpy.data.materials.new(PREFIX + name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    N = nt.nodes.new
    lw, add, ramp, emit = N("ShaderNodeLayerWeight"), N("ShaderNodeMath"), N("ShaderNodeValToRGB"), N("ShaderNodeEmission")
    ramp.name = "Color Ramp"
    lw.inputs["Blend"].default_value = 0.5
    add.operation = "ADD"
    nt.links.new(lw.outputs["Facing"], add.inputs[0])
    ramp.color_ramp.interpolation = "CONSTANT"
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (1.0, 0.97, 0.85, 1.0)
    els[1].position, els[1].color = 0.3, (*color, 1.0)
    els.new(0.62).color = (*dark, 1.0)
    nt.links.new(add.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], emit.inputs["Color"])
    emit.inputs["Strength"].default_value = 1.6
    tex, cut, transp, mix, out = N("ShaderNodeTexNoise"), N("ShaderNodeMath"), N("ShaderNodeBsdfTransparent"), \
        N("ShaderNodeMixShader"), N("ShaderNodeOutputMaterial")
    coord = N("ShaderNodeTexCoord")
    nt.links.new(coord.outputs["Object"], tex.inputs["Vector"])
    tex.inputs["Scale"].default_value = 2.5
    cut.operation = "GREATER_THAN"  # 1 where the noise is above "gone": the holes grow as gone rises
    nt.links.new(tex.outputs["Fac"], cut.inputs[0])
    nt.links.new(cut.outputs[0], mix.inputs[0])
    nt.links.new(transp.outputs[0], mix.inputs[1])
    nt.links.new(emit.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return m, add.inputs[1], cut.inputs[1]


def _anime(spec):
    return (spec or {}).get("style") == "anime"


def _hull(ob, mat, thick):
    """style_rules' inverted hull (a black outline) round an effect object, with its own line material."""
    import style_rules
    ob.data.materials.append(mat)
    mod = ob.modifiers.new(style_rules.HULL, "SOLIDIFY")
    mod.thickness = thick  # in the mesh's own units: the line thins as a ball is scaled down
    mod.offset, mod.use_flip_normals, mod.use_rim = 1.0, True, False
    mod.material_offset = mod.material_offset_rim = len(ob.data.materials) - 1


def _twos(idb):
    for fc in cast_rules._fcurves(idb):
        if not any(x.type == "STEPPED" for x in fc.modifiers):
            mod = fc.modifiers.new("STEPPED")
            mod.frame_step, mod.frame_offset = 2.0, 1.0


def _darker(c, k):
    return tuple(max(0.0, x * k) for x in c)


def _dust_at(base, H, f0, f1, count, rnd, spread=1.0):
    """fx_dust's puffs round a point on the floor."""
    mat, _strength, alpha = _emissive("Dust", (0.55, 0.47, 0.38), 0.35, alpha=0.0)
    _keys(alpha, "default_value", [(f0 - 1, 0.0), (f0 + 2, 0.35), (f1, 0.0)], mat.node_tree)
    obs = []
    for i in range(count):
        ob = _ball(f"Dust{i:02d}", 0.09 * H * spread * rnd.uniform(0.6, 1.4), mat, subdiv=2)
        ang = math.tau * (i + rnd.uniform(-0.3, 0.3)) / count
        d = Vector((math.cos(ang), math.sin(ang), 0))
        for u in (0.0, 0.35, 1.0):
            ob.location = base + d * H * spread * rnd.uniform(0.7, 1.1) * (0.12 + 0.45 * u ** 0.6) + Vector((0, 0, H * (0.05 + 0.18 * u)))
            s = 0.4 + 1.6 * u ** 0.7
            ob.scale = (s, s, s * 0.7)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=int(round(f0 + (f1 - f0) * u)))
        _appear(ob, f0, f1)
        obs.append(ob)
    return obs, mat


def fx_impact(e, f0, f1, at, p=None, spec=None):
    """着弾の爆発：芯が白く外が属性の色の火の玉がふくらんで散り（固い段の塗り、ちぎれるように消える）、
    火花が飛び、地面に輪の衝撃波と土煙。光が一瞬強く、画面に属性の色のフラッシュ。"""
    a = at(f0)
    H, rnd = a["H"], random.Random(f0 * 7 + 1)
    color = fx_vocab.COLORS.get(e.get("color"), fx_vocab.COLORS[fx_vocab.DEFAULT_COLOR])[1]
    k = HIT.get(e.get("size"), HIT[fx_vocab.DEFAULT_SIZE])
    p = p if p is not None else Vector((a["c"].x, a["c"].y, a.get("floor", a["ground"]))) + a["fwd"].normalized() * HIT_FRONT * H
    n = max(6, f1 - f0)
    R = k["r"] * H
    dark = _darker(color, 0.25)
    _flash(color, f0, 0.12 * n, k["flash"])  # a short, faint tint: the fireball itself carries the hit
    # the fireball: a few balls round the point, each swelling fast, then burning out and tearing into holes
    moving = []  # everything keyed here: on twos with the style anime
    for i in range(k["balls"]):
        m, heat, gone = _banded(f"Impact{i}", color, dark)
        r = R * (0.75 if i == 0 else rnd.uniform(0.4, 0.62))
        off = Vector((0, 0, 0.35 * R)) if i == 0 else Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), 0)).normalized() * \
            R * rnd.uniform(0.35, 0.6) + Vector((0, 0, rnd.uniform(0.2, 0.55) * R))
        ob = _ball(f"Impact{i}", r, m, subdiv=3)
        t0 = f0 + (0 if i == 0 else rnd.randint(0, max(1, int(0.12 * n))))
        grow = t0 + max(2, int(0.18 * n))
        for frame, s, lift in ((t0, 0.15, 0.0), (grow, 1.0, 0.0), (f1, 1.18, 0.25)):
            ob.location = p + off + Vector((0, 0, lift * R))
            ob.scale = (s, s, s)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=int(round(frame)))
        _keys(heat, "default_value", [(t0, -0.15), (grow, 0.05), (f0 + 0.7 * n, 0.45), (f1, 0.75)], m.node_tree)
        gone_keys = [(t0, -0.1), (f0 + 0.55 * n, -0.1), (f1, 1.0)]
        _keys(gone, "default_value", gone_keys, m.node_tree)
        _appear(ob, t0, f1)
        moving += [ob, m.node_tree]
        if _anime(spec):  # the outline tears away with the ball: a black copy of its material with the same holes
            lm, _lh, lgone = _banded(f"Impact{i}_line", (0, 0, 0), (0, 0, 0))
            for el in lm.node_tree.nodes["Color Ramp"].color_ramp.elements:
                el.color = (0.02, 0.012, 0.012, 1)
            lm.use_backface_culling = True
            _keys(lgone, "default_value", gone_keys, lm.node_tree)
            _hull(ob, lm, 0.07 * r)  # about 7% of the ball's radius: reads as a line at any size
            moving.append(lm.node_tree)
    # sparks: bright bits flying out on arcs
    smat, _s, _a = _emissive("ImpactSpark", tuple(0.35 + 0.65 * c for c in color), 3.0)
    for i in range(k["sparks"]):
        ob = _ball(f"ImpactSpark{i:02d}", 0.02 * H * rnd.uniform(0.7, 1.4), smat)
        ang, up = rnd.uniform(0, math.tau), rnd.uniform(0.25, 0.9)
        v = Vector((math.cos(ang) * (1 - up * 0.5), math.sin(ang) * (1 - up * 0.5), up)) * rnd.uniform(1.6, 3.2) * H * (0.6 + k["r"])
        t1 = min(f1, f0 + int(rnd.uniform(0.5, 0.9) * n))
        fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
        steps = 6
        for j in range(steps + 1):
            u = j / steps
            t = u * (t1 - f0) / fps
            ob.location = p + Vector((0, 0, 0.3 * R)) + v * t - Vector((0, 0, 0.5 * GRAVITY * H * t * t))
            s = 1.0 - u
            ob.scale = (s, s, s * 2.2)
            for prop in ("location", "scale"):
                ob.keyframe_insert(prop, frame=int(round(f0 + (t1 - f0) * u)))
        _appear(ob, f0, t1)
        moving.append(ob)
    # the shock ring on the floor
    rmat, _s, ralpha = _emissive("ImpactRing", tuple(0.4 + 0.6 * c for c in color), 2.0, alpha=0.0)
    ring = _flat("ImpactRing", rmat, lambda bm: _ring(bm, 0.86, 1.0))
    ring.location = p + Vector((0, 0, 0.01 * H))
    for frame, s in ((f0, 0.2 * R), (f0 + 0.5 * n, 2.4 * R)):
        ring.scale = (s, s, s)
        ring.keyframe_insert("scale", frame=int(round(frame)))
    _keys(ralpha, "default_value", [(f0 - 1, 0.0), (f0, 0.9), (f0 + 0.5 * n, 0.0)], rmat.node_tree)
    _appear(ring, f0, int(f0 + 0.5 * n) + 1)
    dust, dm = _dust_at(p, H, f0 + 1, f1 + int(0.3 * n), 10 + 2 * k["balls"], rnd, spread=0.6 + k["r"])
    moving += [ring, rmat.node_tree, dm.node_tree] + dust
    # light
    lamp = scenery_rules._light("POINT", PREFIX + "ImpactLight", 0.0, color, p + Vector((0, 0, 0.5 * R)), p)
    lamp.data.shadow_soft_size = 0.4 * R
    peak = 260.0 * H * H * k["r"]
    _keys(lamp.data, "energy", [(f0 - 1, 0.0), (f0 + 1, peak), (f0 + 0.35 * n, 0.3 * peak), (f1, 0.0)])
    if _anime(spec):
        for idb in moving + [lamp.data]:
            _twos(idb)
    return f"{k['balls']} balls"


def _floor_at(p, H):
    """(floor height, its material) right under p, looking past the effects and the character; (None, None)
    when nothing is there."""
    sc = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    o = Vector((p.x, p.y, p.z + 1.5 * H))
    for _ in range(8):
        ok, loc, _nor, idx, ob, _mw = sc.ray_cast(dg, o, Vector((0, 0, -1)), distance=4 * H)
        if not ok:
            return None, None
        rule = ob.name.startswith(scenery_rules.PREFIX) and not ob.name.startswith(scenery_rules.PREFIX + "Stage_")
        if rule or ob.hide_render or any(m.type == "ARMATURE" for m in ob.modifiers) or \
                (ob.parent is not None and ob.parent.type == "ARMATURE"):
            o = loc - Vector((0, 0, 0.002 * H))
            continue
        mat = None
        try:
            ev = ob.evaluated_get(dg)
            mi = ev.data.polygons[idx].material_index
            slots = ob.original.material_slots  # the evaluated copy's material is not one a new mesh may hold
            mat = slots[mi].material if mi < len(slots) else None
        except (IndexError, AttributeError, ReferenceError):
            pass
        return loc.z, mat
    return None, None


def _plain(name, color, rough=0.9):
    m = bpy.data.materials.new(PREFIX + name)
    m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    return m


def _base_color(mat):
    if mat is None or not mat.use_nodes:
        return (0.4, 0.37, 0.33)
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    c = bsdf.inputs["Base Color"].default_value if bsdf is not None else (0.4, 0.37, 0.33, 1)
    return tuple(c[:3])


def _voronoi_group():
    """Shatter It's voronoi cut (a Geometry Nodes group), appended once from its .blend; None when it is missing."""
    g = bpy.data.node_groups.get(SHATTER_GROUP)
    if g is None and os.path.exists(SHATTER_BLEND):
        with bpy.data.libraries.load(SHATTER_BLEND, link=False) as (src, dst):
            dst.node_groups = [SHATTER_GROUP] if SHATTER_GROUP in src.node_groups else []
        g = bpy.data.node_groups.get(SHATTER_GROUP)
    return g


def _cut_voronoi(ob, density, inner, seed):
    """The slab cut into pieces with Shatter It's group; returns the cut mesh's bmesh, or None."""
    import bmesh
    g = _voronoi_group()
    if g is None:
        return None
    scale = g.nodes.get("Scale Elements")
    if scale is not None:
        scale.inputs[2].default_value = 0.94  # thin gaps between the pieces
    dist = g.nodes.get("Distribute Points on Faces")
    if dist is not None:
        for fc in [fc for fc in (g.animation_data.drivers if g.animation_data else []) if "Distribute" in fc.data_path]:
            g.animation_data.drivers.remove(fc)
        dist.inputs[4].default_value = density
        if "Seed" in dist.inputs:
            dist.inputs["Seed"].default_value = seed
    grp = g.nodes.get("Group")
    setm = grp.node_tree.nodes.get("Set Interior Material") if grp is not None and grp.node_tree else None
    if setm is not None:
        setm.inputs["Material"].default_value = inner
    mod = ob.modifiers.new(PREFIX + "Voronoi", "NODES")
    mod.node_group = g
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    ob.modifiers.remove(mod)
    bm = bmesh.new()
    bm.from_mesh(me)
    mats = list(me.materials)
    bpy.data.meshes.remove(me)
    return bm, mats


def _cut_own(bm, n, R, rnd):
    """Without Shatter It: the slab cut by hand into n voronoi cells (bisect planes between the seeds)."""
    import bmesh
    seeds = [Vector((math.cos(a) * r, math.sin(a) * r, 0)) for a, r in
             ((rnd.uniform(0, math.tau), R * math.sqrt(rnd.random())) for _ in range(n))]
    cells = []
    for i, s in enumerate(seeds):
        c = bm.copy()
        for j, t in enumerate(seeds):
            if i == j:
                continue
            mid, nrm = (s + t) / 2, (t - s).normalized()
            geom = c.verts[:] + c.edges[:] + c.faces[:]
            bmesh.ops.bisect_plane(c, geom=geom, plane_co=mid, plane_no=nrm, clear_outer=True)
            bmesh.ops.contextual_create(c, geom=[e for e in c.edges if e.is_boundary])
        cells.append(c)
    return cells


def fx_shatter(e, f0, f1, at, p=None, spec=None):
    """地面が砕ける：当たった所の地面（の上に重ねた薄い円い板）が割れて破片が跳ね上がり、回りながら落ちて
    止まる。下にえぐれた跡（暗い円とひび）が残り、破片と跡はクリップの終わりまで残る。"""
    import bmesh
    a = at(f0)
    H, rnd = a["H"], random.Random(f0 * 13 + 5)
    k = HIT.get(e.get("size"), HIT[fx_vocab.DEFAULT_SIZE])
    p = p if p is not None else Vector((a["c"].x, a["c"].y, a.get("floor", a["ground"]))) + a["fwd"].normalized() * HIT_FRONT * H
    sc = bpy.context.scene
    keep = sc.frame_current
    sc.frame_set(f0)
    z, fmat = _floor_at(p, H)
    sc.frame_set(keep)
    z = z if z is not None else p.z
    end = sc.frame_end + 1  # pieces and the crater stay to the end of the clip
    R, d = k["ground"] * H, 0.05 * H
    top = _base_color(fmat)
    skin = fmat if fmat is not None else _plain("ShatterTop", top)
    inner = _plain("ShatterInner", _darker(top, 0.45))
    # the slab: its top a hair above the floor, the rest under it
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=28, radius1=R, radius2=R, depth=d)
    for v in bm.verts:
        r = math.hypot(v.co.x, v.co.y)
        if r > 0.5 * R:  # a ragged rim
            f = 1 + rnd.uniform(-0.12, 0.08)
            v.co.x, v.co.y = v.co.x * f, v.co.y * f
    me = bpy.data.meshes.new(PREFIX + "ShatterSlab")
    bm.to_mesh(me)
    me.materials.append(skin)
    slab = bpy.data.objects.new(PREFIX + "ShatterSlab", me)
    sc.collection.objects.link(slab)
    slab.location = Vector((p.x, p.y, z + 0.003 * H - d / 2))
    bpy.context.view_layer.update()
    # cut it: Shatter It's group (its density is per area: about 7 pieces per square radius .. ) or by hand
    cut = _cut_voronoi(slab, 5.0 / (R * R), inner, f0 % 1000)
    pieces_bm = []
    if cut is not None:
        cbm, cmats = cut
        mat_list = [m if m is not None else skin for m in cmats] or [skin, inner]  # the boolean drops the slab's own
        # the loose parts of the cut mesh are the pieces
        seen = set()
        for f in cbm.faces:
            if f in seen:
                continue
            stack, part = [f], []
            seen.add(f)
            while stack:
                g = stack.pop()
                part.append(g)
                for ed in g.edges:
                    for h in ed.link_faces:
                        if h not in seen:
                            seen.add(h)
                            stack.append(h)
            pb = bmesh.new()
            vmap = {}
            for g in part:
                vs = []
                for v in g.verts:
                    if v not in vmap:
                        vmap[v] = pb.verts.new(v.co)
                    vs.append(vmap[v])
                try:
                    pb.faces.new(vs).material_index = g.material_index
                except ValueError:
                    pass
            pieces_bm.append(pb)
        cbm.free()
        how = "Shatter It"
    else:
        mat_list = [skin, inner]
        cells = _cut_own(bm, 10 + int(8 * k["ground"]), R, rnd)
        for c in cells:
            for f in c.faces:
                f.material_index = 0 if abs(f.normal.z) > 0.9 and f.calc_center_median().z > 0 else 1
        pieces_bm = cells
        how = "own cut"
    bm.free()
    me_slab = slab.data
    bpy.data.objects.remove(slab, do_unlink=True)
    bpy.data.meshes.remove(me_slab)
    fps = sc.render.fps / sc.render.fps_base
    n = max(6, f1 - f0)
    pieces = []
    base = Vector((p.x, p.y, z + 0.003 * H - d / 2))
    for i, pb in enumerate(pieces_bm):
        if not pb.verts:
            pb.free()
            continue
        c = sum((v.co for v in pb.verts), Vector()) / len(pb.verts)
        for v in pb.verts:
            v.co -= c
        pm = bpy.data.meshes.new(PREFIX + f"Shard{i:02d}")
        pb.to_mesh(pm)
        pb.free()
        for m in mat_list:
            pm.materials.append(m)
        ob = bpy.data.objects.new(PREFIX + f"Shard{i:02d}", pm)
        sc.collection.objects.link(ob)
        start = base + c
        r = math.hypot(c.x, c.y) / R
        out = Vector((c.x, c.y, 0)).normalized() if r > 1e-3 else Vector((1, 0, 0))
        # the middle flies high, the rim only lifts and tilts
        vz = (1.0 - 0.75 * r) * rnd.uniform(2.2, 3.6) * H * (0.7 + 0.3 * k["ground"])
        vr = rnd.uniform(0.4, 1.1) * H * (0.4 + 0.6 * r)
        T = 2 * vz / (GRAVITY * H)  # in the air until it is back on the floor
        rest = start.copy()
        rest.xy = (start + out * vr * T).xy
        spin = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.3, 0.3))) * rnd.uniform(3, 9) * (1 - 0.6 * r)
        lift = int(rnd.uniform(0, 0.12) * n)
        tilt = (rnd.uniform(-0.25, 0.25), rnd.uniform(-0.25, 0.25), spin.z * T)
        steps = 8
        for j in range(steps + 1):
            u = j / steps
            t = u * T
            q = start + out * vr * t + Vector((0, 0, vz * t - 0.5 * GRAVITY * H * t * t + 0.6 * d * u))  # lands as rubble on top
            ob.location = q
            ob.rotation_euler = spin * t if j < steps else tilt  # lands nearly flat
            fr = int(round(f0 + lift + t * fps))
            ob.keyframe_insert("location", frame=fr)
            ob.keyframe_insert("rotation_euler", frame=fr)
        pieces.append(ob)
        for frame, hide in ((sc.frame_start - 1, True), (f0, False), (end, False)):
            ob.hide_render = ob.hide_viewport = hide
            ob.keyframe_insert("hide_render", frame=frame)
    # the crater under it: a dark ragged disc and cracks running out, from the moment the pieces leave
    cmat = _plain("ShatterCrater", _darker(top, 0.22), rough=1.0)

    def crater(bm):
        seg = 24
        rim = [Vector((math.cos(math.tau * i / seg), math.sin(math.tau * i / seg), 0)) * R * 0.85 * rnd.uniform(0.85, 1.05)
               for i in range(seg)]
        bm.faces.new([bm.verts.new(v) for v in rim])
        for i in range(5 + int(4 * k["ground"])):
            a0 = rnd.uniform(0, math.tau)
            q = Vector((math.cos(a0), math.sin(a0), 0)) * R * 0.8
            for _ in range(3):
                a0 += rnd.uniform(-0.5, 0.5)
                q2 = q + Vector((math.cos(a0), math.sin(a0), 0)) * R * rnd.uniform(0.2, 0.4)
                _strip(bm, q, q2, 0.025 * R)
                q = q2
    cr = _flat("ShatterCrater", cmat, crater)
    cr.location = Vector((p.x, p.y, z + 0.0015 * H))
    for frame, hide in ((sc.frame_start - 1, True), (f0 + 1, False), (end, False)):
        cr.hide_render = cr.hide_viewport = hide
        cr.keyframe_insert("hide_render", frame=frame)
    rnd2 = random.Random(f0 * 3 + 2)
    dust, _dm = _dust_at(Vector((p.x, p.y, z)), H, f0, f0 + int(0.8 * n), 12, rnd2, spread=0.4 + k["ground"])
    if _anime(spec):
        import style_rules
        line = bpy.data.materials.get(style_rules.OUTLINE_MAT) or style_rules._outline_material()
        for ob in pieces:
            _hull(ob, line, 0.004 * H)
        for idb in pieces + dust + [_dm.node_tree]:
            _twos(idb)
    return f"{len(pieces)} pieces ({how})"


def fx_transform(e, f0, f1, at):
    """変身：キャラが assets/transform/<into> の姿に入れ替わる（theme: flash / dissolve / morph）。transform_rules.py。"""
    return transform_rules.apply(e, f0, f1, flash=lambda a, b: fx_flash(e, a, b, at))


EFFECTS = {"unstone": fx_unstone, "petrify": fx_petrify, "lightning": fx_lightning, "flash": fx_flash,
           "sparkle": fx_sparkle, "bubbles": fx_bubbles, "dust": fx_dust, "spell_charge": fx_spell_charge, "spell_cast": fx_spell_cast,
           "impact": fx_impact, "shatter": fx_shatter, "transform": fx_transform}


# ---------------------------------------------------------------- entry point

def apply(spec, at):
    """Returns a log line ("" when there are no effects)."""
    assert set(EFFECTS) == set(fx_vocab.EFFECTS) == set(fx_vocab.SEC), "fx_vocab.py and the effect rules differ"
    assert set(SIZE) == set(fx_vocab.SIZES) == set(HIT), "fx_vocab.SIZES and the spell sizes differ"
    sc = bpy.context.scene
    fps = sc.render.fps / sc.render.fps_base
    transform_rules.reset()  # a reshoot starts from the file's own character
    done = []
    where = {id(e): pt for e, _f0, _f1, pt in hits(spec, at, fps)}  # also marks the casts they come down from
    for e in sorted(spec.get("effects") or [], key=lambda x: float(x.get("start", 0))):
        if e.get("kind") not in EFFECTS:
            continue
        f0, f1 = _frames(e, sc, fps)
        if e["kind"] == "transform" and f1 < sc.frame_start and f0 <= sc.frame_end:
            e = {**e, "done": True}  # over before the clip: the after form throughout
        elif f0 > sc.frame_end or f1 < sc.frame_start:
            continue
        if e["kind"] in ("impact", "shatter"):
            note = EFFECTS[e["kind"]](e, f0, f1, at, p=where.get(id(e)), spec=spec)
        elif e["kind"] == "transform":
            note = EFFECTS[e["kind"]](e, f0, f1, at)
        else:
            EFFECTS[e["kind"]](e, f0, f1, at)
            note = ""
        done.append(f"{e['kind']}@{float(e['start']):.1f}s" + (f" ({note})" if note else ""))
    return "effects " + ", ".join(done) if done else ""
