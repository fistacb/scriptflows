"""clipNN_post.json from a story: what is fixed on the motion after generation, by time range.

Nods to boost (nod_boost.py) and bows to make shallower when they come out too deep (bow_scale.py: Kimodo bows
30-70 deg whatever the sentence, so regenerating does not help). Used by loop.py (every round) and by
script2video.py --story (a plain run without the judge loop gets the same fixes; 機能紹介 2026-10-11: made
without the loop, its bow went down to where the hat faced the camera).

A bow check carries the depth: "max_deg" (a light bow), "min_deg" (a deep bow), or neither. A plain bow is held
to PLAIN_BOW_MAX: on a big-headed character anything deeper reads as a deep bow.
"""
import json
import os

import story_schema as S

PLAIN_BOW_MAX = 45.0
DEEP_BOW_RANGE = 25.0  # a deep bow may go this far past its min_deg


def entries(story):
    """[{"t0", "t1", ...}] in seconds from the start of the story's first sentence."""
    spec, t = [], 0.0
    for _, b in S.beats(story):
        t_beat = t
        for x in b["sentences"]:
            if x.get("nod_boost"):
                c = next((c for c in b["checks"] if c["kind"] == "nod"), {"kind": "nod"})
                spec.append({"t0": round(t, 3), "t1": round(t + float(x["sec"]), 3),
                             "count": int(S.check_params(c)["min_count"]), "amp_deg": 12.0, "gain": 2.5})
            t += float(x["sec"])
        for c in b["checks"]:
            if c["kind"] != "bow":
                continue
            p, sents = S.check_params(c), b["sentences"]
            on = c.get("on") if c.get("on") is not None and c["on"] < len(sents) else None
            a = t_beat + sum(float(x["sec"]) for x in sents[:on]) if on is not None else t_beat
            z = a + float(sents[on]["sec"]) if on is not None else t
            top = c.get("max_deg") or (float(c["min_deg"]) + DEEP_BOW_RANGE if c.get("min_deg") else PLAIN_BOW_MAX)
            spec.append({"kind": "bow", "t0": round(a, 3), "t1": round(z, 3), "max_deg": float(top),
                         "min_deg": float(p["min_deg"])})
    return spec


def write(story, run, plan=None, bow_max=None):
    """One clipNN_post.json per clip of the plan (clip01 only without a plan), times from that clip's start.
    A clip with nothing to fix has no file (an old one is removed).
    bow_max: the character's own limit (character.json "bow": {"max_deg": 25}): no bow of this character leans
    further, whatever depth the script asks for (a big head hides the face long before a deep bow is reached)."""
    lens = [sum(float(s["sec"]) for s in c["sentences"]) for c in plan["clips"]] if plan else [float("inf")]
    spec, t0 = entries(story), 0.0
    if bow_max:
        for e in spec:
            if e.get("kind") == "bow" and e["max_deg"] > float(bow_max):
                e["max_deg"], e["min_deg"] = float(bow_max), min(e["min_deg"], max(0.0, float(bow_max) - 10.0))
    for i, n in enumerate(lens, 1):
        mine = [{**e, "t0": round(e["t0"] - t0, 3), "t1": round(min(e["t1"], t0 + n) - t0, 3)} for e in spec
                if t0 <= e["t0"] < t0 + n]
        path = os.path.join(run, f"clip{i:02d}_post.json")
        if mine:
            json.dump(mine, open(path, "w", encoding="utf-8"), indent=1)
        elif os.path.exists(path):
            os.remove(path)
        t0 += n
