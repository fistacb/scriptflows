"""Automatic record of every Kimodo generation for the prompt-writing know-how.

Appends one JSON line per generation to EMB_CACHE_DIR\_gen_log.jsonl (synced to
HF with the embeddings): sentences, durations, seed, model and per-sentence
auto-checks computed from the output .npz (Y-up, metres, 30 fps):
  air_max_frames  longest run with both feet off the ground (> AIR_M)
  hip_rise_m      hips height range inside the segment
  travel_m        horizontal root travel inside the segment
  slide_cm_s      mean horizontal speed of feet while they touch the ground
The human verdict ("ok"/"ng" + note) is filled later with `mark`.

CLI:
  gen_record.py add NPZ --prompt "A. B." --duration "2 3" --seed 0 [--model M]
  gen_record.py mark RUN_ID INDEX ok|ng [note]   (INDEX = sentence number from 0)
"""
import argparse, json, os, re, sys, time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402  setting EMB_CACHE_DIR (env var, anim.config.json, or anim\emb_cache)
CACHE_DIR = P.EMB_CACHE_DIR
LOG = os.path.join(CACHE_DIR, "_gen_log.jsonl")
FPS = 30
AIR_M = 0.03
FEET = ("LeftFoot", "LeftToeBase", "RightFoot", "RightToeBase")


def joint_names(bvh):
    names = []
    with open(bvh, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"\s*(ROOT|JOINT)\s+(\S+)", line)
            if m:
                names.append(m.group(2))
            if line.startswith("MOTION"):
                break
    return names[1:]  # posed_joints has no Root


def split_prompt(prompt):
    return [t.strip() + "." for t in prompt.split(".") if t.strip()]


def analyze(npz, texts, durations):
    d = np.load(npz)
    pj = d["posed_joints"]
    names = joint_names(os.path.splitext(npz)[0] + ".bvh")
    idx = {n: i for i, n in enumerate(names)}
    feet = pj[:, [idx[n] for n in FEET], :]
    ground = feet[..., 1].min()
    low = feet[..., 1].min(1) - ground
    air = low > AIR_M
    hips = pj[:, idx["Hips"], :]
    if len(durations) == 1 and len(texts) > 1:
        durations = durations * len(texts)
    bounds, start = [], 0
    for du in durations:
        n = int(float(du) * FPS)
        bounds.append((start, min(start + n, len(pj))))
        start += n
    segs = []
    for t, du, (a, b) in zip(texts, durations, bounds):
        run = best = 0
        for v in air[a:b]:
            run = run + 1 if v else 0
            best = max(best, run)
        sl = []
        for k in range(feet.shape[1]):
            y = feet[a:b, k, 1] - ground
            v = np.linalg.norm(np.diff(feet[a:b, k, [0, 2]], axis=0), axis=1) * FPS
            c = (y[1:] < AIR_M) & (y[:-1] < AIR_M)
            if c.any():
                sl.append(v[c].mean())
        segs.append({
            "text": t, "duration": float(du), "frames": [a, b],
            "air_max_frames": int(best),
            "hip_rise_m": round(float(hips[a:b, 1].max() - hips[a:b, 1].min()), 3),
            "travel_m": round(float(np.linalg.norm(hips[b - 1, [0, 2]] - hips[a, [0, 2]])), 3),
            "slide_cm_s": round(float(np.mean(sl)) * 100, 1) if sl else None,
            "verdict": None, "note": None,
        })
    return segs


def add(npz, prompt, duration, seed, model="Kimodo-SOMA-RP-v1.1"):
    texts = split_prompt(prompt)
    durations = str(duration).split()
    rec = {
        "id": time.strftime("%Y%m%d-%H%M%S") + "-" + os.path.basename(os.path.splitext(npz)[0]) + f"-s{int(seed)}",
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "seed": int(seed),
        "output": os.path.splitext(npz)[0], "segments": analyze(npz, texts, durations),
    }
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("GEN_RECORD", json.dumps(rec, ensure_ascii=False))
    return rec


def mark(run_id, index, verdict, note=None):
    rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()]
    hit = False
    for r in rows:
        if r["id"] == run_id:
            r["segments"][index]["verdict"] = verdict
            r["segments"][index]["note"] = note
            hit = True
    if not hit:
        raise SystemExit(f"run id not found: {run_id}")
    tmp = LOG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, LOG)
    print("MARKED", run_id, index, verdict)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add"); a.add_argument("npz"); a.add_argument("--prompt", required=True)
    a.add_argument("--duration", default="10"); a.add_argument("--seed", default="0")
    a.add_argument("--model", default="Kimodo-SOMA-RP-v1.1")
    m = sub.add_parser("mark"); m.add_argument("run_id"); m.add_argument("index", type=int)
    m.add_argument("verdict", choices=["ok", "ng"]); m.add_argument("note", nargs="?")
    x = ap.parse_args()
    if x.cmd == "add":
        add(x.npz, x.prompt, x.duration, x.seed, x.model)
    else:
        mark(x.run_id, x.index, x.verdict, x.note)