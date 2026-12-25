"""Watch a shared folder for sticky notes from the phone and apply them with direct.py.

  python tools\\notes_watch.py [--folder "<synced 動画の付箋 folder>"] [--once] [--every 20] [--publish NAME]

The phone app saves notes as JSON into the folder (Google Drive; the PC sees it as G:), or sends them straight
to the PC (Motorola Smart Connect puts them in Downloads: --inbox). A notes file names its
run: {"run": "機能紹介3", "notes": [{"t": 35.0, "text": "ここは寄りで"}]}, or the file is called RUN_notes....json.
For each new file:  direct.py RUN --notes FILE --apply  (one LLM call for the free-text notes, none for
PATH=VALUE notes; the redo goes through gpu-run and waits its turn), then
  - FILE.result.txt   the list of changes, the notes that could not be done, or the error
  - RUN.mp4           the video after the change, copied into the folder so the phone can watch it
  - done\\FILE        the notes file, moved out of the way
--publish NAME: copy runs\\NAME\\NAME.mp4 into the folder now (the first video to put notes on).
--once: handle what is there and stop (default: keep looking every --every seconds).
A run name must be an existing folder under runs\\; anything else is refused and written to the result file.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time


import paths as P  # where things are on this PC (tools\paths.py, anim.config.json)

ANIM = P.ANIM
FOLDER = P.NOTES_DIR  # setting NOTES_DIR (Google Drive "動画の付箋")


def is_run(name):
    return bool(name) and os.path.basename(str(name)) == str(name) and os.path.isdir(os.path.join(ANIM, "runs", str(name)))


def run_of(path, folder):
    try:
        data = json.loads(open(path, encoding="utf-8-sig").read())
    except (OSError, ValueError) as e:
        return None, f"読めないファイル: {e}"
    name = (data.get("run") if isinstance(data, dict) else None) or \
        (re.match(r"(.+?)_notes", os.path.basename(path)) or [None, None])[1]
    if is_run(name):
        return str(name), None
    # A phone names a downloaded video as it likes ("3879"), so the name the app knows is not the run's
    # (2026-10-11). The notes carry the video's length: the run is the video in the folder that is as long.
    # Failing that, when the folder holds the video of exactly one run, the notes are for that one.
    shown = [f[:-4] for f in os.listdir(folder) if f.lower().endswith(".mp4") and is_run(f[:-4])]
    dur = ((data.get("video") or {}).get("duration") if isinstance(data, dict) else None)
    if isinstance(dur, (int, float)):
        same = [n for n in shown if abs(video_seconds(os.path.join(folder, n + ".mp4")) - dur) < 0.2]
        if len(same) == 1:
            return same[0], None
    if len(shown) == 1:
        return shown[0], None
    return None, (f"どの動画あての付箋か分からない: {name!r}。アプリの「動画の名前」に runs\\ のフォルダ名を入れる"
                  f"（いまフォルダにある動画: {', '.join(shown) or 'なし'}）")


def video_seconds(path):
    try:
        return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                    capture_output=True, text=True).stdout.strip())
    except ValueError:
        return -1.0


def publish(folder, name):
    src = os.path.join(ANIM, "runs", name, name + ".mp4")
    if os.path.exists(src):
        shutil.copy(src, os.path.join(folder, name + ".mp4"))
        return True
    return False


def handle(folder, path):
    name, err = run_of(path, folder)
    result = os.path.join(folder, os.path.basename(path) + ".result.txt")  # always where the phone looks
    if not err:  # seen at once on the phone: the redo itself may wait a long time for the GPU
        open(result, "w", encoding="utf-8").write(
            time.strftime("%Y-%m-%d %H:%M:%S ") + f"受け付けました（動画: {name}）。直しています。終わるとこのファイルが結果に変わり、"
            f"{name}.mp4 が新しくなります。\n")
    if err:
        out, rc = err, 1
    else:
        p = subprocess.run([sys.executable, os.path.join(ANIM, "tools", "direct.py"), name, "--notes", path, "--apply"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out, rc = (p.stdout or "") + (("\n[stderr]\n" + p.stderr[-3000:]) if p.returncode else ""), p.returncode
        if rc == 0:
            publish(folder, name)
    open(result, "w", encoding="utf-8").write(
        time.strftime("%Y-%m-%d %H:%M:%S ") + ("できました\n\n" if rc == 0 else "失敗しました\n\n") + out)
    os.makedirs(os.path.join(folder, "done"), exist_ok=True)
    shutil.move(path, os.path.join(folder, "done", time.strftime("%Y%m%d_%H%M%S_") + os.path.basename(path)))
    print(time.strftime("%H:%M:%S"), os.path.basename(path), "->", name, "ok" if rc == 0 else "failed", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--folder", default=FOLDER)
    ap.add_argument("--inbox", action="append", default=None,
                    help="other folders notes may arrive in (default: Downloads, where Smart Connect puts files from "
                         "the phone); only files named ..._notes_....txt / .json are taken from them")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every", type=float, default=20.0)
    ap.add_argument("--publish", metavar="NAME")
    a = ap.parse_args()
    if sys.stdout is None:  # started without a window (pythonw, from the Startup folder): the lines go to a log
        os.makedirs(os.path.join(ANIM, "logs"), exist_ok=True)
        sys.stdout = sys.stderr = open(os.path.join(ANIM, "logs", "notes_watch.log"), "a", encoding="utf-8")
    while not os.path.isdir(os.path.splitdrive(a.folder)[0] + os.sep):  # right after logon the Drive letter is not there yet
        time.sleep(15)
    os.makedirs(a.folder, exist_ok=True)
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "watching", a.folder, flush=True)
    if a.publish:
        print("published" if publish(a.folder, a.publish) else "no video for", a.publish)
    inboxes = a.inbox if a.inbox is not None else [os.path.join(os.path.expanduser("~"), "Downloads")]
    print("also taking ..._notes_... files from", inboxes, flush=True)
    seen = {}
    while True:
        found = [os.path.join(a.folder, f) for f in sorted(os.listdir(a.folder))
                 if f.lower().endswith((".json", ".txt")) and not f.lower().endswith(".result.txt")]
        for d in inboxes:  # only files the app named, never any other text file
            if os.path.isdir(d):
                found += [os.path.join(d, f) for f in sorted(os.listdir(d)) if re.search(r"_notes_\d+.*\.(txt|json)$", f.lower())]
        for path in found:
            # notes arrive as .json, or as .txt with the JSON inside (a phone browser will not share a .json file)
            if not os.path.isfile(path):
                continue
            size = os.path.getsize(path)
            if seen.get(path) != size:  # still arriving: wait until its size stays the same for one round
                seen[path] = size
                continue
            seen.pop(path, None)
            handle(a.folder, path)
        if a.once and not seen:
            break
        time.sleep(a.every if not a.once else 2)


if __name__ == "__main__":
    main()
