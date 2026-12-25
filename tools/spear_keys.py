"""Hand keys for a held weapon, as Kimodo end-effector constraints (2026-10-23, 鹿獣人 deer_spear2).

The weapon used to be laid on after the motion (retarget_kimodo.py two_hands), with the arms pulled onto it by IK:
the body moved as if it held nothing and only the arms were fitted (user: 武器を中心に動きが作られてるので擦り合わせ
がおかしい). This puts the hands where the technique wants them, on frames of a first motion, and hands them to
Kimodo, which then makes the whole body (shoulders, chest, hips, steps) around them.

  kimodo-venv\\Scripts\\python.exe spear_keys.py CLIP.npz BEATS.json CHARACTER.json CLIP_INDEX OUT_constraints.json

character.json items[].two_hands.keys (metres of Kimodo's own human, from the Hips, as [right, forward, up]):
  "keys": {"every": 15,
           "carry":  {"R": [...]},                       # out of the two-hand sentences (walking with it)
           "stance": {"R": [...], "L": [...]},            # two-hand sentences
           "thrust": {"R": [...], "L": [...], "at": 0.45, "words": ["thrust", "stab", "lunge"]}}
A two-hand sentence whose text has one of the words gets a thrust key at `at` of it and a stance key near its end.
Each key bends that arm (shoulder-elbow-wrist, two-bone IK, elbow toward elbow_hint) so the wrist reaches the place.
"""
import json
import math
import sys

import numpy as np
import torch

from kimodo.constraints import LeftHandConstraintSet, RightHandConstraintSet
from kimodo.skeleton import SOMASkeleton77
from kimodo.skeleton.kinematics import fk

FPS = 30


def unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else v


def rot_between(a, b):
    """3x3 rotation turning direction a onto b (shortest)."""
    a, b = unit(a), unit(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-9:
        if c > 0:
            return np.eye(3)
        p = unit(np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0]))
        return 2.0 * np.outer(p, p) - np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))


def _chain(name, parent):
    """name and all its ancestors."""
    while name is not None:
        yield name
        name = parent.get(name)


