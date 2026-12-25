"""Script text -> story.json (scenes, beats, intent, must_read_as, checks) with claude -p.

  python structure.py 台本.txt --out runs\\NAME [--model sonnet|opus] [--spells]
      writes story.json, beats.json (plan for script2video.py --beats), beat_ranges.json, intent_hash.json
      --spells: the same call also picks the element of coined incantations (story["spells"], read by spell_rules.py)
  python structure.py --rebeat runs\\NAME --judge runs\\NAME\\judge_2.json [--model opus]
      re-structures only the beats the judge escalated (cause = interpretation); other beats stay as they are

The upper model fills intent / must_read_as once. Later stages only read them (judge.py has no field to
write them); intent_hash.json is checked on every round so a change shows up.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm  # noqa: E402
import story_schema as S  # noqa: E402
import style_vocab  # noqa: E402

import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
ANIM = P.ANIM
KNOWHOW = os.path.join(ANIM, "prompts", "knowhow.md")
MAX_REBEAT = 2  # escalations per beat


def _dictionary():
    """Dictionary sentences the model may copy. Sentences that synonyms.txt rewrites are left out: the model
    would choose them on purpose ("stops" instead of "stands still") and script2video would undo it."""
    try:
        import script2video  # same folder on the PC
        syn = script2video.load_synonyms()
        return [t for t, _ in script2video.dictionary() if t.lower() not in syn]
    except Exception:
        return []


def normalize(story):
    """Apply script2video.check_plan's sentence rules to the story itself (synonyms.txt, dictionary wording,
    the free hand, MIN_SEC / MAX_SENT), so story.json, the judge and the generated motion all use the same
    sentences and seconds (loop test 2026-10-10: "stops" 1.5 s became "stands still" 2.0 s). Returns changes."""
    try:
        import script2video as V
    except Exception:
        return []
    syn, known = V.load_synonyms(), {t.lower(): t for t, _ in V.dictionary()}
    hand = story.get("character", {}).get("item_hand") or V.ITEM_HAND.get(V.DEFAULT_TARGET)
    changes = []
    for _, b in S.beats(story):
        for x in b["sentences"]:
            t = V.free_hand_fix(x["text"], hand)
            t = syn.get(t.lower(), known.get(t.lower(), t))
            sec = min(max(round(float(x["sec"]), 2), V.MIN_SEC), V.MAX_SENT)
            if t != x["text"] or sec != x["sec"]:
                changes.append(f"{b['id']}: {x['text']} {x['sec']} s -> {t} {sec} s")
                x["text"], x["sec"] = t, sec
    return changes


def _vocab():
    checks = "\n".join(f"  {k}: {v}" for k, v in S.CHECKS.items())
    scenery = "\n".join(f"  {ch}: " + "; ".join(f"{k} = {v}" for k, v in words.items()) for ch, words in S.SCENERY.items())
    return f"""Camera words: shot {S.SHOTS}, angle {S.ANGLES}, height {S.HEIGHTS}.
Scenery words (per scene):
{scenery}
Stage words (per scene): set = {"; ".join(f"{k} = {v}" for k, v in S.SETS.items())}
  props: {"; ".join(f"{k} = {v}" for k, v in S.PROPS.items())}
  where: {"; ".join(f"{k} = {v}" for k, v in S.WHERE.items())}
  show: {"; ".join(f"{k} = {v}" for k, v in S.SHOW.items())}
Cast state words (per beat): {"; ".join(f"{k} = {v}" for k, v in S.STATES.items())}
Grip words (per beat): {"; ".join(f"{k} = {v}" for k, v in S.GRIPS.items())}
Move words (per beat): {"; ".join(f"{k} = {v}" for k, v in S.MOVES.items())}
Effect words (per scene, each at a moment):
{chr(10).join(f"  {k} = {v}" for k, v in S.EFFECTS.items())}
Text words (per scene, each at a moment): {"; ".join(f"{k} = {v}" for k, v in S.TEXTS.items())}
{chr(10).join(f"  text {name}: " + "; ".join(f"{k} = {v}" for k, v in words.items()) for name, words in S.TEXT_OPTIONS.items())}
Edit words (per scene, each at a moment):
{chr(10).join(f"  {k} = {v}" for k, v in S.EDITS.items())}
Sound words (per scene): bgm = {"; ".join(f"{k} = {v}" for k, v in S.BGM.items())}
  se (each at a moment): {"; ".join(f"{k} = {v}" for k, v in S.SE.items())}
  volume: {"; ".join(f"{k} = {v}" for k, v in S.VOLUMES.items())}
