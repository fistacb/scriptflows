"""台本 -> Kimodo prompts -> motion -> retarget -> one video.

Usage (system Python 3.10, from anywhere):
  python tools\\script2video.py SCRIPT.txt --name NAME [--target TARGET.blend]
         [--beats BEATS.json] [--seed 0] [--plan-only] [--reshoot] [--retext] [--resound] [--quality preview|final]
         [--llm qwen3:8b] [--spells] [--auto-se]
         [--judge N [--story story.json] [--character character.json] [--no-images] [--no-tmr] [--allow-new]]

Steps
  1. plan:     the script is turned into clips of English sentences + seconds (beats.json).
               Done by the local LLM (Ollama) with the know-how rules and the sentence
               dictionary in the prompt. Pass --beats to skip this and use a hand/Claude-made plan.
  (--reshoot: skip 2-3 and only re-apply the camera and scenery of the plan to the saved clips: render time only)
  2. generate: each clip (<= 10 s) goes through run_cached.ps1 (embedding cache + gen_record log).
  3. retarget: each clip is retargeted and rendered with retarget_kimodo.py. camera_rules.py places the camera
               (follow/front/eye when the plan says nothing) and scenery_rules.py sets the light, color grade and air.
  4. join:     the clip videos are joined with ffmpeg into NAME.mp4.
  5. sound:    when the plan has music or sounds ("sound"), sound_mix.py lays them under the joined video; the
               picture without sound is kept as NAME_nosound.mp4. (--resound: only this step again.)
Everything for one run lives in anim\\runs\\NAME. timing.json has the time per step.
--judge N: the script is structured into beats (structure.py), and each round is generated, judged per beat and
fixed, up to N fix rounds (loop.py; runs\\NAME_r0, NAME_r1, ...). The round with the most passed beats is copied
to runs\\NAME\\NAME.mp4. Without --judge nothing changes.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bgm_gen  # noqa: E402  music made for the script (「BGM：作る（…）」 -> bgm gen1/gen2/gen3), no model asked
import cast_vocab  # noqa: E402  cast state words (rules in cast_rules.py)
import edit_time  # noqa: E402  the time words of the edit layer as one time map
import fx_vocab  # noqa: E402  effect words (rules in fx_rules.py)
import mouth_rules  # noqa: E402  mouth shapes of spoken lines and blinks, for characters with face shape keys
import spell_rules  # noqa: E402  --spells: incantations get their effects (no model asked)
import text_overlay  # noqa: E402  the text rules (ffmpeg, after the render)
import hf_overlay  # noqa: E402  the same texts drawn as HTML by HyperFrames (--text-engine hyperframes)
import text_vocab  # noqa: E402  text words
import edit_vocab  # noqa: E402  fade and time words (rules in edit_time.py and edit_rules.py)
import scenery_vocab  # noqa: E402  light, grade and air words (rules in scenery_rules.py)
import stage_vocab  # noqa: E402  set and prop words (rules in stage_rules.py)
import style_vocab  # noqa: E402  the look of the whole video (rules in style_rules.py)
import shot_vocab  # noqa: E402  camera words (rules in camera_rules.py)
import sound_mix  # noqa: E402  the sound rules (ffmpeg, after the join)
import sound_vocab  # noqa: E402  music and sound words

import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
ANIM = P.ANIM
TOOLS = P.TOOLS
EMB = P.EMB_CACHE_DIR
TAG = "llm2vec-bf16"  # must match kgen_cached.py
# 2026-11-25 moved to Blender 5.3 (check: runs\bl53_check\result.md).
# Back to 5.1.2: set BLENDER_EXE=C:\Program Files\Blender Foundation\Blender 5.1\blender.exe, or restore script2video.py.bak_bl512
BLENDER = P.BLENDER_EXE  # setting BLENDER_EXE (the environment variable still wins)
DEFAULT_TARGET = P.DEFAULT_TARGET  # setting ANIM_DEFAULT_TARGET
SWAY_BAKE = os.path.join(TOOLS, "sway_bake.py")  # hair and skirt lag, for characters whose character.json has "sway"
KNOWHOW = os.path.join(ANIM, "prompts", "knowhow.md")
DICT_FILES = [os.path.join(ANIM, "prompts", "common_actions.txt")]
SYNONYMS = os.path.join(ANIM, "prompts", "synonyms.txt")  # "new sentence => dictionary sentence" per line
# which hand holds an item, per target file (gestures go to the other hand)
ITEM_HAND = {DEFAULT_TARGET: "right"}
# Kimodo generates multi-sentence prompts one sentence at a time, each conditioned on the last
# frames of the previous one, so the 10 s limit is per sentence, not per call
# (docs/source/key_concepts/limitations.md). One call per script keeps the motion continuous.
MAX_SENT = 10.0
# Only to keep one render manageable; longer scripts are split, and a new clip starts again from the first pose
# and place (機能紹介 2026-10-11, 126 s: at 60 the character jumped back twice). 180 kept a 2-3 minute script whole;
# 240 since 2026-10-12 (機能紹介 with the sound scene is 190 s).
MAX_CLIP = 240.0
CREDIT_SEC = 4.0  # how long the voice credit stands at the end of a video with a spoken line
MIN_SEC = 2.0  # know-how: shorter sentences tend to be swallowed by the previous action
FPS = 30


def split_prompt(prompt):  # same rule as kimodo / kgen_cached.py
    return [t.strip() + "." for t in prompt.split(".") if t.strip()]


def cached(text):
    key = hashlib.sha256((TAG + "\n" + text).encode("utf-8")).hexdigest()[:32]
    return os.path.exists(os.path.join(EMB, key + ".pt"))


def dictionary():
    """Known sentences: the pre-encode lists plus everything kgen_cached has used."""
    seen = []
    for f in DICT_FILES:
        if os.path.exists(f):
            for line in open(f, encoding="utf-8"):
                line = line.strip()
                if line and not line.startswith("#"):
                    seen += split_prompt(line)
    log = os.path.join(EMB, "_prompt_log.jsonl")
    if os.path.exists(log):
        for line in open(log, encoding="utf-8"):
            try:
                seen.append(json.loads(line)["text"])
            except Exception:
                pass
    # leave out sentences that were judged ng and never ok (the model did not do them)
    ok, ng = set(), set()
    glog = os.path.join(EMB, "_gen_log.jsonl")
    if os.path.exists(glog):
        for line in open(glog, encoding="utf-8"):
            try:
                for seg in json.loads(line)["segments"]:
                    {"ok": ok, "ng": ng}.get(seg.get("verdict"), set()).add(seg["text"])
            except Exception:
                pass
    out = []
    for t in seen:
        if t not in out and not (t in ng and t not in ok):
            out.append(t)
    return [(t, cached(t)) for t in out]


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sentences": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}, "sec": {"type": "number"},
                                           "shot": {"type": "string", "enum": list(shot_vocab.SHOTS)},
                                           "angle": {"type": "string", "enum": list(shot_vocab.ANGLES)},
                                           "height": {"type": "string", "enum": list(shot_vocab.HEIGHTS)}},
                            "required": ["text", "sec", "shot", "angle", "height"],
                        },
                    },
                    **{ch: {"type": "string", "enum": list(words)} for ch, words in scenery_vocab.CHANNELS.items()},
                },
                "required": ["sentences", *scenery_vocab.CHANNELS],
            },
        }
    },
    "required": ["clips"],
}


def load_synonyms():
    out = {}
    if os.path.exists(SYNONYMS):
        for line in open(SYNONYMS, encoding="utf-8"):
            if "=>" in line and not line.lstrip().startswith("#"):
                a, b = (x.strip() for x in line.split("=>", 1))
                out[a.lower()] = b
    return out


def free_hand_fix(text, item_hand):
    """Move hand gestures off the hand that holds an item."""
    if item_hand not in ("right", "left"):
        return text
    other = "left" if item_hand == "right" else "right"
    return text.replace(f"{item_hand} hand", f"{other} hand").replace(f"{item_hand} arm", f"{other} arm")


def _vocab_lines():
    out = []
    for name, d in (("shot", shot_vocab.SHOTS), ("angle", shot_vocab.ANGLES), ("height", shot_vocab.HEIGHTS),
                    *scenery_vocab.CHANNELS.items()):
        out.append(f"  {name}: " + "; ".join(f"{k} = {v}" for k, v in d.items()))
    return "\n".join(out)


def plan_prompt(script, words, item_hand=None):
    knowhow = open(KNOWHOW, encoding="utf-8").read() if os.path.exists(KNOWHOW) else ""
    dict_lines = "\n".join(f"- {t}{'  (cached)' if c else ''}" for t, c in words)
    return f"""You turn a Japanese video script into motion prompts for the Kimodo text-to-motion model.

