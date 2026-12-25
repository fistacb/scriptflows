"""Post-process (補正): make a too-small nod readable by adding head pitch in the nod's time range.

  kimodo-venv\\Scripts\\python.exe nod_boost.py runs\\NAME\\clip01 SPEC.json   (script2video.py runs it when
  clip01_post.json is there, between generation and retargeting)
SPEC.json: [{"t0": 11.0, "t1": 17.0, "count": 2, "amp_deg": 12, "gain": 2.5}, ...]

Kimodo makes nods of 3-6 deg that the eye cannot read, whatever the sentence or seed (loop tests
2026-10-10); the author chose to fix it after generation (2026-10-10). Per range:
  1. amplify the nod that is there: the head pitch minus its slow trend (1 s average), times gain
  2. if that still gives fewer than `count` nods of min_amp_deg, add `count` plain down-and-up nods of
     amp_deg instead (centre 70 % of the range)
  ends fade in and out over 0.2 s so the head does not pop.
Writes:
  clip01.npz         posed_joints with the head, head end and eyes rotated about the Head joint around the
                     body's left-right axis (so judge.py measures the boosted nod), marked with nod_boost_deg;
                     the original is kept as clip01_raw.npz and is the input when the npz is already marked
  clip01_nod.json    per-frame extra pitch in degrees (negative = head down) for retarget_kimodo.py, which
                     rotates the head bone by it around the character's left-right axis
"""
import json
import os
import shutil
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_check as M  # noqa: E402

FADE_S = 0.2
TREND_S = 1.0


def _rot(v, axis, deg):
    """Rodrigues: rotate v [T,3] around unit axis [T,3] by deg [T]."""
    a = np.radians(deg)[:, None]
    return v * np.cos(a) + np.cross(axis, v) * np.sin(a) + axis * np.einsum("fi,fi->f", axis, v)[:, None] * (1 - np.cos(a))


def _taper(n, fps):
    k = max(1, min(int(FADE_S * fps), n // 2))
    w = np.ones(n)
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, k))
    w[:k], w[n - k:] = ramp, ramp[::-1]
    return w


def head_subtree(bvh_path, names):
    """Indices (in posed_joints) of the Head joint and everything under it."""
    b = M.Bvh(bvh_path)
    shift = len(b.names) - len(names)  # posed_joints has no Root
    head = M.find_joints(b.names)["head"]
    sub, todo = [], [head]
    while todo:
        j = todo.pop()
        sub.append(j)
        todo += [c for c, p in enumerate(b.parent) if p == j]
    # Kimodo SOMA: Jaw and the eyes hang off Neck2 beside Head, but they are part of the head
    sub += [i for i, n in enumerate(b.names) if any(k in n.lower() for k in ("eye", "jaw"))]
    return head - shift, sorted({j - shift for j in sub if j - shift >= 0})


def apply(P, head, sub, right, extra):
    """Rotate the head subtree about the Head joint. extra: degrees per frame (0 outside the ranges)."""
    P = P.copy()
    piv = P[:, head]
    for j in sub:
        if j != head:
            P[:, j] = piv + _rot(P[:, j] - piv, right, extra)
    return P


def boost(stem, spec, min_amp=6.0):
    npz, raw = stem + ".npz", stem + "_raw.npz"
    if "nod_boost_deg" not in np.load(npz).files:  # fresh from Kimodo (also after a regeneration)
        shutil.copy(npz, raw)
    data = dict(np.load(raw))
    mo = M.Motion(npz)  # names come from clip01.bvh next to it
    mo.P = data["posed_joints"]  # always boost the original, also on a rerun
    names, P, fps = mo.names, mo.P, mo.fps
    head, sub = head_subtree(stem + ".bvh", names)
    sl = slice(0, mo.n)
    pitch, _ = mo.head_angles(sl)
    right = mo._right(sl)
    trend = M._smooth(pitch, max(3, int(TREND_S * fps)))
    extra, report = np.zeros(mo.n), []
    for r in [r for r in spec if r.get("kind", "nod") == "nod"]:  # "bow" entries are for bow_scale.py
        a, b = mo.frames(r["t0"], r["t1"]).start, mo.frames(r["t0"], r["t1"]).stop
        n, w = b - a, _taper(b - a, fps)
        count, amp = int(r.get("count", 2)), float(r.get("amp_deg", 12.0))
        tried = []
        for mode in ("amplify", "add"):
            if mode == "amplify":
                e = (float(r.get("gain", 2.5)) - 1.0) * (pitch[a:b] - trend[a:b]) * w
            else:  # count plain nods: down then back, in the centre 70 % of the range
                u = np.clip((np.arange(n) / max(n - 1, 1) - 0.15) / 0.7, 0, 1)
                e = -amp * np.sin(np.pi * count * u) ** 2
            # the Head pivot sits above Neck1, where the judge measures from, so the added nod may need more;
            # an amplified nod is not scaled further (it keeps its own shape, a sideways tilt in loop_cave7 r3)
            for scale in ((1.0,) if mode == "amplify" else (1.0, 1.5, 2.0)):
                ex = extra.copy()
                ex[a:b] += e * scale
                Q = apply(P, head, sub, right, ex)
                m2 = _measure(mo, Q, a, b)
                sw = M.swings(m2, min_amp)
                tried.append({"mode": mode, "scale": scale, "count": len(sw) // 2,
                              "amp_deg": round(float(max(sw)), 1) if sw else 0.0})
                # an amplified nod that adds only a few degrees passes the count but reads as a head tilt
                # (loop_cave7 r3: 4.5 deg added); it must add at least 3/4 of amp_deg somewhere
                big = mode == "add" or np.abs(e * scale).max() >= 0.75 * amp
                tried[-1]["big_enough"] = bool(big)
                if len(sw) // 2 >= count and big:
                    break
            if tried[-1]["count"] >= count and tried[-1]["big_enough"]:
                break
        extra = ex
        report.append({**r, "used": tried[-1], "tried": tried})
    data["posed_joints"] = apply(P, head, sub, right, extra).astype(data["posed_joints"].dtype)
    data["nod_boost_deg"] = extra.astype(np.float32)
    np.savez(npz, **data)
    json.dump({"fps": fps, "pivot": names[head], "axis": "character left-right (pitch, negative = head down)",
               "deg": [round(float(x), 3) for x in extra], "ranges": report},
              open(stem + "_nod.json", "w", encoding="utf-8"), ensure_ascii=False)
    return report


def _measure(mo, Q, a, b):
    """Judge's head pitch (motion_check.Motion.head_angles) on boosted positions, frames a..b."""
    saved = mo.P
    mo.P = Q
    try:
        pitch, _ = mo.head_angles(slice(a, b))
    finally:
        mo.P = saved
    return pitch


if __name__ == "__main__":
    rep = boost(sys.argv[1], json.load(open(sys.argv[2], encoding="utf-8")))
    print(json.dumps(rep, ensure_ascii=False))