Emotion {S.EMOTIONS}; gaze {S.GAZE}.
Checks (machine-measured on the generated motion; pick the ones that prove the intent, usually 1-3):
{checks}
  For actions that are easy to confuse, add a tmr check with "text" (a short plain sentence of the action,
  e.g. "A person nods.") and "vs" (the confusable ones, e.g. ["A person bows."]).
  A bow check carries the depth the script asks for: a light bow (軽く, 会釈, a small bow) "max_deg": 35; a deep
  bow (深く, 深々と, 最敬礼) "min_deg": 45; a plain bow neither. A bow deeper than max_deg is made shallower after
  generation, so keep the dictionary sentence "A person bows." for every depth.
  A wave gets wave_<hand> next to hand_up_<hand>: still frames cannot show the hand going side to side, so the
  measured wave decides that part."""


def load_character(path):
    """character.json next to the target .blend (仕様: 台本3D演技/キャラ設定/README.md). Missing -> defaults."""
    c = json.load(open(path, encoding="utf-8")) if path and os.path.exists(path) else {}
    items = c.get("items") or []
    item_hand = items[0].get("hand", "none") if items else "none"
    gesture = c.get("gesture_hand") or {"right": "left", "left": "right"}.get(item_hand, "right")
    return {"item_hand": item_hand, "gesture_hand": gesture, "avoid": c.get("avoid") or [],
            "items": [i.get("kind", "") for i in items], "notes": c.get("notes", "")}


def prompt_for(script, char, extra=""):
    item_hand = char["item_hand"]
    knowhow = open(KNOWHOW, encoding="utf-8").read() if os.path.exists(KNOWHOW) else ""
    words = "\n".join(f"- {t}" for t in _dictionary())
    return f"""You structure a Japanese promo-video script for a 3D character into scenes and beats.

For every beat:
- intent: in Japanese, 1-2 sentences, what the viewer must understand from this beat. Later stages treat it
  as the truth and never rewrite it, so make it specific (e.g. 「軽く同意する。お辞儀ではない」).
- must_read_as: in Japanese, 1-3 conditions someone can answer yes/no from 6 still frames of the beat
  (body parts, direction, size of the motion, what must NOT be seen).
- sentences: the body motion for the Kimodo text-to-motion model, following the rules below.
  Each sentence is English, starts with "A person", is ONE action, ends with "." and has no other ".".
  Copy dictionary sentences character for character when one fits; mark others new_sentence: true.
  At most 10 s per sentence; 2 s or more; 3 s or more for jumps, sitting, standing up;
  head-only motions (nod, shake) 4 s with a count ("twice").
- The character holds {", ".join(char["items"]) or "an item"} in the {item_hand} hand. Gestures (waving, pointing)
  use the {char["gesture_hand"]} hand. For a gesture beat use angle "front" or "front_{char["gesture_hand"]}"
  so that hand is not hidden behind the body.
- Never use these motions: {"; ".join(char["avoid"]) or "(none)"}.
- checks: from the list below, those that prove the intent. When a beat has several sentences and a check
  belongs to one of them only (e.g. "still" for the stop, not for the walk before it), give "on" = the
  index of that sentence in the beat.
- Camera: "follow", "front", "eye" unless the script asks for something else (寄り/アップ -> closeup,
  引き/全景 -> wide, バストアップ -> medium, パン -> pan, 寄っていく -> dolly_in, あおり -> low, 俯瞰 -> high,
  後ろ姿 -> back). Repeat the previous beat's choice when the script says nothing new.
