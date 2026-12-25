"""Direction mode (ディレクションモード): change a finished run with short notes, and redo only what the change needs.

  python tools\\direct.py NAME [--story STORY.json] [--note "0:35 ここは寄りで"]... [--notes NOTES.txt|notes.json]
                          [--set s2b1.shot=wide]... [--apply] [--model sonnet] [--script SCRIPT.txt]

NAME is a run in runs\\ made by script2video.py --story (its story.json is in the run folder; for an older run give
--story once). Without --apply nothing is changed: the list of changes and the command that would run are printed.

Two ways to say what to change:
  --set PATH=VALUE   no LLM, no tokens. PATH starts with a scene or beat id:
                       s2b1.shot=wide   s2b1.angle=front_left   s6b4.state=glow   s2b1.sentences.0.sec=5
                       s5.scenery.air=fog   s9.stage.set=field   s8.text.0.font=mincho   s8.text.1.text=新しい字幕
                       s1.sound.bgm=cave_glass   s1.sound.volume=soft   s6.sound.se.0.kind=thunder
                     The whole video's look has no id: style=anime   style=normal   (a re-shoot)
  --note "..."       free words, all notes in one LLM call. A note starts with where it applies: a beat id (s7b4),
                     a scene id (s6), a time in the video (0:35 or 35s), or nothing (the whole video).
                     Only the scenes and beats the notes point at are sent, and only what changes comes back.
                     intent / must_read_as are never sent for rewriting and never change.

What is redone is the cheapest thing that shows the change:
  only music or sounds changed            -> script2video.py --resound   (seconds, the picture is copied)
  only texts changed                      -> script2video.py --retext    (seconds, no render)
  camera, stage, scenery, cast, effects, edit -> script2video.py --reshoot  (render only)
  a motion sentence or its seconds changed -> script2video.py            (generation and render)
The story before the change is kept as story_before_YYYYMMDD_HHMMSS.json in the run folder.
"""
import argparse
import copy
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edit_time  # noqa: E402
import story_schema as S  # noqa: E402
import structure  # noqa: E402
import vocab_doc  # noqa: E402

import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
ANIM = P.ANIM
GPU_RUN = P.GPU_RUN
SCENE_LAYERS = ("stage", "scenery", "edit", "effects", "text", "sound", "speech")
BEAT_KEYS = ("emotion", "gaze", "state", "grip", "move", "shot", "angle", "height", "sentences")  # what a note may change on a beat
TIME_RE = re.compile(r"^\s*(?:(\d+):(\d{1,2}(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:s|秒))\s*")
STORY_KEYS = ("style",)  # words of the whole video (画風, style_vocab.py): --set style=anime, a re-shoot
ID_RE = re.compile(r"^\s*(s\d+(?:b\d+)?)\b[\s:：、,]*")


# ---------------------------------------------------------------- where a note points

def beat_at(story, run, sec):
    """The beat showing at this second of the video (through the clip's time map when it has one)."""
    shots = os.path.join(run, "clip01_shots.json")
    knots = (json.load(open(shots, encoding="utf-8")).get("edit") or {}).get("time_map") if os.path.exists(shots) else None
    src = edit_time.to_src([tuple(k) for k in knots], sec) if knots else sec
    t = 0.0
    last = None
    for _, b in S.beats(story):
        last = b["id"]
        t += sum(float(x["sec"]) for x in b["sentences"])
        if src < t:
            return b["id"]
    return last


def target_of(note, story, run):
    """(scene id or None, beat id or None, the note without its address)."""
    m = ID_RE.match(note)
    if m:
        i, rest = m.group(1), note[m.end():]
        return (i.split("b")[0], i if "b" in i else None, rest)
    m = TIME_RE.match(note)
    if m:
        sec = int(m.group(1)) * 60 + float(m.group(2)) if m.group(1) else float(m.group(3))
        bid = beat_at(story, run, sec)
        return bid.split("b")[0], bid, note[m.end():] + f"（動画の {sec:g} 秒のところ）"
    return None, None, note


# ---------------------------------------------------------------- --set: a path into the story

