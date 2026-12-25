"""Kimodo root2d constraint that holds the hips still during the sentences marked hold_root in story.json.

  kimodo-venv\\Scripts\\python.exe hold_root.py STORY.json PREV_RUN OUT_constraints.json

The hips are pinned where PREV_RUN's motion was when the held sentence started (loop.py passes a prepass with the
same sentences and seed, so the walk before it keeps its own length). Frame 0 is pinned too. Coordinates: npz
smooth_root_pos (x, z): the same system as root2d (root2d_test 2026-10-10: within 0.06 m).
Generated with: kgen_cached.py ... --constraints OUT (kimodo 1.0.0 generate.py, root2d in kimodo\\constraints.py).
Writes nothing and exits 0 when no sentence is held.

  hold_root.py --auto STORY.json RUN OUT_constraints.json

The run that is not judged (script2video.py --story): RUN's own clip01 is measured, and every sentence with a
"still" check that keeps walking is held, with the still sentences right after it (diver_intro 2026-12-25: two
"stands still" in a row walked 2.6 and 3.1 m). Held sentences in a row share the first one's spot. After writing
the constraints script2video.py generates the clip again. "--measure STORY RUN" only prints the distances.
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import story_schema as S  # noqa: E402

SLOW = 1.0  # s: the last part of the sentence before a hold, where the walk slows down to a stop
FPS = 30


def starts(secs):
    out, t = [], 0.0
    for s in secs:
        out.append(t)
        t += s
    return out, t


def still_max(beat, k):
    """The "still" check that covers sentence k of the beat: its limit in m, or None."""
    for c in beat.get("checks") or []:
        if c["kind"] == "still" and c.get("on") in (None, k):
            return float(S.check_params(c)["max_m"])
    return None


def measure(story, run):
    """Every sentence with a "still" check: (beat, index, text, metres moved, limit)."""
    root = np.load(os.path.join(run, "clip01.npz"))["smooth_root_pos"][:, [0, 2]]
    out, t = [], 0.0
    for sc in story["scenes"]:
        for b in sc["beats"]:
            for k, s in enumerate(b["sentences"]):
                f0, f1 = int(round(t * FPS)), min(int(round((t + float(s["sec"])) * FPS)), len(root) - 1)
                t += float(s["sec"])
                lim = still_max(b, k)
                if lim is not None and f0 < f1:
                    out.append((b["id"], k, s["text"], float(np.linalg.norm(root[f0:f1 + 1] - root[f0], axis=1).max()), lim))
    return out


def auto(story_path, run, out_path):
    story = json.load(open(story_path, encoding="utf-8"))
    got = {(b, k): (d, lim) for b, k, _, d, lim in measure(story, run)}
    held = False  # the sentence before is held
    for sc in story["scenes"]:
        for b in sc["beats"]:
            for k, s in enumerate(b["sentences"]):
                d, lim = got.get((b["id"], k), (None, None))
                # once the clip is made again, the ones close to the limit are held too: a new motion can tip them over
                held = d is not None and (d > lim / 2 or held)
                if held:
                    s["hold_root"] = True
                    print(f"hold_root: {b['id']} '{s['text']}' moves {d:.2f} m (limit {lim:g} m)", flush=True)
    if not any(d > lim for d, lim in got.values()):
        return 0  # nothing walks: no second generation
    return write(story, run, out_path)


def main(story_path, prev_run, out_path):
    return write(json.load(open(story_path, encoding="utf-8")), prev_run, out_path)


def write(story, prev_run, out_path):
    sents = [(b["id"], k, s) for sc in story["scenes"] for b in sc["beats"] for k, s in enumerate(b["sentences"])]
    if not any(s.get("hold_root") for _, _, s in sents):
        return 0
    new_t, total = starts([float(s["sec"]) for _, _, s in sents])
    if total > 60.0:  # script2video splits longer plans into several clips; frames would not line up
        print("hold_root: plan longer than one clip, no constraint", flush=True)
        return 0
    plan = json.load(open(os.path.join(prev_run, "beats.json"), encoding="utf-8"))
    _, ranges = S.to_plan(story)
    rp = os.path.join(prev_run, "beat_ranges.json")
    if os.path.exists(rp):
        ranges = json.load(open(rp, encoding="utf-8"))
    prev_t, _ = starts([float(s["sec"]) for c in plan["clips"][:1] for s in c["sentences"]])
    root = np.load(os.path.join(prev_run, "clip01.npz"))["smooth_root_pos"]
    xz = lambda f: [round(float(root[f, 0]), 4), round(float(root[f, 2]), 4)]  # noqa: E731
    frames, points = [0], [xz(0)]
    p = None  # where the sentence before is held
    off = [0.0, 0.0]  # how far the holds so far moved the path: the walks between them keep their length
    for i, (bid, k, s) in enumerate(sents):
        a = ranges.get(bid, [None])[0]
        t_prev = prev_t[a + k] if a is not None and a + k < len(prev_t) else new_t[i]
        if not s.get("hold_root"):
            if p:
                q = xz(min(int(round(t_prev * FPS)), len(root) - 1))
                off, p = [p[0] - q[0], p[1] - q[1]], None
            continue
        if not p:
            # The way to the stop is pinned too, along RUN's own path, slowing down over the last second. With only
            # the stop pinned the body jumped 0.4 m in one frame at the start of it (diver_intro 2026-12-25).
            f_end, n = t_prev * FPS, int(round((float(sents[i - 1][2]["sec"]) if i else 0.0) * FPS))
            slow = min(SLOW * FPS, n)

            def at(back):
                """RUN's path `back` frames before the hold, moved by the holds so far."""
                u = max(0.0, slow - back)  # frames into the slow-down
                q = min(max(f_end - max(back, slow) + (u - u * u / (2 * slow) if slow else 0.0), 0.0), len(root) - 1.0)
                a0, w = int(q), q - int(q)
                v = root[a0] * (1 - w) + root[min(a0 + 1, len(root) - 1)] * w
                return [round(float(v[0]) + off[0], 4), round(float(v[2]) + off[1], 4)]
            p = at(0)
            for back in range(n, 0, -1):
                f = int(round(new_t[i] * FPS)) - back
                if f not in frames and f > 0:
                    frames.append(f)
                    points.append(at(back))
        f0 = int(round(new_t[i] * FPS))
        f1 = min(int(round((new_t[i] + float(s["sec"])) * FPS)), int(round(total * FPS)) - 1)
        for f in range(max(f0, 1), f1 + 1):
            if f not in frames:
                frames.append(f)
                points.append(p)
        print(f"hold_root: {bid} '{s['text']}' frames {f0}-{f1} at {p}", flush=True)
    json.dump([{"type": "root2d", "frame_indices": frames, "smooth_root_2d": points}],
              open(out_path, "w", encoding="utf-8"))
    return 0


if __name__ == "__main__":
    if sys.argv[1] == "--auto":
        sys.exit(auto(*sys.argv[2:5]))
    if sys.argv[1] == "--measure":
        for b, k, text, d, lim in measure(json.load(open(sys.argv[2], encoding="utf-8")), sys.argv[3]):
            print(f"still: {b} '{text}' moves {d:.2f} m" + ("" if d <= lim else f"  STILL WALKING (limit {lim:g} m)"))
        sys.exit(0)
    sys.exit(main(*sys.argv[1:4]))