- Scenery per scene (no motion model involved; pick words from the lists only): "light", "grade" (a color
  treatment laid over the whole picture) and "air". Use "keep", "normal", "clear" unless the script names a
  time of day or a mood (light), a color treatment such as セピア, モノクロ, 回想 (grade), or 霧, もや (air).
  Every scene states its own scenery in full: nothing carries over from the scene before. When a scene goes on
  under the light, grade or air the previous scene ended with (そのまま, 引き続き), write that word again.
  "change" stays [] unless the script says the scenery changes during the scene (夕方から夜になる, 霧が出てくる,
  霧が晴れる, 色が戻る). For each such change give "at" = when it starts (the beat id, the index of the
  sentence in that beat, and "start", "end" or seconds into that sentence), "sec" = how long it takes
  (0 = a cut; a time of day passing or fog rolling in takes several seconds) and only the words that change.
- Stage per scene: "set" is the place. Use "keep" unless the script names a place (洞窟 -> cave, 草原 / 野原 -> field,
  森 -> forest, 部屋 / 室内 / 遺跡の中 -> room, 何もない場所 -> empty); like the scenery, every scene states its own.
  "props" stays [] unless the script puts a thing there (扉, 宝箱, かがり火, 水晶, 柱, 岩). A prop stands where the
  character is at the moment "at", on the side "where" as the character faces then: for a thing the character
  walks up to and stops at, "at" is the start of the sentence in which it stands in front of it, "where" "front".
  A tall thing in front (a door, a pillar) stands between the character and a camera at the front: film that
  beat from behind (angle "back") or from the side the thing is not on, unless the script says otherwise.
  While a thing changes, the camera steps back to show it with the character; give "show": "stay" only when the
  script wants the change at the edge of the picture or unnoticed (画面の端で, さりげなく, カメラは動かさず).
  Give "use" only when the script says the thing changes (扉が開く, 宝箱を開ける, 火がつく, 水晶が光る): the moment
  the change starts.
- Cast state per beat: "state" is "normal" unless the script says what the character is made of in that beat
  (石像, 石になっている -> stone; プラモデル, 模型, フィギュアの姿 -> plamo; 半透明, 幽霊, 透けている -> ghost; 光をまとう, 体が光る -> glow). A stone beat still
  needs a motion sentence (use "A person stands still."); on screen the statue holds the pose of the beat's end.
- Grip per beat: "grip" is "one_hand" unless the script says the held item is held with both hands in that beat
  (両手で持つ, 両手で構える, 両手で突く, 両手で振り下ろす -> two_hands). The motion sentence of such a beat says both
  hands too (e.g. "A person holds a spear with both hands in front of the body."); the second hand is put on the
  item after generation, so the sentence only has to bring both hands together in front.
- Move per beat: "move" is "none" unless the script says the character swims in that beat (泳ぐ, 泳いでくる, 泳いで離れる
  -> swim). The motion sentence of a swim beat is exactly "A person stands still." (the swim is computed on top of it
  and carries the character forward), and the beat gets no "travel" and no "still" check. Swimming and what follows
  (止まる, 手を振る) are separate beats.
- Effects per scene: "effects" stays [] unless the script has such a moment (石が解ける, 石になる, 稲妻 / 雷, 白く光る /
  フラッシュ, 光の粒 / きらめき, 土煙). "at" is written like a scenery change's "at". When a statue comes alive, put
  "unstone" at the start of the first beat after the stone beats; for a character turning to stone, "petrify" at
  the start of the first stone beat. Give "sec" only when the script says how long.
  A character changing into another form (変身する, 〜に変わる, 〜の姿になる, 着替える) is "transform", with "into" =
  the after form's name as the script gives it (e.g. 「ウェアウルフに変身」 -> "werewolf", 「水色のドレスに着替える」 ->
  "dress_blue"; use the name the script's cast or notes give, in lowercase ASCII) and "theme" = how it swaps:
  光って変身する / ぱっと変わる -> flash; 溶けて変わる / 光に包まれて変わる -> dissolve; ぬるっと着替える /
  ぬるっと変わる / じわじわ変わる -> morph (leave "theme" out when the script does not say). "at" is the moment the
  change starts; give "sec" only when the script says how long.