Rules (from our tested know-how; follow them strictly):
{knowhow}

Hard constraints:
- The sentence text is only body motion of one person. Dialogue, camera, lighting and props never go into it.
- Every sentence is English, starts with "A person", describes ONE action and ends with ".".
- Do not use "." anywhere else inside a sentence.
- Prefer sentences from the dictionary below, copied character for character (they are pre-encoded and fast).
  Before writing a new sentence, check whether a dictionary sentence means nearly the same
  (for example "stops" is close to "stands still"). Write a new sentence only when none does.
- Put all sentences in one clip, in script order. One sentence may last at most {MAX_SENT:g} seconds.
- Use at least 2 seconds per sentence, and 3 or more for jumps, sitting down, standing up.
{f"- The character holds an item in the {item_hand} hand. Gestures (waving, pointing) use the other hand." if item_hand else ""}

Camera and scenery (no motion model involved; pick words from these lists only):
- For every sentence choose "shot", "angle" and "height". The shot starts with that sentence.
  Use "follow", "front", "eye" unless the script asks for something else
  (寄り/アップ -> closeup, 引き/全景 -> wide, バストアップ -> medium, パン -> pan, 寄っていく -> dolly_in,
  あおり -> low, 俯瞰 -> high, 後ろ姿 -> back).
  Do not change the shot on every sentence: repeat the previous sentence's choice when the script says nothing new.
- For the clip choose "light": "keep" unless the script names a time of day or mood;
  "grade" (color laid over the picture): "normal" unless the script asks for セピア, モノクロ, a warm or cold look;
  "air": "clear" unless the script has 霧 or もや.
{_vocab_lines()}

Dictionary:
{dict_lines}

