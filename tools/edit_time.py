"""Time words of the edit layer (止める, スロー, 早回し) as one time map (system Python, no Blender).

The motion keeps its own clock ("source" seconds: what the plan, Kimodo and the judge use). The video has the
"output" clock. A time word bends the map between the two; script2video.py moves every other layer's times
(shots, scenery changes, fades) through it, and edit_rules.py re-times the baked motion with the same map.

One word = one function returning what it does to the map:
    {"hold": (t, sec)}            stay at source time t for sec output seconds
    {"rate": (a, b, speed)}       play source a..b at this speed (0.5 = half speed)
"""
import edit_vocab

SPEED = {"slow": 0.5, "fast": 2.0}


def time_freeze(e):
    """止める：その瞬間で sec 秒止まる。"""
    return {"hold": (e["start"], e["sec"])}


def time_slow(e):
    """スロー：区間を半分の速さで。"""
    return {"rate": (e["start"], e["end"], SPEED["slow"])}


def time_fast(e):
    """早回し：区間を2倍の速さで。"""
    return {"rate": (e["start"], e["end"], SPEED["fast"])}


TIMES = {"freeze": time_freeze, "slow": time_slow, "fast": time_fast}
assert set(TIMES) == set(edit_vocab.TIMES), "edit_vocab.py and the time rules differ"


def hold_pose(spans, src):
    """A stone beat (cast state, cast_vocab.HOLD_STILL) shows the pose of its last moment for its whole length,
    so the statue stands in the pose it starts to move from. This does not bend the clock (what happens during
    the beat keeps its time); only the pose that is shown changes. spans: [(a, b)] in source seconds."""
    for a, b in spans:
        if a <= src < b:
            return b
    return src


def build(length, edits):
    """Knots [(output sec, source sec)] of the piecewise-linear map for a clip of this length.
    edits: [{"kind", "start", "end" or "sec"}] in source seconds. Where spans overlap, the later one wins."""
    holds, rates = [], []
    for e in edits:
        r = TIMES[e["kind"]](e)
        if "hold" in r and 0 <= r["hold"][0] <= length and r["hold"][1] > 0:
            holds.append(r["hold"])
        if "rate" in r:
            a, b, v = r["rate"]
            a, b = max(0.0, min(a, b)), min(length, max(a, b))
            if b > a:
                rates.append((a, b, v))
    pts = sorted({0.0, float(length)} | {t for t, _ in holds} | {x for a, b, _ in rates for x in (a, b)})
    knots, out = [(0.0, 0.0)], 0.0
    for p, q in zip(pts, pts[1:] + [None]):
        hold = sum(sec for t, sec in holds if t == p)
        if hold:
            out += hold
            knots.append((round(out, 4), p))
        if q is None:
            break
        speed = next((v for a, b, v in reversed(rates) if a <= (p + q) / 2 < b), 1.0)
        out += (q - p) / speed
        knots.append((round(out, 4), q))
    return knots


def is_identity(knots):
    return all(abs(o - s) < 1e-6 for o, s in knots)


def to_out(knots, t):
    """Source second -> output second. At a freeze this is where the freeze starts (an effect or a text put on
    the frozen moment shows during the freeze)."""
    if t <= knots[0][1]:
        return knots[0][0] + (t - knots[0][1])
    for (o0, s0), (o1, s1) in zip(knots, knots[1:]):
        if s0 <= t <= s1 and s1 > s0:
            return o0 + (o1 - o0) * (t - s0) / (s1 - s0)
    return knots[-1][0] + (t - knots[-1][1])


def to_src(knots, o):
    """Output second -> source second (what edit_rules.py samples the motion at)."""
    if o < knots[0][0]:
        return knots[0][1]
    for (o0, s0), (o1, s1) in zip(knots, knots[1:]):
        if o0 <= o <= o1 and o1 > o0:
            return s0 + (s1 - s0) * (o - o0) / (o1 - o0)
    return knots[-1][1]