- Text per scene: "text" stays [] unless the script asks for words on screen (字幕, テロップ, タイトル, 「…」と表示).
  A spoken line alone is not a request for a caption. "text" is the words exactly as they should appear.
  "sec" of a text is seconds of the finished video: a slow span takes twice its seconds, a freeze adds its own.
  Give "font", "effect" or "pos" only when the script asks for a typeface (明朝体で, 手書き風に), a way of appearing
  (1文字ずつ, 下から出る, 震える文字, ぱっと出す) or a place (右上に, 画面の上に); otherwise leave them out and the
  kind's own look is used (a "place" text is already at the top left, a caption at the bottom, a title in the center).
  Letters that move one by one: kind "lyric" is for 歌詞, 飾り文字, リリックモーション (words of a song, a line shown as
  decoration). Give "motion" (how the letters come in) or "look" (colors and glow) only when the script asks for
  them (ポンと出る, 落ちてくる, 浮かぶ, カラオケのように色がつく, ドンと出す, ネオン, ピンクに光る, 縦書きで -> pos right or
  left); they may also be given on a caption or a title. Without them a lyric uses pop and white. When a spoken
  line is also shown, use the same words in "text" and the same "at": its letters then follow the voice.
- Speech per scene: "speech" stays [] unless the script says the character speaks a line aloud (「…」としゃべる,
  と言う, と話す). "text" is the line as written, "kana" its reading in hiragana only (no kanji, no katakana;
  keep 、 and 。), "at" the moment the character starts to speak it. It only moves the mouth: a caption for the
  same line is still a separate "text" entry, and only when the script asks for one.
- Edit per scene: "edit" stays [] unless the script asks for it (暗転, フェードイン, フェードアウト, 止まる /
  ストップモーション, スロー, 早回し). "at" is written like a scenery change's "at". fade_in, fade_out and dip
  take "sec" (about 1; a dip at the first sentence of a scene joins it to the scene before). freeze takes
  "sec" = how long the pose is held; the motion sentences stay as they are (do NOT add a "stands still"
  sentence for the freeze). slow and fast take "to" = where the span ends, and no "sec".
