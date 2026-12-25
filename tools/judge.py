"""Judge one run against story.json, beat by beat, and say what to fix.

  python judge.py runs\\NAME [--tmr] [--images] [--attempt 0]
    reads  runs\\NAME\\story.json, beats.json, beat_ranges.json, clip01.npz (+ .bvh for joint names) (and clip01_*.mp4 for --images)
    writes runs\\NAME\\judge_<attempt>.json

Three layers, cheap to expensive:
  1. numbers from the generated BVH (motion_check.py): nod count, torso lean, hands, travel, air
  2. TMR similarity of the beat's motion to its text, against easily confused texts (--tmr)
  3. contact sheet per beat, judged by claude -p (Sonnet) on must_read_as, yes/no only (--images)

Cause per failed beat (project rule, 2026-10-09 the author):
  generation     the motion itself is off (1 or 2 fails)        -> fixed rules: reword from the dictionary,
                                                                   shorten, other seed (FIX_STEPS), capped
  interpretation still failing after those steps, or the image  -> escalate: the upper model re-structures
                 says the pose is wrong with no numeric reason      this beat (structure.py --rebeat)
  correction     numbers pass but the rendered character fails  -> post-process rule (ARM_FIX, PROP_FOLLOW,
                 (item over face, body shape, framing)              head lean, camera) - cause is known
"""
import argparse
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import story_schema as S  # noqa: E402

# Fixed fix steps per check kind, tried in order on each new attempt. The texts are dictionary
# sentences already verified (指示文の書き方ノウハウ.md). After the last step: escalate.
FIX_STEPS = {
    # Kimodo nods 3-6 deg whatever the sentence or seed (loop tests 2026-10-10), and a new seed changes the
    # whole clip; so after the verified sentence the nod is boosted after generation (nod_boost.py, the author
    # chose post-processing 2026-10-10)
    "nod": [{"text": "A person nods their head up and down twice.", "sec_max": 4.0}, {"nod_boost": True}],
    "head_shake": [{"text": "A person shakes their head left and right twice.", "sec_max": 4.0}, {"seed": 1}],
    "bow": [{"text": "A person bows.", "sec_min": 3.0}, {"seed": 1}],
    "airborne": [{"text": "A person leaps high into the air and lands on both feet.", "sec_min": 3.0},
                 {"seed": 1}],
    "upright": [{"seed": 1}, {"seed": 2}],
    "hand_up_left": [{"seed": 1}, {"seed": 2}],
    "hand_up_right": [{"seed": 1}, {"seed": 2}],
    "wave_left": [{"text": "A person raises the left hand high above the head and waves it widely from side to side.",
                   "sec_min": 3.0}, {"seed": 1}],
    "wave_right": [{"seed": 1}, {"seed": 2}],
    "travel": [{"seed": 1}, {"seed": 2}],
    # after walking, "stands still" keeps walking whatever the seed or length (loop tests 2026-10-10:
    # 2 s 3.78 / 2.40 / 2.41 m, 3.5 s 3.76 / 3.92 m; it stops only when the next sentence starts).
    # Holding the hips with a Kimodo root2d constraint stopped it (root2d_test 2026-10-10: 0.02 m), so
    # hold_root.py pins the hips where the previous round was when the sentence starts
    "still": [{"hold_root": True}],
}
CORRECTION_SUSPECTS = {"item_covers_face", "body_shape", "camera_framing"}

IMAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "beats": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "answers": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "index": {"type": "integer"},
                                "yes": {"type": "boolean"},
                                "reason": {"type": "string", "description": "Japanese, one short sentence"},
                                "suspect": {"type": "string",
                                            "enum": ["none", "pose_wrong", "motion_too_small", "item_covers_face",
                                                     "body_shape", "camera_framing", "unclear"]},
                            },
                            "required": ["index", "yes", "reason", "suspect"],
                        },
                    },
                },
                "required": ["id", "answers"],
            },
        }
    },
    "required": ["beats"],
}


def sentence_starts(plan):
    secs = [s["sec"] for c in plan["clips"] for s in c["sentences"]]
    return [sum(secs[:i]) for i in range(len(secs) + 1)]


def beat_times(plan, ranges):
    starts = sentence_starts(plan)
    return {bid: (starts[a], starts[b]) for bid, (a, b) in ranges.items()}


def check_times(check, beat_range, starts):
    """Time range a check is measured on: the whole beat, or one sentence of it ("on": index in the beat)."""
    a, b = beat_range
    if isinstance(check.get("on"), int) and 0 <= check["on"] < b - a:
        a = a + check["on"]
        b = a + 1
    return starts[a], starts[b]