def set_path(story, path, value):
    if path in STORY_KEYS:  # the whole video's own words (style=anime): no scene or beat id
        old, story[path] = story.get(path), value
        return old, value
    head, *keys = path.split(".")
    scenes = {sc["id"]: sc for sc in story["scenes"]}
    beats = {b["id"]: b for _, b in S.beats(story)}
    node = beats.get(head) or scenes.get(head)
    if node is None or not keys:
        raise SystemExit(f"--set {path}: no scene or beat '{head}', or nothing after it")
    for k in keys[:-1]:
        # a layer the story does not have yet (a story.json from before the sound layer) is started empty
        node = node[int(k)] if isinstance(node, list) else node.setdefault(k, {})
    last = int(keys[-1]) if isinstance(node, list) else keys[-1]
    old = node[last] if (isinstance(node, list) or last in node) else None
    try:
        value = json.loads(value)  # numbers, true / false, {...}
    except ValueError:
        pass
    node[last] = value
    return old, value


# ---------------------------------------------------------------- --note: one LLM call

def view(story, scene_ids, beat_ids):
    """What the LLM sees: the layers of the scenes the notes point at, and their beats without intent / checks."""
    out = []
    for sc in story["scenes"]:
        if scene_ids and sc["id"] not in scene_ids:
            continue
        out.append({"id": sc["id"], "summary": sc.get("summary", ""), **{k: sc.get(k) for k in SCENE_LAYERS},
                    "beats": [{"id": b["id"], "source": b.get("source", ""), **{k: b.get(k) for k in BEAT_KEYS}}
                              for b in sc["beats"] if not beat_ids or b["id"] in beat_ids
                              or not any(x.startswith(sc["id"] + "b") for x in beat_ids)]})
    return out


def patch_schema():
    scene = S.STORY_SCHEMA["properties"]["scenes"]["items"]["properties"]
    beat = scene["beats"]["items"]["properties"]
    return {"type": "object", "properties": {
        "scenes": {"type": "array", "description": "only scenes with a changed layer; give each changed layer in full",
                   "items": {"type": "object", "properties": {"id": {"type": "string"}, **{k: scene[k] for k in SCENE_LAYERS}},
                             "required": ["id"]}},
        "beats": {"type": "array", "description": "only beats that change; give each changed key in full",
                  "items": {"type": "object", "properties": {"id": {"type": "string"}, **{k: beat[k] for k in BEAT_KEYS}},
                            "required": ["id"]}},
        "cannot": {"type": "array", "items": {"type": "string"},
                   "description": "notes (or parts) no word of the vocabulary can do, in Japanese, one line each"}},
        "required": ["scenes", "beats", "cannot"]}


def ask(story, run, notes, model):
    import llm
    targets = [target_of(n, story, run) for n in notes]
    whole = any(t[0] is None for t in targets)
    scene_ids = set() if whole else {t[0] for t in targets}
    beat_ids = set() if whole else {t[1] for t in targets if t[1]}
    lines = "\n".join(f"- [{t[1] or t[0] or '全体'}] {t[2]}" for t in targets)
    try:
        words = "\n".join(f"- {x}" for x in structure._dictionary())
    except Exception:
        words = ""
    prompt = f"""You are the director's assistant for a 3D character video that is already made from a structured script.
The director watched it and wrote notes. Change the structured script so the notes are done, with the fewest changes.

Rules:
- Use only words of the vocabulary below (the tables give every word and what it means).
- Return only what changes: a scene with only its changed layers (each changed layer written in full, with the
  entries that stay), a beat with only its changed keys. Leave everything else out. No note, no change.
- Prefer a change that needs no new motion: camera, stage, scenery, cast state, effects, edit and text are cheap
  (the video is filmed again); a changed sentence or its seconds is expensive (the motion is generated again).
  Change "sentences" only when the note is about the movement itself, and then copy sentences from the dictionary.
- "at" of a moment is {{"beat", "sentence", "at"}} as in the script; keep the ones that do not move.
- A note that no word can do goes into "cannot".

Vocabulary:
{vocab_doc.build().split("## カメラ", 1)[1]}

Dictionary of motion sentences (pre-encoded):
{words}

Notes:
{lines}

The part of the structured script the notes point at:
{json.dumps(view(story, scene_ids, beat_ids), ensure_ascii=False)}
"""
    os.environ.setdefault("ANIM_RUN", os.path.basename(run))
    out, meta = llm.ask(prompt, patch_schema(), model=model, tools="", label="direct")
    return out, meta


