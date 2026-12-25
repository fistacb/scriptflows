"""Run script2video.py and write what the run cost to logs\\video_costs.jsonl (one line per run).

usage:  python tools\\measure.py [--note "text"] [--quota-before PCT] <the same arguments as script2video.py>
        python tools\\measure.py --quota-after PCT     (adds the weekly-limit % read after the run to the last line)
  e.g.  python tools\\measure.py scripts\\機能紹介.txt --name 機能紹介4 --story runs\\intro_struct2\\story.json

What a line holds:
  mode     full (the script is structured by claude -p) / story (--story reused) / beats (--beats given)
           / local_llm (--llm) / reshoot / retext, plus judge=N when --judge is on
  story    path and sha256 of the story.json used (links a re-make to the structuring it came from)
  wall_sec the whole command, start to end (judge, text overlay and the final render included)
  llm      every claude -p call logged in logs\\llm_calls.jsonl between start and end, summed
  timing   the newest timing*.json of the run, video_sec from ffprobe when it is on PATH
Nothing in script2video.py changes; running it directly still works, it is just not counted.
"""
import datetime
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys


import paths as P  # where things are on this PC (tools\paths.py)

ANIM = P.ANIM
TOOLS = P.TOOLS
CALL_LOG = os.path.join(ANIM, "logs", "llm_calls.jsonl")
OUT_LOG = os.path.join(ANIM, "logs", "video_costs.jsonl")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def opt(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def mode_of(args):
    if "--retext" in args:
        m = "retext"
    elif "--reshoot" in args:
        m = "reshoot"
    elif "--story" in args:
        m = "story"
    elif "--beats" in args:
        m = "beats"
    elif "--llm" in args:
        m = "local_llm"
    else:
        m = "full"
    return m


def llm_calls(t0, t1):
    calls = []
    if not os.path.exists(CALL_LOG):
        return calls
    for line in open(CALL_LOG, encoding="utf-8"):
        try:
            r = json.loads(line)
            t = datetime.datetime.fromisoformat(r["time"])
        except (ValueError, KeyError):
            continue
        if t0 <= t <= t1:
            calls.append(r)
    return calls


def sum_calls(calls):
    s = {"calls": len(calls), "input_tokens": 0, "output_tokens": 0, "usd_estimate": 0.0, "by_label": {}}
    for r in calls:
        u = r.get("usage") or {}
        tin = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + \
              (u.get("cache_read_input_tokens") or 0)
        tout = u.get("output_tokens") or 0
        usd = r.get("cost_usd_estimate") or 0.0
        s["input_tokens"] += tin
        s["output_tokens"] += tout
        s["usd_estimate"] += usd
        b = s["by_label"].setdefault(r.get("label", "?"), {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                                                            "usd_estimate": 0.0})
        b["calls"] += 1
        b["input_tokens"] += tin
        b["output_tokens"] += tout
        b["usd_estimate"] = round(b["usd_estimate"] + usd, 4)
    s["usd_estimate"] = round(s["usd_estimate"], 4)
    return s


def video_sec(path):
    exe = shutil.which("ffprobe")
    if not (exe and path and os.path.exists(path)):
        return None
    r = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    try:
        return round(float(r.stdout.strip()), 1)
    except ValueError:
        return None


def main():
    args = sys.argv[1:]
    if args[:1] == ["--quota-after"]:  # the weekly limit % (/status) read once the run is over
        lines = open(OUT_LOG, encoding="utf-8").read().splitlines()
        last = json.loads(lines[-1])
        last["quota_after_pct"] = float(args[1])
        lines[-1] = json.dumps(last, ensure_ascii=False)
        open(OUT_LOG, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print(f"measure: quota {last.get('quota_before_pct')} -> {last['quota_after_pct']} % on {last.get('name')}")
        return
    note = quota = None
    while args[:1] in (["--note"], ["--quota-before"]):
        if args[0] == "--note":
            note = args[1]
        else:
            quota = float(args[1])
        args = args[2:]
    story = opt(args, "--story")
    script = next((a for a in args if not a.startswith("-") and a.lower().endswith(".txt")), None)
    rec = {"start": None, "end": None, "name": opt(args, "--name"), "mode": mode_of(args),
           "judge": int(opt(args, "--judge")) if opt(args, "--judge") else 0, "note": note,
           "quota_before_pct": quota, "argv": args,
           "script": script, "script_sha256": sha256(script) if script and os.path.exists(script) else None,
           "story": story, "story_sha256": sha256(story) if story and os.path.exists(story) else None}
    t0 = datetime.datetime.now().replace(microsecond=0)
    rec["start"] = t0.isoformat()
    code = subprocess.call([sys.executable, os.path.join(TOOLS, "script2video.py")] + args, cwd=ANIM)
    t1 = datetime.datetime.now().replace(microsecond=0)
    rec["end"] = t1.isoformat()
    rec["wall_sec"] = round((t1 - t0).total_seconds(), 1)
    rec["exit_code"] = code
    rec["llm"] = sum_calls(llm_calls(t0, t1))
    # the run folder: --name, or the folder written last during the run
    run = os.path.join(ANIM, "runs", rec["name"]) if rec["name"] else None
    if not (run and os.path.isdir(run)):
        dirs = [d for d in glob.glob(os.path.join(ANIM, "runs", "*")) if os.path.isdir(d)
                and datetime.datetime.fromtimestamp(os.path.getmtime(d)) >= t0]
        run = max(dirs, key=os.path.getmtime) if dirs else None
    rec["run"] = run
    if run:
        tj = [p for p in glob.glob(os.path.join(run, "timing*.json"))
              if datetime.datetime.fromtimestamp(os.path.getmtime(p)) >= t0]
        if tj:
            p = max(tj, key=os.path.getmtime)
            rec["timing_file"] = os.path.basename(p)
            rec["timing"] = json.load(open(p, encoding="utf-8"))
        mp4 = os.path.join(run, os.path.basename(run) + ".mp4")
        rec["video"] = mp4 if os.path.exists(mp4) else None
        rec["video_sec"] = video_sec(rec["video"])
    os.makedirs(os.path.dirname(OUT_LOG), exist_ok=True)
    with open(OUT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    l = rec["llm"]
    print(f"measure: {rec['mode']} {rec['wall_sec']}s, claude -p {l['calls']} calls, "
          f"in {l['input_tokens']} / out {l['output_tokens']} tokens, ${l['usd_estimate']} -> {OUT_LOG}")
    sys.exit(code)


if __name__ == "__main__":
    main()