def tmr_check(run, beat, t0, t1, check, params):
    import tmr_adapter  # PC only: wraps tools\tmr_embed.py
    text = check.get("text") or beat["sentences"][0]["text"]
    vs = check.get("vs") or next((S.TMR_CONTRAST[c["kind"]] for c in beat["checks"] if c["kind"] in S.TMR_CONTRAST),
                                 [])
    sims = tmr_adapter.similarity(run, t0, t1, [text] + vs)
    if sims[text] is None:
        return None  # text not cached: not measured (encoding would load the 8B encoder)
    own, best_other = sims[text], max([sims[v] for v in vs if sims[v] is not None], default=-1.0)
    ok = own >= params["min_sim"] and own >= best_other + params["margin"]
    return ok, {k: (None if v is None else round(v, 3)) for k, v in sims.items()}, f"'{text}' >= {params['min_sim']} and > vs + {params['margin']}"


def contact_sheet(video, t0, t1, out, n=6, width=320, times=None):
    """n frames of [t0, t1) side by side (ffmpeg 5.1+: -fps_mode; the PC has 9.0.2 where -vsync is gone).
    times: the seconds to show instead of n evenly spaced ones."""
    step = (t1 - t0) / n
    times = times or [t0 + step * (i + 0.5) for i in range(n)]
    n = len(times)
    sel = "+".join(f"eq(n\\,{int(round(t * 30))})" for t in times)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-vf",
                    f"select='{sel}',scale={width}:-1,tile={n}x1", "-frames:v", "1", "-fps_mode", "vfr", out],
                   check=True)
    return out


def nod_times(run, t0, t1, n=6):
    """Frames for a beat with a boosted nod: its lowest and highest points, filled up evenly to n. Evenly spaced
    frames fell between them and showed a head held down instead of a nod (loop_cave6)."""
    path = os.path.join(run, "clip01_nod.json")
    if not os.path.exists(path):
        return None
    nod = json.load(open(path, encoding="utf-8"))
    fps, deg = nod.get("fps", 30.0), nod["deg"]
    a, b = int(round(t0 * fps)), min(int(round(t1 * fps)), len(deg))
    if b - a < 3 or not any(abs(d) > 1e-3 for d in deg[a:b]):
        return None
    ext = [f for f in range(a + 1, b - 1) if (deg[f] - deg[f - 1]) * (deg[f + 1] - deg[f]) < 0 or
           (deg[f] == deg[f - 1] != deg[f + 1])]
    ext = sorted(ext, key=lambda f: -abs(deg[f]))[:n - 1]  # the deepest turns, not the earliest (loop_cave7 r3)
    picks = sorted({f / fps for f in ext})
    picks = sorted(set([round(t0 + 0.5 / fps, 3)] + picks))
    while len(picks) < n:  # fill the widest gap
        edges = picks + [t1]
        i = max(range(len(picks)), key=lambda k: edges[k + 1] - edges[k])
        picks.insert(i + 1, round((edges[i] + edges[i + 1]) / 2, 3))
    return picks


def hand_times(mo, beat, t0, t1, n=6):
    """Frames for a hand-up beat: n spread over the time the hand is above the shoulder, when that is shorter than
    the beat. A wave up for 1.3 s of 5 s showed in one frame of six (loop_cave8)."""
    side = next((c["kind"].split("_")[-1] for c in beat["checks"]
                 if c["kind"] in ("hand_up_left", "hand_up_right", "wave_left", "wave_right")), None)
    if mo is None or side is None or (side[0].upper() + "wrist") not in mo.j:
        return None
    s = side[0].upper()
    sl = mo.frames(t0, t1)
    up = mo.h(mo.j[s + "wrist"], sl) > mo.h(mo.j[s + "upperarm"], sl)
    idx = [i for i, u in enumerate(up) if u]
    wave = any(c["kind"] == "wave_" + side for c in beat["checks"])
    if not idx or (len(idx) >= 0.8 * len(up) and not wave):
        return None
    a, b = idx[0], idx[-1]
    t_a, t_b = (sl.start + a) / mo.fps, (sl.start + b) / mo.fps
    lead = [round(t0 + 0.5 / mo.fps, 3)] if t_a - t0 > 0.5 else []  # one frame before, for contrast
    k = n - len(lead)
    if wave and b - a > 6:
        # a wave: the frames where the wrist turns at the left and right ends, so the stills show both sides
        import numpy as np
        import motion_check as M
        lat = M._smooth(((mo.P[sl, mo.j[s + "wrist"]] - mo.P[sl, mo.j[s + "upperarm"]]) * mo._right(sl)).sum(1))
        mid = float(np.median(lat[a:b + 1]))
        ext = [f for f in range(a + 1, b) if up[f] and (lat[f] - lat[f - 1]) * (lat[f + 1] - lat[f]) < 0]
        ext = sorted(sorted(ext, key=lambda f: -abs(lat[f] - mid))[:k])
        if len(ext) >= 2:
            picks = [round((sl.start + f) / mo.fps, 3) for f in ext]
            while len(picks) < k:  # fill the widest gap inside the hand-up time
                edges = [t_a] + picks + [t_b]
                i = max(range(len(edges) - 1), key=lambda q: edges[q + 1] - edges[q])
                picks = sorted(picks + [round((edges[i] + edges[i + 1]) / 2, 3)])
            return lead + picks
    return lead + [round(t_a + (t_b - t_a) * (i + 0.5) / k, 3) for i in range(k)]