def main():
    npz, beats_p, char_p, ci, out = sys.argv[1:6]
    d = np.load(npz)
    beats = json.load(open(beats_p, encoding="utf-8"))
    char = json.load(open(char_p, encoding="utf-8"))
    th = next(i.get("two_hands") for i in char["items"] if i.get("two_hands"))
    keys = th["keys"]
    sk = SOMASkeleton77()
    idx = {n: i for i, n in enumerate(sk.bone_order_names)}
    loc = torch.tensor(d["local_rot_mats"])
    root = torch.tensor(d["root_positions"])
    grot, pos, _ = fk(loc, root, sk)
    err = float((pos - torch.tensor(d["posed_joints"])).abs().max())
    print("FK check max error", round(err, 5))
    grot, pos = grot.numpy().copy(), pos.numpy().copy()
    n = len(pos)
    up_i = int(np.argmax(np.abs(pos[0, idx["Head"]] - pos[0, idx["Hips"]])))
    up = np.zeros(3)
    up[up_i] = 1.0

    def frame_axes(f):
        left = pos[f, idx["LeftLeg"]] - pos[f, idx["RightLeg"]]
        left = unit(left - up * left.dot(up))
        return unit(np.cross(left, up)), -left  # (forward, right): checked against the walk below

    fwd0, _ = frame_axes(0)
    walk = pos[min(n - 1, 45), idx["Hips"]] - pos[0, idx["Hips"]]
    sign = 1.0 if np.dot(walk - up * walk.dot(up), fwd0) >= 0 else -1.0
    print("up axis", up_i, "forward sign", sign, "walk dir . fwd", round(float(np.dot(unit(walk), fwd0)), 2))

    # sentence spans of this clip, in frames
    sents = beats["clips"][int(ci)]["sentences"]
    spans, t = [], 0.0
    for s in sents:
        spans.append((round(t * FPS), round((t + s["sec"]) * FPS), s))
        t += s["sec"]
    every = int(keys.get("every", 15))
    words = [w.lower() for w in keys.get("thrust", {}).get("words", ["thrust", "stab", "lunge", "jab"])]
    plan = []  # (frame, kind)
    two = [(a, b) for a, b, s in spans if s.get("grip") == "two_hands"]
    for a, b, s in spans:
        if s.get("grip") == "two_hands":
            if "thrust" in keys and any(w in s["text"].lower() for w in words):
                peak = a + int((b - a) * float(keys["thrust"].get("at", 0.45)))
                if "windup" in keys:  # drawn back just before (the coil the thrust comes out of)
                    plan.append((max(a, peak - int(float(keys["windup"].get("before", 0.4)) * FPS)), "windup"))
                plan.append((peak, "thrust"))
                plan.append((b - max(3, (b - a) // 10), "stance"))
            elif "stance" in keys:
                plan += [(f, "stance") for f in range(a + 10, b, every)]
        elif "carry" in keys:
            plan += [(f, "carry") for f in range(a + 5, b, every)
                     if not any(ta - 12 <= f < tb for ta, tb in two)]
    plan = [(min(f, n - 1), k) for f, k in plan if f < n]
    print("keys", plan)

    side_names = {"R": ("RightArm", "RightForeArm", "RightHand"), "L": ("LeftArm", "LeftForeArm", "LeftHand")}
    hint = keys.get("elbow_hint", {"R": [0.3, -0.3, -1.0], "L": [-0.2, 0.0, -1.0]})  # [right, forward, up]
    new_grot = grot.copy()
    sets = {"R": [], "L": []}
    parent = {c: p for c, p in sk.bone_order_names_with_parents}
    subtree = {}
    for top in ("RightArm", "LeftArm"):
        subtree[top] = [j for j, nme in enumerate(sk.bone_order_names)
                        if any(x == top for x in _chain(nme, parent))]
    root_new = root.clone()
    for f, kind in plan:
        fwd, right = frame_axes(f)
        fwd = fwd * sign
        right = unit(np.cross(fwd, up)) * (1 if np.dot(np.cross(fwd, up), right) > 0 else -1)
        # lunge: [forward, down] m, the whole body moved there at this key (the step into the thrust); the legs are
        # Kimodo's to make, only the hands and the root are held
        lg = keys[kind].get("lunge", [0.0, 0.0]) if isinstance(keys[kind], dict) else [0.0, 0.0]
        delta = fwd * float(lg[0]) - up * float(lg[1])
        root_new[f] = root[f] + torch.tensor(delta, dtype=root.dtype)
        hips = pos[f, idx["Hips"]] + delta
        for side, rel in keys[kind].items():
            if side not in side_names:
                continue
            a_n, e_n, w_n = side_names[side]
            S, E, W = pos[f, idx[a_n]] + delta, pos[f, idx[e_n]] + delta, pos[f, idx[w_n]] + delta
            la, lb = np.linalg.norm(E - S), np.linalg.norm(W - E)
            T = hips + right * rel[0] + fwd * rel[1] + up * rel[2]
            st = T - S
            dist = min(np.linalg.norm(st), 0.98 * (la + lb))
            u = unit(st)
            T = S + u * dist
            h = np.array(hint[side])
            hv = right * h[0] + fwd * h[1] + up * h[2]
            v = unit(hv - u * hv.dot(u))
            cos_a = (la * la + dist * dist - lb * lb) / (2 * la * dist)
            al = math.acos(max(-1.0, min(1.0, cos_a)))
            E2 = S + la * (math.cos(al) * u + math.sin(al) * v)
            R1 = rot_between(E - S, E2 - S)
            R2 = rot_between(R1 @ (W - E), T - E2)
            # the arm subtree: the upper arm turned by R1, the forearm and everything below it by R2 @ R1
            # (positions follow from the rotations: FK below)
            for j in subtree[a_n]:
                new_grot[f, j] = (R1 if sk.bone_order_names[j] == a_n else R2 @ R1) @ grot[f, j]
            sets[side].append(f)
    # recompute positions properly from the new global rotations (local rotations, then FK)
    gt = torch.tensor(new_grot)
    newloc = sk.global_rots_to_local_rots(gt)
    g2, p2, _ = fk(newloc, root_new, sk)
    g2, p2 = g2.numpy(), p2.numpy()
    for side in "RL":
        if not sets[side]:
            continue
        w_n = side_names[side][2]
        errs = []
        for f, kind in plan:
            if f in sets[side] and side in keys[kind]:
                fwd, right = frame_axes(f)
                fwd = fwd * sign
                right = unit(np.cross(fwd, up)) * (1 if np.dot(np.cross(fwd, up), right) > 0 else -1)
                rel = keys[kind][side]
                T = p2[f, idx["Hips"]] + right * rel[0] + fwd * rel[1] + up * rel[2]  # the moved hips (lunge)
                errs.append(round(float(np.linalg.norm(p2[f, idx[w_n]] - T)), 3))
        print("wrist to target", side, errs)
    out_l = []
    for side, cls in (("R", RightHandConstraintSet), ("L", LeftHandConstraintSet)):
        fr = sorted(set(sets[side]))
        if not fr:
            continue
        fi = torch.tensor(fr)
        c = cls(sk, fi, torch.tensor(p2[fr]), torch.tensor(g2[fr]), None)
        info = c.get_save_info()
        out_l.append({k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in info.items()})
    json.dump(out_l, open(out, "w", encoding="utf-8"))
    print("WROTE", out, [(e["type"], len(e["frame_indices"])) for e in out_l])


if __name__ == "__main__":
    main()
