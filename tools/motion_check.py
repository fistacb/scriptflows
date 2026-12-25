"""Numbers from a Kimodo motion, per time range: torso lean, head nod/shake, hands up, travel, airborne.

Measured on the generated human motion (before retargeting), so a failure here means the motion
itself is wrong; a pass here with a failed image check points at retargeting / props / camera.

  python motion_check.py clip01.npz            -> joints found, units, per-second summary
  python motion_check.py clip01.npz 9.0 13.0   -> metrics for 9.0-13.0 s
Input: Kimodo .npz (posed_joints, metres, Y-up, 30 fps; joint names from the .bvh next to it,
without Root - same as gen_record.py), or any .bvh (positions by forward kinematics).
Everything is computed from joint positions only.
Needs numpy only (kimodo venv or system Python with numpy).
"""
import json
import re
import sys

import numpy as np

SMOOTH = 5  # frames, moving average before counting swings


# ---------- BVH ----------
class Bvh:
    def __init__(self, path):
        self.names, self.parent, self.offset, self.channels, self.end = [], [], [], [], {}
        tok = open(path, encoding="utf-8", errors="replace").read().split()
        i, stack = 0, []
        while tok[i] != "MOTION":
            t = tok[i]
            if t in ("ROOT", "JOINT"):
                self.names.append(tok[i + 1])
                self.parent.append(stack[-1] if stack else -1)
                self.channels.append([])
                self.offset.append(np.zeros(3))
                stack.append(len(self.names) - 1)
                i += 2
            elif t == "End":  # End Site { OFFSET x y z }
                j = stack[-1]
                k = tok.index("OFFSET", i)
                self.end[j] = np.array([float(x) for x in tok[k + 1:k + 4]])
                i = tok.index("}", k) + 1
            elif t == "OFFSET":
                self.offset[stack[-1]] = np.array([float(x) for x in tok[i + 1:i + 4]])
                i += 4
            elif t == "CHANNELS":
                n = int(tok[i + 1])
                self.channels[stack[-1]] = tok[i + 2:i + 2 + n]
                i += 2 + n
            elif t == "}":
                stack.pop()
                i += 1
            else:
                i += 1
        nf = int(tok[tok.index("Frames:", i) + 1])
        k = tok.index("Time:", i)
        self.dt = float(tok[k + 1])
        vals = np.array(tok[k + 2:], dtype=float)
        self.data = vals.reshape(nf, -1)
        self.n = nf
        self.fk()

    def fk(self):
        nj, nf = len(self.names), self.n
        self.pos = np.zeros((nf, nj, 3))
        self.rot = np.zeros((nf, nj, 3, 3))
        col = 0
        for j in range(nj):
            ch = self.channels[j]
            v = self.data[:, col:col + len(ch)]
            col += len(ch)
            R = np.broadcast_to(np.eye(3), (nf, 3, 3)).copy()
            t = np.broadcast_to(self.offset[j], (nf, 3)).copy()
            if j == 0 and any(c.endswith("position") for c in ch):
                t[:] = 0  # root: the position channels are the world position
            for c, name in enumerate(ch):
                if name.endswith("position"):
                    t[:, "XYZ".index(name[0])] += v[:, c]
                else:
                    R = R @ _axis_rot(name[0], np.radians(v[:, c]))
            p = self.parent[j]
            if p < 0:
                self.rot[:, j], self.pos[:, j] = R, t
            else:
                self.rot[:, j] = self.rot[:, p] @ R
                self.pos[:, j] = self.pos[:, p] + np.einsum("fij,fj->fi", self.rot[:, p], t)

    def end_pos(self, j):
        """World position of joint j's End Site (or None)."""
        if j not in self.end:
            return None
        return self.pos[:, j] + np.einsum("fij,j->fi", self.rot[:, j], self.end[j])


def _axis_rot(ax, a):
    c, s = np.cos(a), np.sin(a)
    R = np.zeros((len(a), 3, 3))
    i = "XYZ".index(ax)
    j, k = [x for x in range(3) if x != i]
    R[:, i, i] = 1
    R[:, j, j], R[:, j, k], R[:, k, j], R[:, k, k] = c, -s, s, c
    if ax == "Y":  # keep right-handed sign for Y
        R[:, j, k], R[:, k, j] = s, -s
    return R