# Image answers the second opinion may replace: the rest are about the prop or the body (real correction work)
REASK_SUSPECTS = {"pose_wrong", "motion_too_small", "unclear", "camera_framing"}


def image_judge(run, story, times, model="sonnet", only=None, mo=None, spans=None):
    """only: beat ids to ask about (second opinion); None = every beat. spans: beat id -> time range of its
    hand / wave check, where the hand frames are picked (wave_fix1: the check measured the second sentence,
    the frames came from the first, so numbers and pictures looked at different waves)."""
    import llm
    videos = sorted(glob.glob(os.path.join(run, "clip01_*.mp4")))
    if not videos:
        return {}, None
    sheets, lines = os.path.join(run, "sheets"), []
    os.makedirs(sheets, exist_ok=True)
    for sc, b in S.beats(story):
        if only is not None and b["id"] not in only:
            continue
        t0, t1 = times[b["id"]]
        p = contact_sheet(videos[-1], t0, t1, os.path.join(sheets, b["id"] + ".png"), times=nod_times(run, t0, t1) or hand_times(mo, b, *(spans or {}).get(b["id"], (t0, t1))))
        conds = "\n".join(f"    {i}. {c}" for i, c in enumerate(b["must_read_as"]))
        lines.append(f"- {b['id']}: image {os.path.basename(p)} ({t1 - t0:.1f} s, 6 frames left to right)\n{conds}")
    prompt = f"""Each image in this folder shows one beat of a 3D character animation as 6 frames, left to right.
Read every image with the Read tool. For every beat answer each condition with yes or no, judging only what the
frames show. The character holds an item in the {story['character'].get('item_hand', 'none')} hand.
If the answer is no, pick the most likely suspect:
  pose_wrong (the body does a different action), motion_too_small (right action, too faint to read),
  item_covers_face, body_shape (the character's proportions make it read wrong), camera_framing
  (the action is out of frame or hidden), unclear.
Write reasons in Japanese, one short sentence each.

{chr(10).join(lines)}
"""
    out, meta = llm.ask(prompt, IMAGE_SCHEMA, model=model, tools="Read", cwd=sheets, max_turns=len(lines) + 4,
                        label="image_judge" if only is None else "image_judge_second")
    return {b["id"]: b["answers"] for b in out["beats"]}, meta


def _changes(step, sentences):
    """Does this fix step change anything for these sentences? (a reword to the same text does not)"""
    if "seed" in step:
        return True
    for flag in ("hold_root", "nod_boost"):
        if flag in step:
            return any(not s.get(flag) for s in sentences)
    return any(("text" in step and s["text"] != step["text"]) or
               ("sec_max" in step and s["sec"] > step["sec_max"]) or
               ("sec_min" in step and s["sec"] < step["sec_min"]) for s in sentences)


def next_step(kind, attempt, sentences):
    """Fix for this round: the first step that still changes something for the current sentences
    (a reword already applied is skipped). After as many rounds as there are steps: None -> escalate."""
    steps = FIX_STEPS.get(kind, [{"seed": 1}])
    if attempt >= len(steps):
        return None
    return next((st for st in steps if _changes(st, sentences)), None)