- Sound per scene: nothing sounds unless the script asks for it. "bgm" is "none" unless the script asks for
  music (BGM, 音楽, 曲); pick the word whose meaning fits what the script says. Like the scenery, every scene
  states its own: when the music of the scene before goes on (そのまま, 流れ続ける), write the same word again and
  it plays on without starting over; "none" stops it. Give "volume" only for 小さく / 静かに (soft) or 大きく (loud),
  and "fade" only when the script says how fast it comes in. "change" stays [] unless the music or its volume
  changes during the scene ("at" is written like a scenery change's "at").
  A line 「BGM：作る（…）」 asks for music made from its words: the 1st such line of the script is "gen1", the 2nd
  "gen2", the 3rd "gen3"; use that word for the scene the line is in and the scenes after it, like any other track.
  "se" stays [] unless the script asks for a sound (効果音, 〜の音, 足音, SE): "kind" is the word whose meaning fits,
  "at" the moment it starts. Footsteps go on for their motion sentence and a place's sound for the rest of the
  scene by themselves; give "sec" only when the script says how long. An effect or a prop alone is not a request
  for a sound. "auto" is true only when the script says the sounds of this scene are added automatically
  (効果音は自動, 効果音おまかせ).

{_vocab()}

Rules for motion sentences (tested know-how):
{knowhow}

Dictionary (pre-encoded, fast):
{words}
{extra}
Script:
{script}
"""


def save(story, out):
    os.makedirs(out, exist_ok=True)
    changes = normalize(story)
    if changes:
        with open(os.path.join(out, "normalize.log"), "a", encoding="utf-8") as f:
            f.write("\n".join(changes) + "\n")
    plan, ranges = S.to_plan(story)
    json.dump(story, open(os.path.join(out, "story.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(plan, open(os.path.join(out, "beats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(ranges, open(os.path.join(out, "beat_ranges.json"), "w", encoding="utf-8"), indent=1)
    json.dump({b["id"]: S.intent_hash(b) for _, b in S.beats(story)},
              open(os.path.join(out, "intent_hash.json"), "w", encoding="utf-8"), indent=1)


def spells_note(script):
    """--spells: the lines of the prompt that ask for the element of coined incantations, inside the one call.
    "" when the keyword table of spell_rules.py names the element of every spell (then nothing is asked)."""
    import spell_rules
    coined = [sp["text"] for sp in spell_rules.find(script) if not sp["known"]]
    if not coined:
        return ""
    return ("\n- Spells: these incantations of the script name no element in plain words. For each, add to the "
            "top-level \"spells\" list its \"text\" (copied character for character) and the \"element\" its sound "
            "and the scene suggest (" + "; ".join(f"{k} = {v}" for k, v in S.FX_OPTIONS["color"].items()) + "). "
            "Do not add effects for them: the spell effects are placed afterwards.\n"
            + "\n".join(f"  {t}" for t in coined) + "\n")


def structure(script, char, model, note=""):
    extra = note
    for _ in range(2):  # one redo when intent / must_read_as come back empty
        story, meta = llm.ask(prompt_for(script, char, extra), S.STORY_SCHEMA, model=model, tools="", label="structure")
        problems = S.validate(story)
        if not problems:
            style = style_vocab.from_script(script)  # 「画風：アニメ」: read here, never asked of the model
            if style and style != style_vocab.DEFAULT:
                story["style"] = style
            return story, meta
        extra = note + "\nYour previous answer had these problems, fix them:\n" + "\n".join(problems) + "\n"
    raise RuntimeError("structuring failed: " + "; ".join(problems))


def rebeat(run, judgement, model):
    story = json.load(open(os.path.join(run, "story.json"), encoding="utf-8"))
    log_path = os.path.join(run, "rebeat_log.json")
    log = json.load(open(log_path, encoding="utf-8")) if os.path.exists(log_path) else {}
    todo = [b for b in judgement["beats"] if b["cause"] == "interpretation" and log.get(b["id"], 0) < MAX_REBEAT]
    if not todo:
        return story, []
    one_beat = S.STORY_SCHEMA["properties"]["scenes"]["items"]["properties"]["beats"]["items"]
    schema = {"type": "object", "properties": {"beats": {"type": "array", "items": one_beat}}, "required": ["beats"]}
    by_id = {b["id"]: b for _, b in S.beats(story)}
    lines = []
    for j in todo:
        lines.append(json.dumps({"beat": by_id[j["id"]], "why_it_failed": j["action"]["escalate"],
                                 "checks": j["checks"], "metrics": j.get("metrics", {}),
                                 "image_answers": j["images"]}, ensure_ascii=False))
    words = "\n".join(f"- {t}" for t in _dictionary())
    char = story.get("character", {})
    p = f"""These beats of a structured script could not be acted as planned, even after the fixed retries.
Rewrite each beat (same id) so the motion model can perform it and a viewer reads it as intended.
You may change the sentences, seconds, checks and camera words. Copy intent and must_read_as unchanged:
they are fixed by the first structuring step and are restored after your answer.
Every sentence is at least 2 s and at most 10 s (shorter or longer ones are stretched or cut before generation).
A new sentence costs minutes of encoding and a lot of memory: build the sentences from the dictionary below
(you may reorder them, split the beat into several of them, or change the seconds). Write a new sentence only
when nothing in the dictionary can work, and mark it new_sentence: true.
The "text" and "vs" of a tmr check must be dictionary sentences too (others cannot be measured).
Seen on this model (loop tests 2026-10-10): after a walk, "A person stands still." keeps walking for its
whole length (2 s or 3.5 s) and stops only when the next sentence starts; a nod right after another gesture
barely moves the head. The seed is shared by the whole clip, so changing it changes every beat.
The character holds {", ".join(char.get("items", [])) or "an item"} in the {char.get("item_hand", "none")} hand;
never use: {"; ".join(char.get("avoid", [])) or "(none)"}.
For a gesture beat keep the camera on the gesturing hand's side: angle "front" or "front_<that hand>", never the
item hand's side (loop_cave7: front_right hid the waving left hand behind the body).

{_vocab()}

Dictionary (pre-encoded, fast):
{words}

{chr(10).join(lines)}
"""
    out, _ = llm.ask(p, schema, model=model, tools="", label="rebeat")
    changed, proposed = [], {}
    for nb in out["beats"]:
        if nb["id"] in by_id:
            # later stages never rewrite the intent (README「後段は意図を書き換えられない」); loop_cave4 showed
            # the model adding detail to it anyway, so keep the original and only log the proposal
            orig = {k: by_id[nb["id"]][k] for k in ("intent", "must_read_as")}
            if any(nb.get(k) != v for k, v in orig.items()):
                proposed[nb["id"]] = {k: nb.get(k) for k in orig}
            nb.update(orig)
            # fixes already applied (hips held, nod boosted) stay on the sentence their check measures,
            # otherwise the rewrite drops them (loop_cave6: the nod lost its boost and failed again)
            for flag, kind in (("hold_root", "still"), ("nod_boost", "nod")):
                if any(x.get(flag) for x in by_id[nb["id"]]["sentences"]):
                    c = next((c for c in nb.get("checks", []) if c["kind"] == kind), None)
                    if c is not None:
                        on = c.get("on")
                        for x in (nb["sentences"] if on is None or on >= len(nb["sentences"]) else [nb["sentences"][on]]):
                            x[flag] = True
            by_id[nb["id"]].clear()
            by_id[nb["id"]].update(nb)
            log[nb["id"]] = log.get(nb["id"], 0) + 1
            changed.append(nb["id"])
    json.dump(log, open(log_path, "w", encoding="utf-8"), indent=1)
    if proposed:
        with open(os.path.join(run, "rebeat_intent_proposed.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(proposed, ensure_ascii=False) + "\n")
    return story, changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script", nargs="?")
    ap.add_argument("--out")
    ap.add_argument("--model", default="sonnet")  # try Sonnet first; Opus when the reading is flat
    ap.add_argument("--character", help="character.json (default: next to the target .blend)")
    ap.add_argument("--rebeat")
    ap.add_argument("--judge")
    ap.add_argument("--spells", action="store_true",
                    help="for script2video.py --spells: also choose the element of incantations whose words name "
                         "none (in the same call; nothing is asked when the keyword table knows them all)")
    a = ap.parse_args()
    os.environ.setdefault("ANIM_RUN", os.path.basename(os.path.normpath(a.rebeat or a.out or "")))  # for llm.py's call log
    if a.rebeat:
        story, changed = rebeat(a.rebeat, json.load(open(a.judge, encoding="utf-8")), a.model)
        save(story, a.rebeat)
        print("re-structured:", changed or "nothing (none escalated or limit reached)")
        return
    script = open(a.script, encoding="utf-8").read()
    if not a.character:
        try:
            import script2video
            a.character = os.path.join(os.path.dirname(script2video.DEFAULT_TARGET), "character.json")
        except Exception:
            pass
    char = load_character(a.character)
    import spell_rules
    story, meta = structure(script, char, a.model, spells_note(script) if a.spells or spell_rules.enabled(script) else "")
    # from character.json, not the model's guess (empty values do not overwrite)
    story["character"] = {**story.get("character", {}), **{k: v for k, v in char.items() if v not in ("", [], None)}}
    save(story, a.out)
    print(json.dumps(meta), "->", a.out)


if __name__ == "__main__":
    main()