Script:
{script}
"""


def plan_with_llm(script, model, item_hand=None):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": plan_prompt(script, dictionary(), item_hand)}],
        "format": PLAN_SCHEMA,
        "stream": False,
        "think": False,
        "keep_alive": 0,  # free the memory right away: the text encoder needs it next
        "options": {"temperature": 0},
    }
    req = urllib.request.Request("http://localhost:11434/api/chat", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        res = json.loads(r.read().decode("utf-8"))
    return json.loads(res["message"]["content"])


def check_plan(plan, item_hand=None):
    """Fix what can be fixed mechanically, and report what cannot."""
    problems, clips, sents = [], [], []
    # scenery: the plan's own timeline (story_schema.to_plan), or the words on the clips (the local LLM's plan,
    # and plans from before 2026-10-11 with "light" only)
    scenery = dict(plan.get("scenery") or {})
    for ch, words in scenery_vocab.CHANNELS.items():
        dflt = scenery_vocab.DEFAULT[ch]
        v = scenery.get(ch) or next((c.get(ch) for c in plan["clips"] if c.get(ch, dflt) != dflt), dflt)
        if v not in words:
            problems.append(f"unknown {ch} '{v}', using {dflt}")
            v = dflt
        scenery[ch] = v
    n_sent = sum(len(c["sentences"]) for c in plan["clips"])
    changes = []
    for c in scenery.get("change") or []:
        bad = [f"{ch} '{c[ch]}'" for ch, words in scenery_vocab.CHANNELS.items() if ch in c and c[ch] not in words]
        if bad or not 0 <= int(c.get("sentence", -1)) < n_sent:
            problems.append(f"scenery change dropped ({', '.join(bad) or 'no such sentence'}): {json.dumps(c, ensure_ascii=False)}")
            continue
        changes.append(c)
    scenery["change"] = changes
    edit = []
    for e in plan.get("edit") or []:
        idx = [e.get("sentence", -1)] + ([e.get("to_sentence", -1)] if e.get("kind") in edit_vocab.SPANS else [])
        if e.get("kind") not in edit_vocab.EDITS or not all(0 <= int(i) < n_sent for i in idx):
            problems.append(f"edit dropped (unknown word or no such sentence): {json.dumps(e, ensure_ascii=False)}")
            continue
        edit.append(e)
    syn = load_synonyms()
    known = {t.lower(): t for t, _ in dictionary()}
    for ci, clip in enumerate(plan["clips"]):
        for s in clip["sentences"]:
            texts = split_prompt(s["text"])
            if len(texts) != 1:
                problems.append(f"clip {ci + 1}: '{s['text']}' is {len(texts)} sentences after the '.' split")
            for t in texts:
                t = free_hand_fix(t, item_hand)
                t = syn.get(t.lower(), known.get(t.lower(), t))  # dictionary wording wins (cache hits)
                cam = {}
                for k, vocab, dflt in (("shot", shot_vocab.SHOTS, "follow"), ("angle", shot_vocab.ANGLES, "front"),
                                       ("height", shot_vocab.HEIGHTS, "eye")):
                    v = s.get(k, dflt)
                    if v not in vocab:
                        problems.append(f"clip {ci + 1}: unknown {k} '{v}', using {dflt}")
                        v = dflt
                    cam[k] = v
                if s.get("state", cast_vocab.DEFAULT) != cast_vocab.DEFAULT:
                    if s["state"] in cast_vocab.STATES:
                        cam["state"] = s["state"]
                    else:
                        problems.append(f"clip {ci + 1}: unknown state '{s['state']}', using {cast_vocab.DEFAULT}")
                if s.get("grip", cast_vocab.GRIP_DEFAULT) != cast_vocab.GRIP_DEFAULT:
                    if s["grip"] in cast_vocab.GRIPS:
                        cam["grip"] = s["grip"]
                    else:
                        problems.append(f"clip {ci + 1}: unknown grip '{s['grip']}', using {cast_vocab.GRIP_DEFAULT}")
                if s.get("move", cast_vocab.MOVE_DEFAULT) != cast_vocab.MOVE_DEFAULT:
                    if s["move"] in cast_vocab.MOVES:
                        cam["move"] = s["move"]
                    else:
                        problems.append(f"clip {ci + 1}: unknown move '{s['move']}', using {cast_vocab.MOVE_DEFAULT}")
                if s.get("spell"):
                    cam["spell"] = s["spell"]  # the incantation said during this sentence (spell_rules.py)
                sents.append({"text": t, "sec": min(max(round(float(s["sec"]) / len(texts), 2), MIN_SEC), MAX_SENT),
                              **cam})
    # pack sentences into as few clips as possible; cuts between clips restart the pose
    cur, total = [], 0.0
    for s_ in sents:
        if cur and total + s_["sec"] > MAX_CLIP:
            clips.append({"sentences": cur})
            cur, total = [], 0.0
        cur.append(s_)
        total += s_["sec"]
    if cur:
        clips.append({"sentences": cur})
    for ci, clip in enumerate(clips):
        if sum(s["sec"] for s in clip["sentences"]) > MAX_CLIP:
            problems.append(f"clip {ci + 1}: longer than {MAX_CLIP:g} s")
    moments = {}
    for layer, words in (("effects", fx_vocab.EFFECTS), ("text", text_vocab.TEXTS)):
        moments[layer] = []
        for e in plan.get(layer) or []:
            if e.get("kind") not in words or not 0 <= int(e.get("sentence", -1)) < n_sent:
                problems.append(f"{layer} dropped (unknown word or no such sentence): {json.dumps(e, ensure_ascii=False)}")
                continue
            moments[layer].append(e)
    stage = {"sets": [], "props": []}
    for e in (plan.get("stage") or {}).get("sets") or []:
        if e.get("set") in stage_vocab.SETS and 0 <= int(e.get("sentence", -1)) < n_sent:
            stage["sets"].append(e)
        else:
            problems.append(f"stage set dropped (unknown word or no such sentence): {json.dumps(e, ensure_ascii=False)}")
    for e in (plan.get("stage") or {}).get("props") or []:
        idx = [e.get(k, -1) for k in ("sentence", "from_sentence", "to_sentence")] + ([e["use_sentence"]] if "use_sentence" in e else [])
        if e.get("kind") in stage_vocab.PROPS and all(0 <= int(i) < n_sent for i in idx):
            stage["props"].append(e)
        else:
            problems.append(f"prop dropped (unknown word or no such sentence): {json.dumps(e, ensure_ascii=False)}")
    snd = plan.get("sound") or {}
    sound = {"bgm": [], "se": [], "auto": True if snd.get("auto") is True else [list(r) for r in snd.get("auto") or []]}
    if snd.get("gen"):
        sound["gen"] = snd["gen"]  # the words of bgm gen1/gen2/gen3 (bgm_gen.py)
    for e in snd.get("bgm") or []:
        if e.get("track") in sound_vocab.GEN_BGM and not (snd.get("gen") or {}).get(e["track"]):
            problems.append(f"bgm dropped (no 「BGM：作る（…）」 line for {e['track']}): {json.dumps(e, ensure_ascii=False)}")
        elif e.get("track") in sound_vocab.BGM and e.get("volume", sound_vocab.DEFAULT_VOLUME) in sound_vocab.VOLUMES \
                and 0 <= int(e.get("sentence", -1)) < n_sent:
            sound["bgm"].append(e)
        else:
            problems.append(f"bgm dropped (unknown word or no such sentence): {json.dumps(e, ensure_ascii=False)}")
    for e in snd.get("se") or []:
        idx = [e.get("sentence", -1)] + ([e["to_sentence"]] if "to_sentence" in e else [])
        if e.get("kind") in sound_vocab.SE and e.get("volume", sound_vocab.DEFAULT_VOLUME) in sound_vocab.VOLUMES \
                and all(0 <= int(i) < n_sent for i in idx):
            sound["se"].append(e)
        else:
            problems.append(f"sound dropped (unknown word or no such sentence): {json.dumps(e, ensure_ascii=False)}")
    speech = []
    for e in plan.get("speech") or []:
        if str(e.get("kana") or e.get("text") or "").strip() and 0 <= int(e.get("sentence", -1)) < n_sent:
            speech.append(e)
        else:
            problems.append(f"spoken line dropped (no words or no such sentence): {json.dumps(e, ensure_ascii=False)}")
    style = plan.get("style")
    if style is not None and style not in style_vocab.STYLES:
        problems.append(f"style dropped (unknown word): {style}")
    style = {"style": style} if style in style_vocab.STYLES else {}  # normal too: direct.py's way back from anime
    return {"clips": clips, "scenery": scenery, "edit": edit, **moments, "stage": stage, "sound": sound,
            "speech": speech, **style}, problems


def clip_clock(plan, ci):
    """when(sentence number, at) -> seconds from the start of clip ci (the motion's own clock), and the clip's length."""
    starts, secs, t, clip_t0, clip_len = [], [], 0.0, 0.0, 0.0
    for i, c in enumerate(plan["clips"]):
        if i == ci:
            clip_t0, clip_len = t, sum(s["sec"] for s in c["sentences"])
        for s in c["sentences"]:
            starts.append(t)
            secs.append(s["sec"])
            t += s["sec"]

    def when(i, at):
        i = int(i)
        off = 0.0 if at == "start" else secs[i] if at == "end" else min(max(float(at), 0.0), secs[i])
        return round(starts[i] + off - clip_t0, 3)
    return when, clip_len


def clip_edit(plan, ci):
    """The plan's edits as clip ci sees them, in seconds of the motion's own clock:
    ([time edits {"kind", "start", "end" or "sec"}], [fades {"kind", "start", "sec"}]). Edits of other clips are left out."""
    when, clip_len = clip_clock(plan, ci)
    times, fades = [], []
    for e in plan.get("edit") or []:
        start = when(e["sentence"], e.get("at", "start"))
        if e["kind"] in edit_vocab.SPANS:
            end = when(e["to_sentence"], e.get("to_at", "end"))
            if min(start, end) < clip_len and max(start, end) > 0:
                times.append({"kind": e["kind"], "start": start, "end": end})
        elif 0 <= start <= clip_len:
            n = {"kind": e["kind"], "start": start, "sec": float(e.get("sec", edit_vocab.DEFAULT_SEC))}
            (times if e["kind"] in edit_vocab.TIMES else fades).append(n)
    return times, fades


def clip_cast(plan, ci):
    """The cast state along clip ci, in seconds of the motion's own clock: {"state", "change": [{"start", "state"}]},
    and the spans [a, b] in which the motion is held in its last pose (cast_vocab.HOLD_STILL, edit_time.hold_pose)."""
    cast, holds, t, prev = None, [], 0.0, None
    for s in plan["clips"][ci]["sentences"]:
        st = s.get("state", cast_vocab.DEFAULT)
        if cast is None:
            cast = {"state": st, "change": []}
        elif st != prev:
            cast["change"].append({"start": round(t, 3), "state": st})
        if st in cast_vocab.HOLD_STILL:
            if holds and prev == st and holds[-1][1] == round(t, 3):
                holds[-1][1] = round(t + s["sec"], 3)
            else:
                holds.append([round(t, 3), round(t + s["sec"], 3)])
        prev, t = st, t + s["sec"]
    return cast, holds


def clip_spans(plan, ci, key, word):
    """The spans [a, b] of clip ci, in seconds of the motion's own clock, whose sentences carry key = word
    (grip two_hands: retarget_kimodo.py --grip; move swim: --swim). Back-to-back sentences make one span."""
    spans, t = [], 0.0
    for s in plan["clips"][ci]["sentences"]:
        if s.get(key) == word:
            if spans and spans[-1][1] == round(t, 3):
                spans[-1][1] = round(t + s["sec"], 3)
            else:
                spans.append([round(t, 3), round(t + s["sec"], 3)])
        t += s["sec"]
    return spans


def clip_moments(plan, ci, layer):
    """The plan's effects or texts that start in clip ci, in seconds of the motion's own clock."""
    when, clip_len = clip_clock(plan, ci)
    out = []
    for e in plan.get(layer) or []:
        start = when(e["sentence"], e.get("at", "start"))
        keys = ("kind", "text", *text_vocab.OPTIONS, *fx_vocab.OPTIONS, *fx_vocab.TRANSFORM_KEYS, "hand")
        if 0 <= start < clip_len or (start == clip_len == 0):
            dflt = fx_vocab.SEC[e["kind"]] if layer == "effects" else text_vocab.DEFAULT_SEC
            out.append({**{k: e[k] for k in keys if k in e}, "start": start,
                        "sec": float(e.get("sec") or dflt)})
        elif layer == "effects" and e["kind"] == "transform" and start < 0:
            # a transform in an earlier clip: this clip starts in the after form (fx_rules: "done")
            out.append({**{k: e[k] for k in keys if k in e}, "start": 0.0, "sec": fx_vocab.SEC["transform"], "done": True})
    return out


def clip_stage(plan, ci):
    """The plan's stage as clip ci sees it, in seconds of the motion's own clock: the sets in order (the one a clip
    starts in is moved to 0) and the props whose scene overlaps the clip."""
    when, clip_len = clip_clock(plan, ci)
    st = plan.get("stage") or {}
    sets = []
    for e in st.get("sets") or []:
        t = when(e["sentence"], "start")
        if t <= 0:
            sets = [{"start": 0.0, "set": e["set"]}]
        elif t < clip_len and (not sets or sets[-1]["set"] != e["set"]):  # the same place goes on: one set, built once
            sets.append({"start": t, "set": e["set"]})
    props = []
    for e in st.get("props") or []:
        a, b = when(e["from_sentence"], "start"), when(e["to_sentence"], "end")
        start = when(e["sentence"], e.get("at", "start"))
        if b <= 0 or a >= clip_len or not 0 <= start <= clip_len:
            continue
        n = {"kind": e["kind"], "start": start, "where": e.get("where", stage_vocab.DEFAULT_WHERE), "from": max(0.0, a),
             "to": min(clip_len, b)}
        if "use_sentence" in e:
            n["use"], n["sec"] = when(e["use_sentence"], e.get("use_at", "start")), stage_vocab.USE_SEC[e["kind"]]
        if e.get("show") in stage_vocab.SHOW and e["show"] != "auto":
            n["show"] = e["show"]
        props.append(n)
    return sets, props


def clip_scenery(plan, ci):
    """The plan's scenery timeline as clip ci sees it: sentence numbers become seconds from the clip start.
    A change that is over before the clip starts is folded into the clip's starting words, one that starts
    after its end is left out, so the rules only build what this clip shows."""
    sn = plan.get("scenery") or {}
    out = {ch: sn.get(ch, d) for ch, d in scenery_vocab.DEFAULT.items()}
    when, clip_len = clip_clock(plan, ci)
    changes = []
    for c in sn.get("change") or []:
        changes.append({"start": when(c["sentence"], c.get("at", "start")), "sec": float(c.get("sec", 0)),
                        **{ch: c[ch] for ch in scenery_vocab.CHANNELS if ch in c}})
    out["change"] = []
    for c in sorted(changes, key=lambda x: x["start"]):
        if c["start"] + c["sec"] <= 0:
            out.update({ch: c[ch] for ch in scenery_vocab.CHANNELS if ch in c})
        elif c["start"] < clip_len:
            out["change"].append(c)
    return out


def write_shots(plan, ci, path, edit=True, character=None, voices=None):
    """Shot list for camera_rules.py: each sentence's camera words, starting at that sentence, the clip's
    scenery for scenery_rules.py, its cast states for cast_rules.py, its effects for fx_rules.py and its edits
    for edit_rules.py. The time words (freeze, slow, fast) and a statue's hold bend the clock, so every time
    written here is moved through the time map: the file is in seconds of the video. "text" (for
    text_overlay.py, after the render) is written the same way.
    edit=False (--no-edit, the judge loop): no edits, no hold and no text; the video keeps the motion's own clock."""
    times, fades = clip_edit(plan, ci) if edit else ([], [])
    cast, holds = clip_cast(plan, ci)
    knots = edit_time.build(sum(s["sec"] for s in plan["clips"][ci]["sentences"]), times)
    holds = holds if edit else []

    def out(t):
        return round(edit_time.to_out(knots, t), 3)
    shots, t = [], 0.0
    for s in plan["clips"][ci]["sentences"]:
        shots.append({"start": out(t), "shot": s.get("shot", "follow"), "angle": s.get("angle", "front"),
                      "height": s.get("height", "eye")})
        t += s["sec"]
    scenery = clip_scenery(plan, ci)
    for c in scenery["change"]:
        c["start"], c["sec"] = out(c["start"]), round(out(c["start"] + c["sec"]) - out(c["start"]), 3)
    spec = {"shots": shots, "scenery": scenery}
    if not edit_time.is_identity(knots) or fades or holds:
        spec["edit"] = {"time_map": [list(k) for k in knots], "fades": [{**f, "start": out(f["start"])} for f in fades]}
        if holds:
            spec["edit"]["pose_hold"] = holds
    if cast["state"] != cast_vocab.DEFAULT or cast["change"]:
        spec["cast"] = {"state": cast["state"], "change": [{**c, "start": out(c["start"])} for c in cast["change"]]}
        if (character or {}).get("cast"):
            spec["character"] = {"cast": character["cast"]}
    sets, props = clip_stage(plan, ci)
    if props or any(x["set"] != stage_vocab.DEFAULT_SET for x in sets):
        spec["stage"] = {"sets": [{**x, "start": out(x["start"])} for x in sets],
                         "props": [{**x, **{k: out(x[k]) for k in ("start", "from", "to", "use") if k in x}} for x in props]}
    effects = clip_moments(plan, ci, "effects")
    if effects:
        spec["effects"] = [{**e, "start": out(e["start"])} for e in effects]
    if edit:
        spec["text"] = [{**e, "start": out(e["start"])} for e in clip_moments(plan, ci, "text")]
    if edit and voices:
        # a text drawn letter by letter that shows a spoken line (the same words, starting within a second of it):
        # its letters come in as the voice says them
        when, clip_len = clip_clock(plan, ci)
        for e in spec["text"]:
            if not text_vocab.by_letter(e):
                continue
            for k, sp in enumerate(plan.get("speech") or []):
                t0 = out(when(sp["sentence"], sp.get("at", "start")))
                if k in voices and sp["text"].strip() == e["text"].strip() and abs(t0 - e["start"]) <= 1.0:
                    e["chars"], said = mouth_rules.letter_times(e["text"], voices[k]["query"], t0)
                    e["start"], e["sec"] = t0, round(max(float(e["sec"]) - (t0 - e["start"]), said - t0 + 0.8), 3)
                    break
    if edit and voices and ci == len(plan["clips"]) - 1:
        # a video with a VOICEVOX voice must name it: the credit of character.json "voice" stands small at the
        # bottom right for the last seconds (the speaker's rules: sounds\声の候補.md)
        v = (character or {}).get("voice") or {}
        credit, total = v.get("credit") or f"VOICEVOX:{v.get('speaker', '')}", out(sum(s["sec"] for s in plan["clips"][ci]["sentences"]))
        spec["text"].append({"kind": "place", "text": credit, "pos": "bottom_right", "font": "thin",
                             "start": round(max(0.0, total - CREDIT_SEC), 3), "sec": CREDIT_SEC})
    keys = (character or {}).get("shape_keys")
    if keys:
        # a character with face shape keys (character.json "shape_keys"): the mouth of its spoken lines, from their
        # reading (mouth_rules.py; a line's own pace, not bent by slow or fast), and blinks all along the video
        # except while it is a statue. Seconds of the video, like the texts.
        when, clip_len = clip_clock(plan, ci)
        mouth = []
        for k, e in enumerate(plan.get("speech") or []):
            start = when(e["sentence"], e.get("at", "start"))
            if 0 <= start < clip_len:  # with a voice the mouth follows it; without, the reading at a fixed pace
                mouth += mouth_rules.from_query(voices[k]["query"], out(start)) if k in (voices or {}) \
                    else mouth_rules.from_text(e.get("kana") or e["text"], out(start))
        seed = f"{(character or {}).get('name', '')}/{ci}/{len(plan['clips'][ci]['sentences'])}"
        blink = mouth_rules.blinks(out(clip_len), seed, [(out(a), out(b)) for a, b in holds]) if keys.get("blink") else []
        # written even when empty: face_rules.py first sets every key to 0, whatever the character file was saved
        # with (ichigo_anim_target.blend 2026-10-12 was saved with all of them at 1)
        spec["face"] = {"mouth": mouth, "blink": blink}
        spec["character"] = {**spec.get("character", {}), "shape_keys": keys}
    style = plan.get("style") or style_vocab.DEFAULT
    if style != style_vocab.DEFAULT:
        # the look of the whole video (style_rules.py), with the character's own outline values (character.json "toon")
        spec["style"] = style
        if (character or {}).get("toon"):
            spec["character"] = {**spec.get("character", {}), "toon": character["toon"]}
    json.dump(spec, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return spec


def speak(plan, character, out):
    """The spoken lines as voice files, for a character with a voice (character.json "voice": {"speaker": "雨晴はう",
    "style": "ノーマル", "speed": 1.0, "pitch": 0.0, "intonation": 1.0}; VOICEVOX, CPU, no model asked).
    {index of the line in plan["speech"]: {"wav", "query"}}; {} without a voice. A line already spoken with the
    same words and settings is taken from runs\\NAME\\voice, so a re-run costs nothing."""
    v = (character or {}).get("voice")
    if not v or not plan.get("speech"):
        return {}
    import voicevox
    voicevox.start()
    styles = voicevox.speakers().get(v.get("speaker"), {})
    sid = styles.get(v.get("style", "ノーマル"), next(iter(styles.values()), None))
    if sid is None:
        sys.exit(f"character.json voice: VOICEVOX has no speaker '{v.get('speaker')}'")
    folder, voices = os.path.join(out, "voice"), {}
    os.makedirs(folder, exist_ok=True)
    for k, e in enumerate(plan["speech"]):
        scales = {"speedScale": v.get("speed"), "pitchScale": v.get("pitch"), "intonationScale": v.get("intonation")}
        key = hashlib.sha256(json.dumps([e["text"], sid, scales], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
        wav, qf = os.path.join(folder, key + ".wav"), os.path.join(folder, key + ".json")
        if not (os.path.exists(wav) and os.path.exists(qf)):
            json.dump(voicevox.synth(e["text"], sid, wav, **scales), open(qf, "w", encoding="utf-8"), ensure_ascii=False)
        voices[k] = {"wav": wav, "query": json.load(open(qf, encoding="utf-8"))}
    return voices


def sound_spec(plan, edit=True, voices=None):
    """The plan's music and sounds for sound_mix.py, in seconds of the joined video: every "when" goes through its
    clip's time map (like the texts), then the lengths of the clips before it are added. The sounds themselves are
    never slowed or sped up; only their start moves. Automatic sounds (sound_mix.auto) are added when the plan asks."""
    snd = plan.get("sound") or {}
    clocks, first, t0 = [], 0, 0.0
    for ci, c in enumerate(plan["clips"]):
        when, clip_len = clip_clock(plan, ci)
        knots = edit_time.build(clip_len, clip_edit(plan, ci)[0] if edit else [])
        clocks.append((first, first + len(c["sentences"]), when, knots, t0))
        first, t0 = first + len(c["sentences"]), t0 + knots[-1][0]

    def at(i, a):
        lo, hi, when, knots, off = next(k for k in clocks if k[0] <= int(i) < k[1])
        return round(off + edit_time.to_out(knots, when(i, a)), 3)
    bgm = [{"track": e["track"], "volume": e.get("volume", sound_vocab.DEFAULT_VOLUME),
            "sec": float(e.get("sec", sound_vocab.BGM_FADE)), "start": at(e["sentence"], e.get("at", "start"))}
           for e in snd.get("bgm") or []]
    se = []
    for e in list(snd.get("se") or []) + sound_mix.auto(plan):
        n = {"kind": e["kind"], "volume": e.get("volume", sound_vocab.DEFAULT_VOLUME), "start": at(e["sentence"], e.get("at", "start"))}
        if e.get("sec"):
            n["end"] = round(n["start"] + float(e["sec"]), 3)
        elif "to_sentence" in e:
            n["end"] = at(e["to_sentence"], e.get("to_at", "end"))
        if e.get("auto"):
            n["auto"] = e["auto"]
        se.append(n)
    voice = [{"file": v["wav"], "text": plan["speech"][k]["text"],
              "start": at(plan["speech"][k]["sentence"], plan["speech"][k].get("at", "start"))}
             for k, v in sorted((voices or {}).items())]
    return {"bgm": bgm, "se": se, "voice": voice, "gen": snd.get("gen") or {}}


def has_sound(spec):
    return bool(spec["se"] or spec.get("voice")) or any(e["track"] != sound_vocab.DEFAULT_BGM for e in spec["bgm"])


def scenery_line(sn):
    return "/".join(sn[ch] for ch in scenery_vocab.CHANNELS) + "".join(
        f" -> {'/'.join(c[ch] for ch in scenery_vocab.CHANNELS if ch in c)}@{c['start']:g}s+{c['sec']:g}s" for c in sn["change"])


def shoot(stem, log, quality="preview"):
    """--reshoot: camera and light rules on the saved clip, rendered to STEM_shot_*.mp4 (motion untouched)."""
    for v in glob.glob(stem + "_shot_*.mp4"):
        os.remove(v)
    return run([BLENDER, "-b", stem + ".blend", "--python", os.path.join(TOOLS, "apply_shots.py"), "--",
                stem + "_shots.json", "--render", stem + "_shot_", "--quality", quality], log)


TEXT_ENGINE = "ffmpeg"  # --text-engine: "ffmpeg" (text_overlay.py) or "hyperframes" (hf_overlay.py)


def with_text(video, spec, out, i):
    """The clip's video with its texts burnt in (text_overlay.py), as textNN.mp4; the video itself when it has none.
    Not named clipNN_...: the judge and last_video() look for the newest clipNN_*.mp4."""
    if not spec.get("text"):
        return video
    final = os.path.join(out, f"text{i:02d}.mp4")
    (hf_overlay if TEXT_ENGINE == "hyperframes" else text_overlay).overlay(video, final, spec["text"])
    return final


def last_video(prefix):
    vids = sorted(v for v in glob.glob(prefix + "*.mp4") if prefix.endswith("_shot_") or "_shot_" not in v)
    if not vids:
        sys.exit(f"no video {prefix}*.mp4: see run.log")
    return vids[-1]


def run(cmd, log):
    t = time.time()
    with open(log, "a", encoding="utf-8") as f:
        f.write("\n== " + " ".join(cmd) + "\n")
        f.flush()
        rc = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT)
    if rc != 0:
        sys.exit(f"failed ({rc}): see {log}")
    return round(time.time() - t, 1)


def judged(a):
    """--judge N: loop.py runs structure -> generate -> judge -> fix (each round is a plain run of this script,
    without --judge), then the best round's video is copied to runs\\NAME\\NAME.mp4, where a plain run puts it."""
    cmd = [sys.executable, os.path.join(TOOLS, "loop.py"), a.script, "--name", a.name, "--rounds", str(a.judge),
           "--seed", str(a.seed)]
    cmd += ([] if a.no_tmr else ["--tmr"]) + ([] if a.no_images else ["--images"])
    cmd += (["--story", a.story] if a.story else []) + (["--character", a.character] if a.character else [])
    cmd += (["--allow-new"] if a.allow_new else []) + (["--target", a.target] if a.target != DEFAULT_TARGET else [])
    if a.spells:
        os.environ["ANIM_SPELLS"] = "1"  # every round is a run of this script: the rounds read it from here
    rc = subprocess.call(cmd)
    out = os.path.join(ANIM, "runs", a.name)
    best_txt = os.path.join(out, "best.txt")
    if rc != 0 or not os.path.exists(best_txt):
        sys.exit(rc or 1)
    best = open(best_txt, encoding="utf-8").read().strip()
    final = os.path.join(out, a.name + ".mp4")
    shutil.copy(os.path.join(best, os.path.basename(best) + ".mp4"), final)
    best_plan = json.load(open(os.path.join(best, "beats.json"), encoding="utf-8"))
    has_edit = bool(best_plan.get("edit") or best_plan.get("text") or any(
        s.get("state") in cast_vocab.HOLD_STILL for c in best_plan["clips"] for s in c["sentences"]))
    if a.quality != "preview" or has_edit:
        # the loop judges previews without the edits; only the best round is rendered again at the asked quality
        # and with the edits (camera, scenery and edits re-applied to its saved clip, motion untouched)
        shutil.copy(final, os.path.join(out, a.name + "_preview.mp4"))
        name = os.path.basename(best)
        rc = subprocess.call([sys.executable, os.path.abspath(__file__), a.script, "--name", name, "--beats",
                              os.path.join(best, "beats.json"), "--reshoot", "--quality", a.quality]
                             + (["--target", a.target] if a.target != DEFAULT_TARGET else []))
        if rc != 0:
            sys.exit(rc)
        shutil.copy(os.path.join(best, name + ".mp4"), final)
    print("DONE", final, "best round", best)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("--name", required=True)
    ap.add_argument("--target", help="the character's .blend (default: the one this NAME was made with before, "
                                     "else たいまつ探検家). Its character.json is read from the same folder")
    ap.add_argument("--beats", help="use this plan instead of asking the LLM")
    ap.add_argument("--seed", default="0")
    ap.add_argument("--llm", default="qwen3:8b")
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--reshoot", action="store_true",
                    help="only re-apply camera/light from the plan (edit runs/NAME/beats.json, pass it with --beats)")
    ap.add_argument("--quality", choices=["preview", "final"], default="preview",
                    help="render size and samples (render_quality.py); with --judge only the best round is redone at final")
    ap.add_argument("--retext", action="store_true",
                    help="only burn the plan's texts in again (edit \"text\" in runs/NAME/beats.json, pass it with "
                         "--beats): no generation and no render, seconds instead of minutes")
    ap.add_argument("--text-engine", choices=["ffmpeg", "hyperframes"], default="ffmpeg",
                    help="how the texts are drawn: ffmpeg drawtext + ASS (text_overlay.py, default) or HTML by "
                         "HyperFrames (hf_overlay.py; letter-by-letter texts still ASS). Works with --retext")
    ap.add_argument("--no-edit", action="store_true",
                    help="leave the plan's edits (fades, freeze, slow) out of this render; the judge loop uses it, "
                         "so the judge sees every beat at the motion's own time and never a faded picture")
    ap.add_argument("--item-hand", choices=["right", "left", "none"], help="hand that holds an item (default: per target)")
    ap.add_argument("--judge", type=int, metavar="N", help="structure, judge every beat and fix up to N rounds (loop.py)")
    ap.add_argument("--story", help="with --judge: use this story.json instead of structuring the script; "
                                    "without --judge (give its beats.json with --beats): its after-generation fixes "
                                    "are applied (post_spec.py: a plain bow no deeper than 45 deg, boosted nods)")
    ap.add_argument("--character", help="with --judge: character.json for the structuring")
    ap.add_argument("--no-images", action="store_true", help="with --judge: no image judge (no claude -p cost)")
    ap.add_argument("--no-tmr", action="store_true", help="with --judge: no TMR check")
    ap.add_argument("--allow-new", action="store_true", help="with --judge: allow sentences that still need encoding")
    ap.add_argument("--spells", action="store_true",
                    help="incantations get a charge and a cast effect in their element's color (spell_rules.py, no model "
                         "asked). Off unless given; also on when the script has a line 「呪文エフェクト：あり」, and it "
                         "stays on for later runs of the same NAME (runs\\NAME\\spells.on; delete the file to switch it off)")
    ap.add_argument("--resound", action="store_true",
                    help="only lay the plan's music and sounds under the video again (edit \"sound\" in "
                         "runs/NAME/beats.json, pass it with --beats): no generation, no render, the picture is copied")
    ap.add_argument("--auto-se", action="store_true",
                    help="the moments the other layers have (a chest opening, lightning, a title, footsteps...) get a "
                         "sound by themselves (sound_vocab.AUTO, no model asked). Off unless given; also on when the "
                         "script has a line 「効果音：自動」, and it stays on for later runs of the same NAME "
                         "(runs\\NAME\\autose.on; delete the file to switch it off)")
    ap.add_argument("--no-cache", action="store_true",
                    help="make the script's music (「BGM：作る（…）」, bgm gen1/gen2/gen3; bgm_gen.py) again even when "
                         "sounds\\bgm_gen has it for the same words. Without it the same words always reuse their file")
    ap.add_argument("--style", choices=sorted(style_vocab.STYLES),
                    help="the look of the whole video (style_vocab.py; anime: toon shading, outline, motion on twos). "
                         "Default: the script's line 「画風：アニメ」, else the plan's own, else normal. Works with --reshoot")
    a = ap.parse_args()
    global TEXT_ENGINE
    TEXT_ENGINE = a.text_engine
    out = os.path.join(ANIM, "runs", a.name)
    os.makedirs(out, exist_ok=True)
    # the character a run was made with is remembered (runs\\NAME\\run.json), so a later --retext, --resound or
    # --reshoot of the same NAME, and direct.py, need no --target to get the same voice, face and limits again
    rj = os.path.join(out, "run.json")
    saved = json.load(open(rj, encoding="utf-8")) if os.path.exists(rj) else {}
    a.target = a.target or saved.get("target") or DEFAULT_TARGET
    json.dump({**saved, "target": a.target}, open(rj, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if a.judge is not None:
        return judged(a)

    log = os.path.join(out, "run.log")
    timing = {}
    cj = os.path.join(os.path.dirname(a.target), "character.json")  # キャラ設定/README.md
    character = json.load(open(cj, encoding="utf-8")) if os.path.exists(cj) else {}
    # the hand that holds an item: --item-hand, else the character's own file, else the table above
    item_hand = a.item_hand or next((i.get("hand") for i in character.get("items") or [] if i.get("hand")), None) \
        or ITEM_HAND.get(a.target)
    item_hand = None if item_hand == "none" else item_hand

    # 1. plan
    t = time.time()
    if a.beats:
        plan = json.load(open(a.beats, encoding="utf-8"))
    else:
        plan = plan_with_llm(open(a.script, encoding="utf-8").read(), a.llm, item_hand)
    script_text = open(a.script, encoding="utf-8").read() if os.path.exists(a.script) else ""
    spell_mark, spell_log = os.path.join(out, "spells.on"), []
    if a.spells or os.environ.get("ANIM_SPELLS") == "1" or os.path.exists(spell_mark) or spell_rules.enabled(script_text):
        open(spell_mark, "w").close()
        sj = a.story or (os.path.join(os.path.dirname(os.path.abspath(a.beats)), "story.json") if a.beats else "")
        story = json.load(open(sj, encoding="utf-8")) if sj and os.path.exists(sj) else None
        gesture = character.get("gesture_hand") or {"right": "left", "left": "right"}.get(item_hand, "right")
        plan, spell_log = spell_rules.attach(plan, script_text, story, gesture)
    auto_mark = os.path.join(out, "autose.on")
    if a.auto_se or os.path.exists(auto_mark) or re.search(sound_vocab.AUTO_LINE, script_text, re.M):
        open(auto_mark, "w").close()
        plan["sound"] = {**(plan.get("sound") or {}), "auto": True}
    # music made for the script (bgm_gen.py): the script's 「BGM：作る（…）」 lines are bgm gen1, gen2, gen3. Their
    # words are kept in beats.json ("sound": {"gen"}) and in runs\\NAME\\bgm_gen.json, so a --resound with the
    # beats.json, or direct.py without the script, finds them again; the script's own lines come first.
    gen_file = os.path.join(out, "bgm_gen.json")
    gens, gen_warn = bgm_gen.from_script(script_text)
    if not gens:
        gens = (plan.get("sound") or {}).get("gen") \
            or (json.load(open(gen_file, encoding="utf-8")) if os.path.exists(gen_file) else {})
    if gens:
        plan["sound"] = {**(plan.get("sound") or {}), "gen": gens}
        json.dump(gens, open(gen_file, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # the look of the whole video (style_vocab.py): --style, else the script's line 「画風：アニメ」, else the plan's
    # own (beats.json from story.json "style"; direct.py passes it as --style). Kept in beats.json and story.json.
    style = a.style or style_vocab.from_script(script_text) or plan.get("style")
    if style and style in style_vocab.STYLES:
        plan["style"] = style
    plan, problems = check_plan(plan, item_hand)
    problems += gen_warn
    timing["plan"] = round(time.time() - t, 1)
    new = sorted({s["text"] for c in plan["clips"] for s in c["sentences"] if not cached(s["text"])})
    plan["new_sentences"] = new
    plan["problems"] = problems
    json.dump(plan, open(os.path.join(out, "beats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for i, c in enumerate(plan["clips"], 1):
        print(f"clip {i} [scenery {scenery_line(clip_scenery(plan, i - 1))}]: " + " | ".join(
            f"{s['text']} ({s['sec']}s, {s.get('shot', 'follow')}/{s.get('angle', 'front')}/{s.get('height', 'eye')}"
            f"{', ' + s['state'] if 'state' in s else ''}{', ' + s['grip'] if 'grip' in s else ''}{', ' + s['move'] if 'move' in s else ''})"
            for s in c["sentences"]))
    print(f"new sentences to encode: {len(new)} (about {3.5 + len(new) * 0.8:.0f} min if > 0)" if new else "all sentences cached")
    for e in (plan.get("stage") or {}).get("sets") or []:
        if e["set"] != stage_vocab.DEFAULT_SET:
            print("stage:", json.dumps(e, ensure_ascii=False))
    for e in (plan.get("stage") or {}).get("props") or []:
        print("prop:", json.dumps(e, ensure_ascii=False))
    for layer in ("edit", "effects", "text"):
        for e in plan.get(layer) or []:
            print(f"{layer}:", json.dumps(e, ensure_ascii=False) + ("  (left out: --no-edit)" if a.no_edit and layer != "effects" else ""))
    for line in spell_log:
        print(line)
    for e in plan.get("speech") or []:
        print("speech:", json.dumps(e, ensure_ascii=False)
              + ("" if character.get("shape_keys") else "  (no mouth: the character has no shape_keys)"))
    voices = {} if a.plan_only else speak(plan, character, out)
    sound = sound_spec(plan, not a.no_edit, voices)
    sound["regen"] = a.no_cache
    for k, g in sound["gen"].items():
        print(f"bgm {k}: {g.get('text', '')} -> {bgm_gen.english(g)}")
    for e in sound["bgm"] + sound["se"] + sound["voice"]:
        print("sound:", json.dumps(e, ensure_ascii=False) + ("  (left out: --no-edit)" if a.no_edit else ""))
    for p in problems:
        print("PROBLEM:", p)
    if a.plan_only:
        return
    final = os.path.join(out, a.name + ".mp4")
    silent = os.path.join(out, a.name + "_nosound.mp4")  # the joined picture, kept so the sound can be laid again
    if a.resound:  # music and sounds only: the joined video as it is
        if not os.path.exists(silent):
            if not os.path.exists(final):
                sys.exit(f"--resound: {final} not found (run once without --resound first)")
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", final, "-map", "0:v", "-c", "copy", silent], log)
        t = time.time()
        cues = sound_mix.mix(silent, final, sound)
        for c in cues["bgm"] + cues["se"] + cues["voice"]:
            print("mixed:", sound_mix.line(c))
        timing["sound"] = round(time.time() - t, 1)
        json.dump(timing, open(os.path.join(out, "timing_resound.json"), "w"), indent=1)
        print("DONE", final, json.dumps(timing))
        return
    if a.story and not a.reshoot and not a.retext:
        import post_spec
        post_spec.write(json.load(open(a.story, encoding="utf-8")), out, plan, (character.get("bow") or {}).get("max_deg"))
        if os.path.abspath(a.story) != os.path.abspath(os.path.join(out, "story.json")):
            shutil.copy(a.story, os.path.join(out, "story.json"))  # direct.py changes the run from its own story
    sj_run = os.path.join(out, "story.json")
    if plan.get("style") and os.path.exists(sj_run):  # the run's story says the look it was made with
        st = json.load(open(sj_run, encoding="utf-8"))
        if st.get("style", style_vocab.DEFAULT) != plan["style"]:
            st["style"] = plan["style"]
            json.dump(st, open(sj_run, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # 2-3. generate + retarget each clip
    videos = []
    for i, c in enumerate(plan["clips"], 1):
        stem = os.path.join(out, f"clip{i:02d}")
        pf = stem + "_prompt.txt"
        open(pf, "w", encoding="utf-8").write(" ".join(s["text"] for s in c["sentences"]))
        dur = " ".join(f"{s['sec']:g}" for s in c["sentences"])
        shots = write_shots(plan, i - 1, stem + "_shots.json", not a.no_edit, character, voices)
        if a.retext:  # texts only: the newest render of the clip, as it is
            shot = glob.glob(stem + "_shot_*.mp4")
            videos.append(with_text(last_video(stem + ("_shot_" if shot else "_")), shots, out, i))
            continue
        if a.reshoot:  # camera / light only: reuse the retargeted clip
            if not os.path.exists(stem + ".blend"):
                sys.exit(f"--reshoot: {stem}.blend not found (run once without --reshoot first)")
            timing[f"clip{i:02d}_shots"] = shoot(stem, log, a.quality)
            videos.append(with_text(last_video(stem + "_shot_"), shots, out, i))
            continue
        cons = stem + "_constraints.json"
        hold = bool(a.story) and len(plan["clips"]) == 1  # not judged by loop.py, which writes the file itself
        if hold and os.path.exists(cons):
            os.remove(cons)  # an earlier run's: its spots belong to that motion
        gen = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(TOOLS, "run_cached.ps1"),
               "-Out", stem, "-PromptFile", pf, "-Duration", dur, "-Seed", a.seed]
        timing[f"clip{i:02d}_generate"] = run(gen + (["-Constraints", cons] if os.path.exists(cons) else []), log)
        if not os.path.exists(stem + ".bvh"):
            sys.exit(f"no motion for clip {i}: see {stem}.log / {stem}.err.txt")
        if hold:  # "stands still" that keeps walking: hold the hips there and generate once more (hold_root.py)
            tool = [P.VENV_PY, os.path.join(TOOLS, "hold_root.py")]
            run(tool + ["--auto", a.story, out, cons], log)
            if os.path.exists(cons):
                print("still sentences kept walking: hips held, generating again", flush=True)
                timing[f"clip{i:02d}_generate"] += run(gen + ["-Constraints", cons], log)
            got = subprocess.run(tool + ["--measure", a.story, out], capture_output=True, text=True, encoding="utf-8",
                                 env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            print(got.stdout + got.stderr, end="", flush=True)
        post = stem + "_post.json"  # after-generation fixes (post_spec.py; written by loop.py, or above with --story)
        if os.path.exists(post):
            timing[f"clip{i:02d}_post"] = run([P.VENV_PY,
                                               os.path.join(TOOLS, "nod_boost.py"), stem, post], log)
            # bows with a max_deg made shallower (does nothing when the post file has no "bow" entry)
            timing[f"clip{i:02d}_post"] += run([P.VENV_PY,
                                                os.path.join(TOOLS, "bow_scale.py"), stem, post], log)
        fixes = (["--nod", stem + "_nod.json"] if os.path.exists(post) else []) \
            + (["--bow", stem + "_bow.json"] if os.path.exists(post) and os.path.exists(stem + "_bow.json") else [])
        grip = clip_spans(plan, i - 1, "grip", "two_hands")  # both hands on the item (character.json items[].two_hands)
        if grip:
            json.dump({"two_hands": grip}, open(stem + "_grip.json", "w", encoding="utf-8"), indent=1)
            fixes += ["--grip", stem + "_grip.json"]
        swim = clip_spans(plan, i - 1, "move", "swim")  # computed on the rig (cast_vocab.MOVES)
        if swim:
            json.dump({"ranges": [{"t0": t0, "t1": t1} for t0, t1 in swim]},
                      open(stem + "_swim.json", "w", encoding="utf-8"), indent=1)
            fixes += ["--swim", stem + "_swim.json"]
        if character.get("sway"):
            # a character with sway bones (hair, skirt: character.json "sway"): the motion is retargeted and saved
            # without camera or render, sway_bake.py keys the lag of those bones onto the motion's own clock, and
            # the clip is then filmed like a re-shoot. So the time words re-time the sway with the motion, and a
            # later --reshoot starts from a clip that already sways.
            timing[f"clip{i:02d}_retarget"] = run(
                [BLENDER, "-b", a.target, "--python", os.path.join(TOOLS, "retarget_kimodo.py"), "--",
                 stem + ".bvh", stem + ".blend"] + fixes, log)
            timing[f"clip{i:02d}_sway"] = run(
                [BLENDER, "-b", stem + ".blend", "--python", SWAY_BAKE, "--", stem + ".blend", "--rig",
                 (character.get("rig") or {}).get("armature", "Mini_rig")], log)
            timing[f"clip{i:02d}_shots"] = shoot(stem, log, a.quality)
            videos.append(with_text(last_video(stem + "_shot_"), shots, out, i))
            continue
        timing[f"clip{i:02d}_retarget"] = run(
            [BLENDER, "-b", a.target, "--python", os.path.join(TOOLS, "retarget_kimodo.py"), "--",
             stem + ".bvh", stem + ".blend", "--render", stem + "_", "--quality", a.quality,
             "--shots", stem + "_shots.json"] + fixes, log)
        videos.append(with_text(last_video(stem + "_"), shots, out, i))

    # 4. join
    t = time.time()
    lst = os.path.join(out, "concat.txt")
    open(lst, "w", encoding="utf-8").write("".join(f"file '{v}'\n" for v in videos))
    with_sound = has_sound(sound) and not a.no_edit
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
         silent if with_sound else final], log)
    timing["join"] = round(time.time() - t, 1)
    # 5. sound: music and sounds under the joined video (sound_mix.py); a plan without any leaves the video silent
    if with_sound:
        t = time.time()
        cues = sound_mix.mix(silent, final, sound)
        for c in cues["bgm"] + cues["se"] + cues["voice"]:
            print("mixed:", sound_mix.line(c))
        timing["sound"] = round(time.time() - t, 1)
    elif os.path.exists(silent):
        os.remove(silent)  # from an earlier run that had sound: --resound would lay it under the old picture
    timing["total"] = round(sum(v for v in timing.values()), 1)
    # a re-shoot keeps the timing of the run that generated the motion
    json.dump(timing, open(os.path.join(out, "timing_retext.json" if a.retext else "timing_reshoot.json" if a.reshoot
                                        else "timing.json"), "w"), indent=1)
    print("DONE", final, json.dumps(timing))


if __name__ == "__main__":
    main()