def decide(beat, results, images, attempt):
    """-> (cause, action) for a beat with at least one failure."""
    motion_fail = [r for r in results if r["passed"] is False]
    img_fail = [a for a in images if not a["yes"]]
    if motion_fail:
        kind = next((r["kind"] for r in motion_fail if r["kind"] != "tmr"), None) or \
            next((c["kind"] for c in beat["checks"] if c["kind"] in FIX_STEPS), "tmr")
        step = next_step(kind, attempt, beat["sentences"])
        # a correction problem seen at the same time is kept, not hidden behind the motion failure
        also = sorted({a["suspect"] for a in img_fail} & CORRECTION_SUSPECTS)
        extra = {"also_correction": also} if also else {}
        if step and ("hold_root" in step or "nod_boost" in step):  # only the sentence the check measures
            step = {**step, "on": next((c.get("on") for c in beat["checks"] if c["kind"] == kind), None)}
        if step:
            return "generation", {"fix": step, "because": kind, **extra}
        return "interpretation", {"escalate": f"{kind} still fails after {attempt} fixes", **extra}
    if img_fail:
        sus = {a["suspect"] for a in img_fail}
        if sus & CORRECTION_SUSPECTS:
            return "correction", {"suspects": sorted(sus & CORRECTION_SUSPECTS),
                                  "reasons": [a["reason"] for a in img_fail]}
        # numbers are fine (or there are none) but it does not read right: cause unknown.
        # Try once more, then let the upper model rethink the beat (2026-10-09 the author).
        if attempt == 0:
            return "generation", {"fix": {"seed": 1}, "because": "image:" + ",".join(sorted(sus))}
        return "interpretation", {"escalate": "; ".join(a["reason"] for a in img_fail)}
    return None, None


def judge(run, use_tmr=False, use_images=False, attempt=0, joints=None):
    import motion_check as M
    story = json.load(open(os.path.join(run, "story.json"), encoding="utf-8"))
    plan = json.load(open(os.path.join(run, "beats.json"), encoding="utf-8"))
    ranges = json.load(open(os.path.join(run, "beat_ranges.json"), encoding="utf-8"))
    times = beat_times(plan, ranges)
    starts = sentence_starts(plan)
    npz = os.path.join(run, "clip01.npz")
    mo = M.Motion(npz if os.path.exists(npz) else os.path.join(run, "clip01.bvh"), joints)
    images, img_meta = ({}, None)
    hand_kinds = ("wave_left", "wave_right", "hand_up_left", "hand_up_right")  # a wave check first
    spans = {b["id"]: check_times(c, ranges[b["id"]], starts) for _, b in S.beats(story)
             for c in sorted(b["checks"], key=lambda c: hand_kinds.index(c["kind"]) if c["kind"] in hand_kinds else 9,
                             reverse=True) if c["kind"] in hand_kinds}
    if use_images:
        images, img_meta = image_judge(run, story, times, mo=mo, spans=spans)
    out = {"run": run, "attempt": attempt, "beats": [], "images": img_meta}
    rows = []
    for sc, b in S.beats(story):
        t0, t1 = times[b["id"]]
        m = mo.metrics(t0, t1)
        res = []
        for c in b["checks"]:
            p = S.check_params(c)
            c0, c1 = check_times(c, ranges[b["id"]], starts)
            if c["kind"] == "tmr":
                # TMR sees the generated body, not the head turn nod_boost.py adds (loop_cave6: nods -0.087
                # after a 2 x 11.8 deg boost), so a boosted beat is judged by the numbers and the image
                boosted = any(x.get("nod_boost") for x in b["sentences"])
                r = tmr_check(run, b, c0, c1, c, p) if use_tmr and not boosted else None
            else:
                r = M.evaluate(m if (c0, c1) == (t0, t1) else mo.metrics(c0, c1), c, p)
            res.append({"kind": c["kind"], "t": [round(c0, 2), round(c1, 2)], "passed": None if r is None else bool(r[0]),
                        "value": None if r is None else r[1], "expected": None if r is None else r[2]})
        rows.append((b, t0, t1, m, res))
    # The image judge's answer flips on the same kind of picture (loop test 2026-10-10: a walk read as
    # standing, a deep bow read as turning around). When every measured check passes and only the image
    # says it does not read right (not a correction suspect), ask once more about those beats; the
    # failure stands only if both answers say no.
    doubt = [b["id"] for b, _, _, _, res in rows
             if res and all(r["passed"] is not False for r in res) and any(r["passed"] for r in res)
             and any(not a["yes"] and a["suspect"] in REASK_SUSPECTS for a in images.get(b["id"], []))]
    if doubt:
        again, meta2 = image_judge(run, story, times, only=set(doubt), mo=mo, spans=spans)
        out["images_second"] = {"beats": doubt, "meta": meta2, "answers": again}
        for bid in doubt:
            second = {a["index"]: a for a in again.get(bid, [])}
            images[bid] = [a if a["yes"] or a["suspect"] not in REASK_SUSPECTS or a["index"] not in second
                           or not second[a["index"]]["yes"] else {**second[a["index"]], "first": a}
                           for a in images[bid]]
    # Numbers and TMR both pass but the image still says "a different action" twice: the picture is misread
    # (loop_cave6: a 54 deg bow seen from the front, top of the head towards the camera, read as turning
    # around in both answers). Measured evidence wins; the answer is kept as overruled.
    for b, _, _, _, res in rows:
        if res and all(r["passed"] is not False for r in res) and any(r["kind"] == "tmr" and r["passed"] for r in res):
            images[b["id"]] = [{**a, "yes": True, "overruled": "numbers and tmr pass"}
                               if not a["yes"] and a["suspect"] == "pose_wrong" else a
                               for a in images.get(b["id"], [])]
        # a measured wave (the wrist went side to side) beats stills that cannot show it (s2v_judge3: "the hand is
        # up but not waving" in both answers while hand_up and TMR passed)
        if res and all(r["passed"] is not False for r in res) and any(
                r["kind"] in ("wave_left", "wave_right") and r["passed"] for r in res):
            images[b["id"]] = [{**a, "yes": True, "overruled": "wave measured"}
                               if not a["yes"] and a["suspect"] in ("motion_too_small", "pose_wrong") else a
                               for a in images.get(b["id"], [])]
    for b, t0, t1, m, res in rows:
        imgs = images.get(b["id"], [])
        cause, action = decide(b, res, imgs, attempt)
        out["beats"].append({
            "id": b["id"], "intent_hash": S.intent_hash(b), "t": [round(t0, 2), round(t1, 2)],
            "passed": cause is None, "cause": cause, "action": action, "checks": res, "images": imgs,
            "metrics": {k: v for k, v in m.items() if not k.startswith("_")},
        })
    out["passed"] = all(b["passed"] for b in out["beats"])
    return out


