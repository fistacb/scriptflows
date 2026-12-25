"""cfg_from_mascot.py - build_target settings from a gs-mascot-modeling model (skeleton.json + static.ply).

  python cfg_from_mascot.py MODEL_DIR WORK [--name NAME] [--base BASE.blend] [--scale 42] [--z-offset 3]

MODEL_DIR is the model/ folder of a gs-mascot-modeling build (skeleton.json, static.ply).
WORK gets src/rig_skeleton.json (arm bones in the head/tail form build_target reads) and cfg.json.
The mascot model is in the splat convention already: about 1 tall, front -Y, the character's left +X, Z up.
Bone names in the mascot design: pelvis, chest, head, upper_arm_*, forearm_*, hand_*, thigh_*, shin_*, foot_*
(* = L or R, R on the character's right). Bones the design does not have are left at the base's placeholders.
No mouth and no eye bones are written (add "mouth" / "eyes" to cfg.json by hand if the model has them).

Rigid binding (default when the model has weights.bin + rig.ply): every point of static.ply is fixed to the
Mini_rig bone of its mascot part (src/point_bone.npy, one byte per point, an index into cfg "rigid.bones").
Hard parts (helmets, armour, robots) then move without bending. --soft keeps the old proxy-surface binding.
"""
import argparse, json, os, shutil
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("model"); ap.add_argument("work")
ap.add_argument("--name", default="splat character")
ap.add_argument("--base", default="base\\base.blend", help="Mini_rig base made by make_base.py (relative to WORK)")
ap.add_argument("--scale", type=float, default=42.0); ap.add_argument("--z-offset", type=float, default=3.0)
ap.add_argument("--soft", action="store_true", help="bind to the proxy surface (bending) instead of rigid per-part")
a = ap.parse_args()
sk = json.load(open(os.path.join(a.model, "skeleton.json"), encoding="utf-8"))
B = {b["name"]: b for b in sk["bones"]}
os.makedirs(os.path.join(a.work, "src"), exist_ok=True)
shutil.copy2(os.path.join(a.model, "static.ply"), os.path.join(a.work, "src", "master.ply"))

def seg(name):
    b = B.get(name)
    return (list(b["pivot"]), list(b["end"])) if b else None

rig = {"bones": {}}
for n in ("upper_arm", "forearm", "hand"):
    for s in ("L", "R"):
        x = seg(f"{n}_{s}")
        if x: rig["bones"][f"{n}_{s}"] = {"head": x[0], "tail": x[1]}
json.dump(rig, open(os.path.join(a.work, "src", "rig_skeleton.json"), "w", encoding="utf-8"), indent=1)

bones = {}
pel, che, hea = seg("pelvis"), seg("chest"), seg("head")
if pel and che and hea:
    z0 = min(pel[0][2], pel[1][2]); z1 = max(pel[0][2], pel[1][2])
    zc = che[1][2]; zh = hea[0][2]; zt = hea[1][2]
    mid = z1 + 0.5 * (zc - z1)
    bones["hips"] = [[0, 0, z0 - 0.02], [0, 0, z1]]
    bones["spine"] = [[0, 0, z1], [0, 0, mid]]
    bones["chest"] = [[0, 0, mid], [0, 0, zc - 0.01]]
    bones["neck"] = [[0, 0, zc - 0.01], [0, 0, zh + 0.01]]
    bones["head"] = [[0, 0, zh + 0.01], [0, 0, zt]]
for s in ("L",):  # build_target mirrors .L to .R
    for n, m in (("thigh", "thigh"), ("shin", "shin")):
        x = seg(f"{m}_{s}")
        if x: bones[f"{n}.{s}"] = x
    f = seg(f"foot_{s}")
    if f:  # the foot points forward (-Y) along the ground
        h = f[0]; bones[f"foot.{s}"] = [h, [h[0], h[1] - 0.07, max(0.0, h[2] - 0.07)]]