# ---------- joint lookup by name ----------
def _tokens(name):
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return [t.lower() for t in re.split(r"[^A-Za-z0-9]+|(?<=[a-z])(?=\d)", s) if t]


def _side(tokens):
    if "left" in tokens or "l" in tokens:
        return "L"
    if "right" in tokens or "r" in tokens:
        return "R"
    return ""


PARTS = {  # part -> token sets, first match wins (hierarchy order)
    "hips": [{"hips"}, {"pelvis"}, {"hip"}],
    "neck": [{"neck"}],
    "head": [{"head"}],
    "thigh": [{"up", "leg"}, {"upleg"}, {"thigh"}, {"hip"}, {"femur"}, {"leg"}],  # Kimodo SOMA: LeftLeg = thigh
    "upperarm": [{"arm"}, {"upper", "arm"}, {"upperarm"}, {"shoulder"}],
    "wrist": [{"hand"}, {"wrist"}],
    "foot": [{"foot"}, {"ankle"}],
    "toe": [{"toe", "base"}, {"toe"}, {"toes"}, {"ball"}],
    "eye": [{"eye"}],
    "headend": [{"head", "end"}, {"head", "top"}],
}
BAD = {"head": {"end", "top", "nub", "site"}, "thigh": {"shin", "lower", "fore"}, "toe": {"end"}, "upperarm": {"fore", "lower"}, "wrist": {"index", "thumb", "middle",
                                                                                     "ring", "pinky", "finger"}}


def find_joints(names, override=None):
    """Map body parts to joint indices. override: {"neck": "Neck1", ...} when the names are unusual."""
    out, toks = {}, [_tokens(n) for n in names]
    for part, sets in PARTS.items():
        for side in (["L", "R"] if part in ("thigh", "upperarm", "wrist", "foot", "toe", "eye") else [""]):
            for want in sets:
                hit = [j for j, t in enumerate(toks)
                       if want <= set(t) and _side(t) == side and not (BAD.get(part, set()) & set(t))]
                if hit:
                    out[side + part] = hit[0]
                    break
    out.setdefault("hips", 0)
    for k, v in (override or {}).items():
        out[k] = names.index(v)
    return out


def bvh_names(path):
    names = []
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r"\s*(ROOT|JOINT)\s+(\S+)", line)
        if m:
            names.append(m.group(2))
        if line.startswith("MOTION"):
            break
    return names


def load_positions(path):
    """-> (names, positions [T, J, 3], fps)."""
    if path.endswith(".npz"):
        pj = np.load(path)["posed_joints"]
        names = bvh_names(path[:-4] + ".bvh")
        if len(names) == pj.shape[1] + 1:
            names = names[1:]  # posed_joints has no Root (gen_record.py)
        return names, pj, 30.0
    b = Bvh(path)
    ends = sorted(b.end)
    pos = np.concatenate([b.pos] + [b.end_pos(j)[:, None] for j in ends], axis=1)
    return b.names + [b.names[j] + "End" for j in ends], pos, 1.0 / b.dt