def merge(story, patch):
    scenes = {sc["id"]: sc for sc in story["scenes"]}
    beats = {b["id"]: b for _, b in S.beats(story)}
    for p in patch.get("scenes") or []:
        if p.get("id") in scenes:
            scenes[p["id"]].update({k: p[k] for k in SCENE_LAYERS if k in p})
    for p in patch.get("beats") or []:
        if p.get("id") in beats:
            beats[p["id"]].update({k: p[k] for k in BEAT_KEYS if k in p})


# ---------------------------------------------------------------- what changed, and what it costs

def diff(old, new):
    """[(where, key, before, after)] and the redo level: "none" < "resound" < "retext" < "reshoot" < "generate"."""
    rows, level = [], 0
    rank = {"sound": 1, "text": 2, "speech": 3, "stage": 3, "scenery": 3, "edit": 3, "effects": 3, "state": 3, "shot": 3, "angle": 3,
            "height": 3, "emotion": 0, "gaze": 0, "sentences": 4,
            "grip": 4, "move": 4}  # grip and move are keyed while retargeting: from generation (the motion itself is cached)
    ob = {b["id"]: b for _, b in S.beats(old)}
    for k in STORY_KEYS:
        if old.get(k) != new.get(k):
            rows.append(("全体", k, old.get(k), new.get(k)))
            level = max(level, 3)  # the look: the saved clips filmed again
    for so, sn in zip(old["scenes"], new["scenes"]):
        for k in SCENE_LAYERS:
            if so.get(k) != sn.get(k):
                rows.append((sn["id"], k, so.get(k), sn.get(k)))
                level = max(level, rank[k])
        for b in sn["beats"]:
            for k in BEAT_KEYS:
                before = ob.get(b["id"], {}).get(k)
                if before != b.get(k):
                    rows.append((b["id"], k, before, b.get(k)))
                    moved = k == "sentences" and ([(x["text"], float(x["sec"])) for x in before or []]
                                                  != [(x["text"], float(x["sec"])) for x in b.get(k) or []])
                    level = max(level, rank[k] if k != "sentences" or moved else 0)
    return rows, ("none", "resound", "retext", "reshoot", "generate")[level]


def show(v):
    s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= 110 else s[:107] + "..."