# mascot bone -> Mini_rig bone (parts with no bone of their own ride on the nearest trunk bone)
TO_MINI = {"pelvis": "hips", "chest": "chest", "head": "head"}
for n in ("upper_arm", "forearm", "hand", "thigh", "shin", "foot"):
    for s_ in ("L", "R"):
        TO_MINI[f"{n}_{s_}"] = f"{n}.{s_}"

def read_ply(path):
    raw = open(path, "rb").read(); end = raw.index(b"end_header\n") + len(b"end_header\n")
    hdr = raw[:end].decode("ascii", "replace").splitlines()
    n = int(next(l for l in hdr if l.startswith("element vertex")).split()[-1])
    props = [l.split() for l in hdr if l.startswith("property")]
    if any(p[1] != "float" for p in props): raise SystemExit(f"{path}: only float properties are read")
    return np.frombuffer(raw[end:], dtype="<f4", count=n * len(props)).reshape(n, len(props))[:, :3]

rigid = None
wpath, rpath = os.path.join(a.model, "weights.bin"), os.path.join(a.model, "rig.ply")
if not a.soft and os.path.exists(wpath) and os.path.exists(rpath):
    rig_xyz = read_ply(rpath); st_xyz = read_ply(os.path.join(a.model, "static.ply"))
    w = np.fromfile(wpath, dtype="<u2").reshape(len(rig_xyz), 2)   # (part, bone) per rig.ply point
    # static.ply is rig.ply without a few hidden points (closed-eye lines etc.), in the same order
    keep = np.zeros(len(rig_xyz), bool); j = 0
    for i in range(len(rig_xyz)):
        if j < len(st_xyz) and np.array_equal(rig_xyz[i], st_xyz[j]): keep[i] = True; j += 1
    if j != len(st_xyz): raise SystemExit(f"static.ply does not follow rig.ply ({j} of {len(st_xyz)} matched); use --soft")
    names = [b["name"] for b in sk["bones"]]
    mini = []
    for nm in names:
        m = TO_MINI.get(nm)
        if m is None:   # e.g. a flag or antenna on the head: its parent chain decides
            par = B[nm].get("parent")
            while par and par not in TO_MINI: par = B[par].get("parent")
            m = TO_MINI.get(par, "head")
            print("BONE", nm, "->", m, "(no Mini_rig bone of its own)")
        mini.append(m)
    order = sorted(set(mini), key=mini.index)
    pb = np.array([order.index(mini[b]) for b in w[keep, 1]], np.uint8)
    np.save(os.path.join(a.work, "src", "point_bone.npy"), pb)
    rigid = {"point_bones": "src\\point_bone.npy", "bones": order}
    print("RIGID", len(pb), "points", {b: int((pb == i).sum()) for i, b in enumerate(order)})
elif not a.soft:
    print("NO weights.bin / rig.ply in", a.model, "-> soft binding")

cfg = {
    "_note": "made by cfg_from_mascot.py from " + os.path.abspath(a.model) + ". Coordinates are the model's (about 1 tall, front -Y, left +X, Z up).",
    "work": os.path.abspath(a.work),
    "src_blend": a.base if os.path.isabs(a.base) else os.path.abspath(os.path.join(a.work, a.base)),
    "src_char": None, "ply": "src\\master.ply", "rig_skeleton": "src\\rig_skeleton.json", "out_dir": "target",
    "rig": "Mini_rig", "splat_name": "splat_character", "scale": a.scale, "z_offset": a.z_offset, "keep": [],
    "bones": bones,
    "arms_from_skeleton": {"upper_arm": "upper_arm", "forearm": "forearm", "hand": "hand"},
    "mirror_x_shift": 0.0,
    "proxy": {"voxel": 0.0045, "radius": 0.0105, "min_island": 300, "faces": 40000},
    "character": {"name": a.name, "no_outline": ["splat_proxy"], "outline_ratio": 0.004},
}
if rigid: cfg["rigid"] = rigid
json.dump(cfg, open(os.path.join(a.work, "cfg.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("CFG", os.path.join(a.work, "cfg.json"), "bones", sorted(bones), "arms", sorted(rig["bones"]))