def apply_fixes(plan, ranges, judgement, seed):
    """New plan for the next attempt from the 'generation' actions. Returns (plan, seed, changed)."""
    sents = [s for c in plan["clips"] for s in c["sentences"]]
    changed, new_seed = [], seed
    for b in judgement["beats"]:
        if b["cause"] != "generation":
            continue
        f = b["action"]["fix"]
        a, e = ranges[b["id"]]
        for s in sents[a:e]:
            if "text" in f and s["text"] != f["text"]:
                s["text"] = f["text"]
                changed.append(f"{b['id']}: text -> {f['text']}")
            if "sec_max" in f and s["sec"] > f["sec_max"]:
                s["sec"] = f["sec_max"]
                changed.append(f"{b['id']}: sec -> {f['sec_max']}")
            if "sec_min" in f and s["sec"] < f["sec_min"]:
                s["sec"] = f["sec_min"]
                changed.append(f"{b['id']}: sec -> {f['sec_min']}")
        for flag, what in (("hold_root", "hold the hips"), ("nod_boost", "boost the nod")):
            if f.get(flag):
                for s in (sents[a:e] if f.get("on") is None else sents[a + f["on"]:a + f["on"] + 1]):
                    if not s.get(flag):
                        s[flag] = True
                        changed.append(f"{b['id']}: {what} during '{s['text']}'")
        if "seed" in f:
            new_seed = int(seed) + f["seed"]
            changed.append(f"{b['id']}: seed -> {new_seed}")
    return plan, new_seed, changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--tmr", action="store_true")
    ap.add_argument("--images", action="store_true")
    ap.add_argument("--attempt", type=int, default=0)
    ap.add_argument("--joints", help="json {part: joint name} when the names are not found automatically")
    a = ap.parse_args()
    joints = json.load(open(a.joints, encoding="utf-8")) if a.joints else None
    res = judge(a.run, a.tmr, a.images, a.attempt, joints)
    path = os.path.join(a.run, f"judge_{a.attempt}.json")
    json.dump(res, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for b in res["beats"]:
        fails = [f"{c['kind']}={c['value']}" for c in b["checks"] if c["passed"] is False]
        fails += [f"image#{x['index']}:{x['suspect']}" for x in b["images"] if not x["yes"]]
        print(f"{b['id']:8s} {'OK ' if b['passed'] else 'NG '} {b['cause'] or '':15s} {' '.join(fails)}")
    print("->", path)


if __name__ == "__main__":
    main()