def read_notes(path):
    """A text file with one note per line, or notes.json from the phone app (スマホで付箋を貼る修正UI): a list of
    sticky notes, each with a time in the video and words, and maybe a place on the picture (x, y in 0..1 from the
    top left). A note whose words are PATH=VALUE is a --set."""
    raw = open(path, encoding="utf-8-sig").read()  # a file saved on Windows may start with a BOM
    if not raw.lstrip().startswith(("{", "[")):  # JSON by what is inside: the phone app sends it as a .txt
        return [x.strip() for x in raw.splitlines() if x.strip()]
    data = json.loads(raw)
    out = []
    for n in data.get("notes", data) if isinstance(data, dict) else data:
        text = str(n.get("text") or n.get("body") or "").strip()
        sec = next((n[k] for k in ("t", "time", "sec", "seconds") if isinstance(n.get(k), (int, float))), None)
        if isinstance(n.get("x"), (int, float)) and isinstance(n.get("y"), (int, float)) and "=" not in text:
            # where on the picture the note points (the app's 場所を指す): said in words, a third of the picture each way
            x, y = float(n["x"]), float(n["y"])
            text += "（画面の" + ("上" if y < 1 / 3 else "下" if y > 2 / 3 else "中央") + "・" + \
                ("左" if x < 1 / 3 else "右" if x > 2 / 3 else "中央") + "あたりを指している）"
        if text:
            out.append(text if sec is None or ID_RE.match(text) else f"{float(sec):g}s {text}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name")
    ap.add_argument("--story", help="story.json of the run, when the run folder has none yet")
    ap.add_argument("--script", help="the script file, only passed on to script2video.py (default: the run's script.txt or a placeholder)")
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("--notes", help="a text file with one note per line")
    ap.add_argument("--set", action="append", default=[], dest="sets", metavar="PATH=VALUE")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--apply", action="store_true", help="save the changed story and redo what it needs (through gpu-run)")
    ap.add_argument("--quality", choices=["preview", "final"], default="preview")
    a = ap.parse_args()

    run = os.path.join(ANIM, "runs", a.name)
    sp = os.path.join(run, "story.json")
    if a.story and not os.path.exists(sp):
        os.makedirs(run, exist_ok=True)
        json.dump(json.load(open(a.story, encoding="utf-8")), open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not os.path.exists(sp):
        sys.exit(f"{sp} not found: give --story once (the story.json the run was made from)")
    old = json.load(open(sp, encoding="utf-8"))
    new = copy.deepcopy(old)
    notes = a.note + (read_notes(a.notes) if a.notes else [])

    sets = a.sets + [n for n in notes if re.match(r"^(s\d+(b\d+)?\.[\w.]+|style)=", n)]  # a note that is PATH=VALUE costs no tokens
    notes = [n for n in notes if n not in sets]
    for s in sets:
        path, _, value = s.partition("=")
        before, after = set_path(new, path.strip(), value.strip())
        print(f"set {path}: {show(before)} -> {show(after)}")
    if notes:
        patch, meta = ask(new, run, notes, a.model)
        print("LLM", json.dumps(meta))
        for c in patch.get("cannot") or []:
            print("できないメモ:", c)
        merge(new, patch)
    problems = S.validate(new)
    if problems:
        sys.exit("the changed story is not valid, nothing saved:\n  " + "\n  ".join(problems))

    rows, level = diff(old, new)
    print(f"\n変更点 {len(rows)} 件")
    for where, key, before, after in rows:
        n0, n1 = (len(x) if isinstance(x, list) else None for x in (before, after))
        lost = f"   ※ {n0}件 → {n1}件に減る。メモにない削除なら適用しないこと" if n0 is not None and n1 is not None and n1 < n0 else ""
        print(f"  {where}.{key}{lost}\n    前: {show(before)}\n    後: {show(after)}")
    flag = {"resound": ["--resound"], "retext": ["--retext"], "reshoot": ["--reshoot"], "generate": ["--story", sp]}.get(level)
    script = a.script or os.path.join(run, "script.txt")
    cmd = [sys.executable, os.path.join(ANIM, "tools", "script2video.py"), script, "--name", a.name, "--beats",
           os.path.join(run, "beats.json"), "--quality", a.quality] + (flag or []) \
        + (["--style", new["style"]] if new.get("style") else [])  # the story's look wins over the script's 画風 line
    print("\nやり直し:", {"none": "なし（絵にも音にも出る変更がない）", "resound": "音の付け直しだけ（数秒）",
                      "retext": "文字の焼き込みだけ（約10秒）", "reshoot": "描画だけ（動きはそのまま）",
                      "generate": "動きの生成から"}[level])
    if level == "none" or not a.apply:
        if level != "none":
            print("実行するには --apply を付ける。コマンド:", " ".join(cmd))
        return
    keep = os.path.join(run, time.strftime("story_before_%Y%m%d_%H%M%S.json"))
    json.dump(old, open(keep, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    structure.save(new, run)  # story.json, beats.json, beat_ranges.json, intent_hash.json
    if not os.path.exists(script):
        open(script, "w", encoding="utf-8").write("(direct.py: the plan comes from beats.json)\n")
    if level not in ("resound", "retext"):  # anything that renders waits its turn for the GPU
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", GPU_RUN, "-Name",
               "direct-" + re.sub(r"[^A-Za-z0-9_-]", "", a.name)[:20], "--"] + cmd
    log = os.path.join(run, "direct.log")  # the redo's own output; this command prints only the summary
    sys.stdout.flush()
    with open(log, "a", encoding="utf-8") as f:
        f.write("\n== " + time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(cmd) + "\n")
        f.flush()
        rc = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT)
    print("できました:" if rc == 0 else f"やり直しに失敗（{rc}）。ログ:", os.path.join(run, a.name + ".mp4") if rc == 0 else log)
    sys.exit(rc)


if __name__ == "__main__":
    main()