# ---------- metrics ----------
def _smooth(x, n=SMOOTH):
    if len(x) < n:
        return x
    k = np.ones(n) / n
    pad = np.pad(x, (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(pad, k, mode="valid")


def swings(sig, min_amp):
    """Back-and-forth movements of at least min_amp (hysteresis on the smoothed signal). Returns amplitudes.
    One nod (down and back up) is two swings."""
    sig = _smooth(np.asarray(sig, dtype=float))
    ext, hi, lo, direction = [sig[0]], sig[0], sig[0], 0
    for v in sig[1:]:
        hi, lo = max(hi, v), min(lo, v)
        if direction >= 0 and hi - v >= min_amp:
            ext.append(hi)
            direction, lo = -1, v
        elif direction <= 0 and v - lo >= min_amp:
            ext.append(lo)
            direction, hi = 1, v
    ext.append(hi if direction == 1 else lo if direction == -1 else sig[-1])
    return [abs(b - a) for a, b in zip(ext, ext[1:]) if abs(b - a) >= min_amp]


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _signed_angle(a, b, axis):
    """Angle from a to b around axis (all [T,3], axis unit), degrees, after projecting onto the plane."""
    a = a - np.einsum("fi,fi->f", a, axis)[:, None] * axis
    b = b - np.einsum("fi,fi->f", b, axis)[:, None] * axis
    return np.degrees(np.arctan2(np.einsum("fi,fi->f", np.cross(a, b), axis), np.einsum("fi,fi->f", a, b)))


class Motion:
    def __init__(self, path, override=None):
        self.names, self.P, self.fps = load_positions(path)
        self.n = self.P.shape[0]
        self.j = find_joints(self.names, override)
        P, j = self.P, self.j
        top = P[:, j.get("headend", j.get("head", j.get("neck", 0)))]
        d = (top - P[:, j["hips"]]).mean(0)
        self.up_axis = int(np.argmax(np.abs(d)))
        self.up = np.zeros(3)
        self.up[self.up_axis] = np.sign(d[self.up_axis])
        # units: hips-to-head of a person is ~0.5-0.8 m
        self.scale = 0.01 if np.linalg.norm(d) > 10 else 1.0
        feet = [j[k] for k in ("Lfoot", "Rfoot", "Ltoe", "Rtoe") if k in j]
        self.floor = (P[:, feet] @ self.up).min() if feet else None  # same rule as gen_record.py

    def frames(self, t0=None, t1=None):
        a = 0 if t0 is None else max(0, int(round(t0 * self.fps)))
        b = self.n if t1 is None else min(self.n, int(round(t1 * self.fps)))
        return slice(a, max(b, a + 1))

    def h(self, j, sl):
        return (self.P[sl, j] @ self.up - (self.floor or 0)) * self.scale

    def _flat(self, v):
        return _unit(v - np.outer(v @ self.up, self.up))

    def _right(self, sl):
        P, j = self.P[sl], self.j
        a, b = ("Rthigh", "Lthigh") if "Rthigh" in j and "Lthigh" in j else ("Rupperarm", "Lupperarm")
        return self._flat(P[:, j[a]] - P[:, j[b]])

    def torso_lean(self, sl):
        """Forward lean of hips->neck from vertical, degrees (positive = forward)."""
        P, j = self.P[sl], self.j
        v = _unit(P[:, j["neck"]] - P[:, j["hips"]])
        fwd = _unit(np.cross(self.up, self._right(sl)))
        ang = np.degrees(np.arccos(np.clip(v @ self.up, -1, 1)))
        return ang * np.sign(np.einsum("fi,fi->f", v, fwd) + 1e-9)

    def head_angles(self, sl):
        """Head (with the neck) relative to the torso: pitch around the left-right axis, yaw around the
        torso axis (from the eyes against the shoulders). Degrees; yaw is None without eye joints."""
        P, j = self.P[sl], self.j
        torso = P[:, j["neck"]] - P[:, j["hips"]]
        right = self._right(sl)
        pitch = None
        if "headend" in j:
            pitch = _signed_angle(torso, P[:, j["headend"]] - P[:, j["neck"]], right)
        yaw = None
        if "Leye" in j and "Reye" in j and "Lupperarm" in j and "Rupperarm" in j:
            yaw = _signed_angle(P[:, j["Rupperarm"]] - P[:, j["Lupperarm"]], P[:, j["Reye"]] - P[:, j["Leye"]],
                                _unit(torso))
        return pitch, yaw

    def metrics(self, t0=None, t1=None):
        sl, j = self.frames(t0, t1), self.j
        P = self.P[sl]
        m = {"t0": t0, "t1": t1, "frames": P.shape[0]}
        lean = self.torso_lean(sl)
        m["lean_max_deg"] = round(float(lean.max()), 1)
        m["lean_abs_max_deg"] = round(float(np.abs(lean).max()), 1)
        m["lean_range_deg"] = round(float(lean.max() - lean.min()), 1)
        pitch, yaw = self.head_angles(sl)
        if pitch is not None:
            m["head_pitch_range_deg"] = round(float(np.ptp(pitch)), 1)
            m["_pitch"] = pitch
        if yaw is not None:
            m["head_yaw_range_deg"] = round(float(np.ptp(yaw)), 1)
            m["_yaw"] = yaw
        hip = P[:, j["hips"]]
        flat = (hip - np.outer(hip @ self.up, self.up)) * self.scale
        m["travel_m"] = round(float(np.linalg.norm(flat[-1] - flat[0])), 2)
        m["path_m"] = round(float(np.linalg.norm(np.diff(flat, axis=0), axis=1).sum()), 2)
        feet = [j[k] for k in ("Lfoot", "Rfoot", "Ltoe", "Rtoe") if k in j]
        if feet and self.floor is not None:
            low = np.min([self.h(f, sl) for f in feet], axis=0)
            m["air_max_frames"] = int(_longest(low > 0.03))  # gen_record.py AIR_M
        for s in "LR":
            if s + "wrist" in j and s + "upperarm" in j:
                up = self.h(j[s + "wrist"], sl) > self.h(j[s + "upperarm"], sl)
                m[f"hand_up_{'left' if s == 'L' else 'right'}_sec"] = round(float(up.sum() / self.fps), 2)
                # side-to-side of the raised wrist against the shoulder, frames with the hand up only: six still
                # frames cannot show a wave, the image judge read raised hands as "not waving" (s2v_judge3)
                lat = ((P[:, j[s + "wrist"]] - P[:, j[s + "upperarm"]]) * self._right(sl)).sum(1) * self.scale
                m[f"_wave_{'left' if s == 'L' else 'right'}"] = lat[up]
        return m


def _longest(mask):
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def evaluate(m, check, params):
    """One check on one beat's metrics -> (passed, value, expected) or None when it cannot be measured."""
    k = check["kind"]
    if k in ("nod", "head_shake"):
        sig = m.get("_pitch" if k == "nod" else "_yaw")
        if sig is None:
            return None
        sw = swings(sig, params["min_amp_deg"])
        count = len(sw) // 2
        val = {"count": count, "amp_deg": round(float(max(sw)), 1) if sw else 0.0,
               "range_deg": round(float(np.ptp(sig)), 1)}
        return count >= params["min_count"], val, f">= {params['min_count']} times, >= {params['min_amp_deg']} deg"
    if k == "bow":  # max_deg: a light bow must not be deeper ("軽くお辞儀" came out 40-72 deg, 2026-10-10)
        v, mx = m["lean_max_deg"], params.get("max_deg")
        ok = v >= params["min_deg"] and (mx is None or v <= mx)
        return ok, v, f">= {params['min_deg']} deg" + (f", <= {mx} deg" if mx is not None else "")
    if k == "upright":
        return m["lean_abs_max_deg"] <= params["max_deg"], m["lean_abs_max_deg"], f"<= {params['max_deg']} deg"
    if k in ("hand_up_left", "hand_up_right"):
        v = m.get(k + "_sec")
        if v is None:
            return None
        return v >= params["min_sec"], v, f">= {params['min_sec']} s"
    if k in ("wave_left", "wave_right"):
        sig = m.get("_" + k)
        if sig is None:
            return None
        sw = swings(sig, params["min_amp_m"]) if len(sig) > SMOOTH else []
        count = len(sw) // 2
        val = {"count": count, "amp_m": round(float(max(sw)), 3) if sw else 0.0}
        return count >= params["min_count"], val, f">= {params['min_count']} times, >= {params['min_amp_m']} m"
    if k == "travel":
        return m["path_m"] >= params["min_m"], m["path_m"], f">= {params['min_m']} m"
    if k == "still":
        return m["travel_m"] <= params["max_m"], m["travel_m"], f"<= {params['max_m']} m"
    if k == "airborne":
        v = m.get("air_max_frames")
        if v is None:
            return None
        return v >= params["min_frames"], v, f">= {params['min_frames']} frames"
    return None  # tmr is evaluated in judge.py


def main():
    mo = Motion(sys.argv[1])
    print(json.dumps({"joints": {k: mo.names[v] for k, v in mo.j.items()}, "up_axis": "XYZ"[mo.up_axis],
                      "scale_to_m": mo.scale, "fps": round(mo.fps, 2), "frames": mo.n}, ensure_ascii=False))
    if len(sys.argv) >= 4:
        spans = [(float(sys.argv[2]), float(sys.argv[3]))]
    else:
        n = int(mo.n / mo.fps)
        spans = [(s, s + 1.0) for s in range(n)]
    for t0, t1 in spans:
        m = mo.metrics(t0, t1)
        print(json.dumps({k: v for k, v in m.items() if not k.startswith("_")}))


if __name__ == "__main__":
    main()
