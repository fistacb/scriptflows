"""Post-process (補正): make a bow no deeper than the script says ("軽くお辞儀" came out 40-72 deg).

  kimodo-venv\\Scripts\\python.exe bow_scale.py runs\\NAME\\clip01 POST.json   (script2video.py runs it after
  nod_boost.py when clip01_post.json has "bow" entries, between generation and retargeting)
POST.json entries with "kind": "bow": {"kind": "bow", "t0": 15.5, "t1": 18.5, "max_deg": 35, "min_deg": 15}
(entries without "kind" are nods, for nod_boost.py)

Kimodo bows 30-70 deg whatever the sentence (loop tests 2026-10-10: 29.3-71.9 deg for "A person bows."),
and the author chose to fix the depth after generation (2026-10-10). Per range, when the torso lean (hips -> neck,
the judge's bow measure) goes over max_deg, the forward part of the lean is scaled by
k = (max_deg - MARGIN) / lean_max, never below min_deg + MARGIN; ends fade over 0.2 s.
The upper body (everything above the hips) is rotated about the hips joint around the body's left-right axis,
so the legs and the hips stay where they are. The head's own drop against the torso (head pitch from where it
was when the range starts) is scaled by the same k about the Head joint: with the torso alone at 32 deg the head
still hung down at the full depth (bow_fix1 2026-10-10: top of the hat towards the camera).
Writes:
  clip01.npz       posed_joints with the upper body turned back, marked with bow_scale_deg; the input is
                   clip01.npz as nod_boost.py left it (its own copy clip01_prebow.npz when it is already marked)
  clip01_bow.json  per-frame extra pitch in degrees for retarget_kimodo.py --bow: "deg" (negative = less forward
                   lean) for the first spine bone, "head_deg" (nod_boost.py's sign: positive = head up) for the
                   head bone, both around the character's left-right axis
"""
import json
import os
import shutil
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion_check as M  # noqa: E402
from nod_boost import _rot, _taper, apply as turn_head, head_subtree  # noqa: E402

MARGIN = 3.0


def upper_body(bvh_path, names):
    """(hips index, indices above the hips) in posed_joints: every joint under a hips child that is not a leg."""
    b = M.Bvh(bvh_path)
    shift = len(b.names) - len(names)  # posed_joints has no Root
    j = M.find_joints(b.names)
    hips = j["hips"]
    legs = {j[k] for k in ("Lthigh", "Rthigh") if k in j}
    todo = [c for c, p in enumerate(b.parent) if p == hips and c not in legs]
    sub = []
    while todo:
        x = todo.pop()
        sub.append(x)
        todo += [c for c, p in enumerate(b.parent) if p == x]
    return hips - shift, sorted({x - shift for x in sub if x - shift >= 0})


def scale(stem, spec):
    spec = [r for r in spec if r.get("kind") == "bow"]
    if not spec:
        return []
    npz, pre = stem + ".npz", stem + "_prebow.npz"
    if "bow_scale_deg" in np.load(npz).files:  # rerun on the same clip: start from the unscaled one
        shutil.copy(pre, npz)
    else:
        shutil.copy(npz, pre)
    data = dict(np.load(npz))
    mo = M.Motion(npz)
    mo.P = data["posed_joints"]
    P = mo.P
    hips, sub = upper_body(stem + ".bvh", mo.names)
    right = mo._right(slice(0, mo.n))
    lean = mo.torso_lean(slice(0, mo.n))
    pitch, _ = mo.head_angles(slice(0, mo.n))
    extra, head_extra, report = np.zeros(mo.n), np.zeros(mo.n), []
    for r in spec:
        sl = mo.frames(r["t0"], r["t1"])
        a, b = sl.start, sl.stop
        top = float(lean[a:b].max())
        mx, mn = float(r.get("max_deg", 35.0)), float(r.get("min_deg", 15.0))
        if top <= mx:
            report.append({**r, "lean_max_deg": round(top, 1), "scaled": False})
            continue
        k = max(mx - MARGIN, mn + MARGIN) / top
        w = _taper(b - a, mo.fps)
        extra[a:b] += (k - 1.0) * np.clip(lean[a:b], 0, None) * w
        if pitch is not None:  # the head's drop below where it was at the start, scaled the same way
            head_extra[a:b] += (k - 1.0) * np.clip(pitch[a:b] - pitch[a], None, 0) * w
        report.append({**r, "lean_max_deg": round(top, 1), "scaled": True, "k": round(k, 3)})
    # which way round is "back" depends on the axis convention: take the sign that lowers the lean
    best = None
    for sgn in (1.0, -1.0):
        Q = P.copy()
        for j in sub:
            Q[:, j] = P[:, hips] + _rot(P[:, j] - P[:, hips], right, sgn * extra)
        mo.P = Q
        after = mo.torso_lean(slice(0, mo.n))
        err = float(np.abs(after - (lean + extra)).max())
        if best is None or err < best[0]:
            best = (err, Q, after)
    mo.P = P
    err, Q, after = best
    if pitch is not None and np.abs(head_extra).max() > 0:
        head, hsub = head_subtree(stem + ".bvh", mo.names)
        rgt = mo._right(slice(0, mo.n))
        # the Head pivot sits above Neck1, where the pitch is measured from, so one turn falls short (21.6 of
        # 30 deg drop left instead of 16 in a test): scale the turn once by what it achieved
        mo.P = Q
        p0, _ = mo.head_angles(slice(0, mo.n))
        mo.P = turn_head(Q, head, hsub, rgt, head_extra)
        p1, _ = mo.head_angles(slice(0, mo.n))
        got = p1 - p0
        if float(got @ got) > 1e-9:
            head_extra = head_extra * float(head_extra @ got) / float(got @ got)
        Q = turn_head(Q, head, hsub, rgt, head_extra)
        mo.P = Q
        p2, _ = mo.head_angles(slice(0, mo.n))
        mo.P = P
        for x in report:
            sl = mo.frames(x["t0"], x["t1"])
            x["head_drop_deg"] = round(float(pitch[sl.start] - pitch[sl].min()), 1)
            x["head_drop_after_deg"] = round(float(p2[sl.start] - p2[sl].min()), 1)
    for x in report:
        sl = mo.frames(x["t0"], x["t1"])
        x["lean_after_deg"] = round(float(after[sl].max()), 1)
    data["posed_joints"] = Q.astype(data["posed_joints"].dtype)
    data["bow_scale_deg"] = extra.astype(np.float32)
    data["bow_head_deg"] = head_extra.astype(np.float32)
    np.savez(npz, **data)
    json.dump({"fps": mo.fps, "axis": "character left-right (pitch, negative = less forward lean)",
               "deg": [round(float(x), 3) for x in extra], "head_deg": [round(float(x), 3) for x in head_extra],
               "ranges": report, "fit_err_deg": round(err, 2)},
              open(stem + "_bow.json", "w", encoding="utf-8"), ensure_ascii=False)
    return report


if __name__ == "__main__":
    rep = scale(sys.argv[1], json.load(open(sys.argv[2], encoding="utf-8")))
    print(json.dumps(rep, ensure_ascii=False))
