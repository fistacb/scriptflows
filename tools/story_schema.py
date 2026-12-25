"""Structured script (story.json): scenes -> beats, each with an intent and pass conditions.

The upper model (structuring) fills this schema once. Later stages read intent / must_read_as
but never write them (their output schemas have no such fields). See README.md.

Shared by structure.py, judge.py and script2video.py (system Python, no numpy needed here).
"""
import hashlib
import json

try:
    import shot_vocab  # tools\shot_vocab.py
    import scenery_vocab  # the scenery layer (情景): light, grade, air
    SHOTS, ANGLES, HEIGHTS = list(shot_vocab.SHOTS), list(shot_vocab.ANGLES), list(shot_vocab.HEIGHTS)
    SCENERY = scenery_vocab.CHANNELS  # channel -> {word: Japanese meaning}
    SCENERY_DEFAULT = scenery_vocab.DEFAULT
except ImportError:  # cloud copy
    SHOTS = ["follow", "wide", "medium", "closeup", "pan", "dolly_in"]
    ANGLES = ["front", "front_left", "front_right", "back"]
    HEIGHTS = ["eye", "low", "high"]
    SCENERY = {"light": dict.fromkeys(["keep", "day", "dusk", "night", "dramatic"], ""),
               "grade": dict.fromkeys(["normal", "warm", "cool", "sea", "sepia", "mono"], ""),
               "air": dict.fromkeys(["clear", "mist", "fog", "water"], "")}
    SCENERY_DEFAULT = {"light": "keep", "grade": "normal", "air": "clear"}
LIGHTS = list(SCENERY["light"])
try:
    import style_vocab  # the look of the whole video (画風): not chosen by the LLM, read from the script's line
    STYLES = list(style_vocab.STYLES)
except ImportError:  # cloud copy
    STYLES = ["normal", "anime"]
try:
    import edit_vocab  # the edit layer (編集): fades, freeze, slow
    EDITS, EDIT_SPANS = edit_vocab.EDITS, edit_vocab.SPANS
except ImportError:  # cloud copy
    EDITS, EDIT_SPANS = dict.fromkeys(["fade_in", "fade_out", "dip", "freeze", "slow", "fast"], ""), ("slow", "fast")

try:
    import cast_vocab  # cast states (キャストの材質の状態)
    import fx_vocab  # effects (効果)
    import text_vocab  # text over the video (文字)
    STATES, EFFECTS, TEXTS = cast_vocab.STATES, fx_vocab.EFFECTS, text_vocab.TEXTS
    GRIPS = cast_vocab.GRIPS  # how the held item is gripped (持ち方)
    MOVES = cast_vocab.MOVES  # moves computed on the rig (動き方)
    TEXT_OPTIONS = text_vocab.OPTIONS  # font / effect / pos -> {word: Japanese meaning}
    FX_OPTIONS = fx_vocab.OPTIONS  # color / size of the spell words -> {word: Japanese meaning}
    FX_THEMES = fx_vocab.THEMES  # how a transform swaps the forms
except ImportError:  # cloud copy
    STATES = dict.fromkeys(["normal", "stone", "plamo", "ghost", "glow"], "")
    GRIPS = dict.fromkeys(["one_hand", "two_hands"], "")
    MOVES = dict.fromkeys(["none", "swim"], "")
    EFFECTS = dict.fromkeys(["unstone", "petrify", "lightning", "flash", "sparkle", "bubbles", "dust", "spell_charge",
                             "spell_cast", "impact", "shatter", "transform"], "")
    FX_THEMES = dict.fromkeys(["flash", "dissolve", "morph"], "")
    FX_OPTIONS = {"color": dict.fromkeys(["fire", "ice", "thunder", "holy", "dark", "wind", "earth", "arcane"], ""),
                  "size": dict.fromkeys(["small", "medium", "large"], "")}
    TEXTS = dict.fromkeys(["caption", "title", "place", "lyric"], "")
    TEXT_OPTIONS = {"font": dict.fromkeys(["gothic", "mincho", "kyokasho", "thin", "dela", "mochiy", "zenmaru", "yusei",
                                           "rocknroll"], ""),
                    "effect": dict.fromkeys(["fade", "cut", "slide_up", "typewriter", "shake"], ""),
                    "pos": dict.fromkeys(["default", "top", "center", "bottom", "top_left", "top_right", "bottom_left",
                                          "bottom_right", "right", "left"], ""),
                    "motion": dict.fromkeys(["pop", "drop", "rise", "spin", "type", "wipe", "zoom", "wave"], ""),
                    "look": dict.fromkeys(["white", "candy", "neon", "sunset", "ink"], "")}

try:
    import stage_vocab  # the stage (舞台): the place of a scene and its props
    SETS, PROPS, WHERE, SHOW = stage_vocab.SETS, stage_vocab.PROPS, stage_vocab.WHERE, stage_vocab.SHOW
except ImportError:  # cloud copy
    SETS = dict.fromkeys(["keep", "cave", "field", "forest", "room", "seabed", "empty"], "")
    PROPS = dict.fromkeys(["door", "chest", "brazier", "crystal", "pillar", "rock"], "")
    WHERE = dict.fromkeys(["front", "front_left", "front_right", "left", "right", "behind"], "")
    SHOW = dict.fromkeys(["auto", "stay"], "")

try:
    import sound_vocab  # the sound layer (音): music under a scene, sounds at a moment
    BGM = {k: v[0] for k, v in sound_vocab.BGM.items()}
    SE = {k: v[0] for k, v in sound_vocab.SE.items()}
    SE_SPAN = {k: v[2] for k, v in sound_vocab.SE.items()}
    VOLUMES = {k: v[0] for k, v in sound_vocab.VOLUMES.items()}
    BGM_FADE = sound_vocab.BGM_FADE
except ImportError:  # cloud copy
    BGM = dict.fromkeys(["none", "cave_glass", "cave_glow", "cave_mystery", "shine", "gen1", "gen2", "gen3"], "")
    SE = dict.fromkeys(["walk", "walk_gravel", "run", "jump", "land", "fire", "cave_drip", "stone_break", "rock_crack",
                        "thunder", "heal", "shine", "kira", "ghost", "switch", "title"], "")
    SE_SPAN = {**dict.fromkeys(SE, "once"), **dict.fromkeys(["walk", "walk_gravel", "run"], "sentence"),
               **dict.fromkeys(["fire", "cave_drip"], "scene")}
    VOLUMES = dict.fromkeys(["soft", "normal", "loud"], "")
    BGM_FADE = 1.5

EMOTIONS = ["neutral", "happy", "excited", "calm", "sad", "tired", "nervous", "scared", "angry", "surprised",
            "proud", "curious"]
GAZE = ["forward", "camera", "target", "down", "up", "around"]

# Machine checks the structuring model may attach to a beat. Numbers come from DEFAULTS
# (measured on this PC 2026-10-10, see README "しきい値の根拠") unless the beat gives its own.
# Each check is evaluated on the time range of the beat's sentences.
CHECKS = {
    "nod": "頭が縦に動く（首振りの往復回数と振れ幅）。胴は立ったまま",
    "head_shake": "頭が横に動く（左右の往復）",
    "bow": "胴が前に倒れる（お辞儀）",
    "upright": "胴が立ったまま（お辞儀に見えない）",
    "hand_up_left": "左手が肩より上に上がる時間がある",
    "hand_up_right": "右手が肩より上に上がる時間がある",
    "wave_left": "上げた左手が左右に往復する（手を振る）",
    "wave_right": "上げた右手が左右に往復する（手を振る）",
    "travel": "腰が水平に移動する（歩く、走る）",
    "still": "ほとんど移動しない",
    "airborne": "両足が地面を離れる（ジャンプ）",
    "tmr": "文と動きのTMR類似度が、取り違えやすい文（vs）より高い",
}
DEFAULTS = {
    "nod": {"min_amp_deg": 6.0, "min_count": 2},
    "head_shake": {"min_amp_deg": 5.0, "min_count": 2},
    "bow": {"min_deg": 25.0},
    "upright": {"max_deg": 15.0},
    "hand_up_left": {"min_sec": 0.5},
    "hand_up_right": {"min_sec": 0.5},
    # 仮 (2026-10-10): not yet measured on real waves; one back-and-forth of the raised wrist, 8 cm each way
    "wave_left": {"min_amp_m": 0.08, "min_count": 1},
    "wave_right": {"min_amp_m": 0.08, "min_count": 1},
    "travel": {"min_m": 0.5},
    "still": {"max_m": 0.3},
    "airborne": {"min_frames": 10},
    "tmr": {"margin": 0.05, "min_sim": 0.2},
}
# Texts that are easy to confuse; the structuring model may give its own "vs".
TMR_CONTRAST = {
    "nod": ["A person bows."],
    "bow": ["A person nods."],
    "head_shake": ["A person nods."],
}

_check_item = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": list(CHECKS)},
        "text": {"type": "string", "description": "tmr only: what the motion should match, e.g. 'A person nods.'"},
        "vs": {"type": "array", "items": {"type": "string"},
               "description": "tmr only: texts the motion must NOT match better, e.g. ['A person bows.']"},
        "on": {"type": "integer", "description": "measure on this sentence of the beat only (0-based); "
                                                 "omit to measure the whole beat"},
        "max_deg": {"type": "number", "description": "bow only: the deepest the bow may be, for a light bow (35)"},
        "min_deg": {"type": "number", "description": "bow only: the shallowest it may be, for a deep bow (45)"},
    },
    "required": ["kind"],
}

# 「いつ」: the same form in every layer (演出の層/README.md). "at" is "start", "end" or seconds into the sentence.
WHEN = {
    "type": "object",
    "properties": {
        "beat": {"type": "string", "description": "beat id, e.g. s1b3"},
        "sentence": {"type": "integer", "description": "which sentence of the beat (0-based)"},
        "at": {"anyOf": [{"type": "string", "enum": ["start", "end"]},
                         {"type": "number", "description": "seconds after the sentence starts"}]},
    },
    "required": ["beat", "sentence", "at"],
}
_words = {ch: {"type": "string", "enum": list(words)} for ch, words in SCENERY.items()}
# 情景: the state a scene stays in, and its changes during the scene. Rules: scenery_rules.py.
SCENERY_SCHEMA = {
    "type": "object",
    "properties": {
        **_words,
        "change": {
            "type": "array",
            "description": "only when the scenery changes during the scene; give only the words that change",
            "items": {"type": "object",
                      "properties": {"at": WHEN, "sec": {"type": "number", "description": "seconds the change takes; 0 = a cut"},
                                     **_words},
                      "required": ["at", "sec"]},
        },
    },
    "required": [*SCENERY, "change"],
}

# 編集: how pictures join (fades) and how time runs (freeze, slow). Rules: edit_time.py, edit_rules.py.
EDIT_SCHEMA = {
    "type": "array",
    "description": "[] unless the script asks for a fade, a freeze or slow motion",
    "items": {"type": "object",
              "properties": {"kind": {"type": "string", "enum": list(EDITS)},
                             "at": WHEN,
                             "to": {**WHEN, "description": "slow / fast only: where the span ends"},
                             "sec": {"type": "number", "description": "fades and freeze: how long"}},
              "required": ["kind", "at"]},
}

# 舞台: where the scene is and what stands in it. Rules: stage_rules.py.
STAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "set": {"type": "string", "enum": list(SETS)},
        "props": {
            "type": "array",
            "items": {"type": "object",
                      "properties": {"kind": {"type": "string", "enum": list(PROPS)},
                                     "at": {**WHEN, "description": "it stands where the character is at this moment"},
                                     "where": {"type": "string", "enum": list(WHERE),
                                               "description": "on which side of the character, as it faces then"},
                                     "use": {**WHEN, "description": "only when it is used: the moment it starts to change"},
                                     "show": {"type": "string", "enum": list(SHOW),
                                              "description": "what the camera does while it changes; leave out for auto"}},
                      "required": ["kind", "at", "where"]},
        },
    },
    "required": ["set", "props"],
}
# 効果: things that happen at one moment. Rules: fx_rules.py.
EFFECTS_SCHEMA = {
    "type": "array",
    "description": "[] unless the script has such a moment",
    "items": {"type": "object",
              "properties": {"kind": {"type": "string", "enum": list(EFFECTS)}, "at": WHEN,
                             "sec": {"type": "number", "description": "how long it lasts; omit for the word's own length"},
                             **{k: {"type": "string", "enum": list(words), "description": "spell_charge / spell_cast / impact only (shatter: size only)"}
                                for k, words in FX_OPTIONS.items()},
                             "into": {"type": "string", "minLength": 1,
                                      "description": "transform only: the after form's name, as the script gives it"},
                             "theme": {"type": "string", "enum": list(FX_THEMES),
                                       "description": "transform only: how the forms swap"}},
              "required": ["kind", "at"]},
}
# 呪文: only filled by structure.py --spells, for incantations whose words name no element (spell_rules.py)
SPELLS_SCHEMA = {
    "type": "array",
    "description": "leave out unless the instructions list incantations to give an element to",
    "items": {"type": "object",
              "properties": {"text": {"type": "string", "description": "the incantation, copied exactly"},
                             "element": {"type": "string", "enum": list(FX_OPTIONS["color"])}},
              "required": ["text", "element"]},
}
# 文字: words laid over the video. Rules: text_overlay.py.
TEXT_SCHEMA = {
    "type": "array",
    "description": "[] unless the script asks for words on screen",
    "items": {"type": "object",
              "properties": {"kind": {"type": "string", "enum": list(TEXTS)},
                             "text": {"type": "string", "minLength": 1, "description": "the words, as they appear"},
                             "at": WHEN, "sec": {"type": "number", "description": "how long they stay"},
                             **{k: {"type": "string", "enum": list(words),
                                    "description": "only when the script asks for it"} for k, words in TEXT_OPTIONS.items()}},
              "required": ["kind", "text", "at", "sec"]},
}
# 口: lines the character speaks, for the mouth of a character with face shape keys. Rules: mouth_rules.py (the
# timing, from the reading) and face_rules.py (the keys, inside Blender). There is no voice yet.
SPEECH_SCHEMA = {
    "type": "array",
    "description": "[] unless the script says the character speaks a line (しゃべる, 言う, 話す)",
    "items": {"type": "object",
              "properties": {"text": {"type": "string", "minLength": 1, "description": "the line as written"},
                             "kana": {"type": "string", "minLength": 1,
                                      "description": "how the line is read aloud, in hiragana only (particles as "
                                                     "written: は, へ, を), keeping 、 and 。 where the speaker pauses"},
                             "at": WHEN},
              "required": ["text", "kana", "at"]},
}

# 音: the music under a scene and the sounds at a moment. Rules: sound_mix.py (ffmpeg, after the join).
_volume = {"type": "string", "enum": list(VOLUMES), "description": "only when the script asks for quiet or loud"}
SOUND_SCHEMA = {
    "type": "object",
    "properties": {
        "bgm": {"type": "string", "enum": list(BGM), "description": "none unless the script asks for music"},
        "volume": {**_volume, "description": "of the music; only when the script asks for quiet or loud"},
        "fade": {"type": "number", "description": "seconds the music takes to come in or to cross from the scene "
                                                  "before; only when the script says (0 = at once)"},
        "change": {
            "type": "array",
            "description": "only when the music changes during the scene; give only what changes",
            "items": {"type": "object",
                      "properties": {"at": WHEN, "bgm": {"type": "string", "enum": list(BGM)}, "volume": _volume,
                                     "sec": {"type": "number", "description": "seconds the change takes"}},
                      "required": ["at"]},
        },
        "se": {
            "type": "array",
            "description": "[] unless the script asks for a sound",
            "items": {"type": "object",
                      "properties": {"kind": {"type": "string", "enum": list(SE)}, "at": WHEN, "volume": _volume,
                                     "sec": {"type": "number", "description": "how long it sounds; omit for the word's own length"}},
                      "required": ["kind", "at"]},
        },
        "auto": {"type": "boolean", "description": "true only when the script asks for automatic sound effects in this scene"},
    },
    "required": ["bgm", "se"],
}

STORY_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "character": {
            "type": "object",
            "properties": {
                "item_hand": {"type": "string", "enum": ["right", "left", "none"]},
                "notes": {"type": "string"},
            },
            "required": ["item_hand"],
        },
        "spells": SPELLS_SCHEMA,
        "scenes": {
            "type": "array", "minItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "summary": {"type": "string", "description": "Japanese, one line"},
                    "stage": STAGE_SCHEMA,
                    "scenery": SCENERY_SCHEMA,
                    "edit": EDIT_SCHEMA,
                    "effects": EFFECTS_SCHEMA,
                    "text": TEXT_SCHEMA,
                    "sound": SOUND_SCHEMA,
                    "speech": SPEECH_SCHEMA,
                    "beats": {
                        "type": "array", "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string", "description": "e.g. s1b3"},
                                "source": {"type": "string", "description": "the script words this beat comes from"},
                                "intent": {"type": "string", "minLength": 1,
                                           "description": "Japanese, 1-2 sentences: what the viewer must understand"},
                                "must_read_as": {"type": "array", "minItems": 1,
                                                 "items": {"type": "string", "minLength": 1},
                                                 "description": "Japanese yes/no conditions a viewer checks on still frames"},
                                "emotion": {"type": "string", "enum": EMOTIONS},
                                "gaze": {"type": "string", "enum": GAZE},
                                "gaze_target": {"type": "string"},
                                "state": {"type": "string", "enum": list(STATES),
                                          "description": "what the character is made of during this beat"},
                                "grip": {"type": "string", "enum": list(GRIPS),
                                         "description": "how the held item is gripped during this beat"},
                                "move": {"type": "string", "enum": list(MOVES),
                                         "description": "a computed way of moving during this beat"},
                                "shot": {"type": "string", "enum": SHOTS},
                                "angle": {"type": "string", "enum": ANGLES},
                                "height": {"type": "string", "enum": HEIGHTS},
                                "sentences": {
                                    "type": "array", "minItems": 1,
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "text": {"type": "string"},
                                            "sec": {"type": "number"},
                                            "new_sentence": {"type": "boolean"},
                                        },
                                        "required": ["text", "sec"],
                                    },
                                },
                                "checks": {"type": "array", "items": _check_item},
                            },
                            "required": ["id", "source", "intent", "must_read_as", "emotion", "gaze", "state", "grip", "move", "shot",
                                         "angle", "height", "sentences", "checks"],
                        },
                    },
                },
                "required": ["id", "summary", "stage", "scenery", "edit", "effects", "text", "sound", "speech", "beats"],
            },
        },
    },
    "required": ["title", "character", "scenes"],
}


def intent_hash(beat):
    """Hash of what later stages must not change. Logged per run and compared on every fix round."""
    body = json.dumps({"intent": beat["intent"], "must_read_as": beat["must_read_as"]}, ensure_ascii=False,
                      sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def scenery_of(scene):
    """A scene's scenery with every channel filled in. A story.json from before 2026-10-11 has "light" only."""
    sn = scene.get("scenery") or {"light": scene.get("light")}
    out = {ch: sn.get(ch) if sn.get(ch) in words else SCENERY_DEFAULT[ch] for ch, words in SCENERY.items()}
    out["change"] = list(sn.get("change") or [])
    return out


def validate(story):
    """Problems that force a redo of the structuring step (empty intent etc.)."""
    problems, seen = [], set()
    if story.get("style") is not None and story["style"] not in STYLES:
        problems.append(f"unknown style {story['style']} (画風: {', '.join(STYLES)})")
    for sc in story.get("scenes", []):
        n_sent ={b.get("id"): len(b.get("sentences") or []) for b in sc.get("beats", [])}
        for c in (sc.get("scenery") or {}).get("change") or []:
            at = c.get("at") or {}
            if at.get("beat") not in n_sent:
                problems.append(f"{sc.get('id', '?')}: scenery change at beat {at.get('beat')}, which is not in this scene")
            elif not 0 <= int(at.get("sentence", 0)) < n_sent[at["beat"]]:
                problems.append(f"{sc.get('id', '?')}: scenery change at sentence {at.get('sentence')} of {at['beat']}, "
                                f"which has {n_sent[at['beat']]} sentence(s)")
            if not any(c.get(ch) in words for ch, words in SCENERY.items()):
                problems.append(f"{sc.get('id', '?')}: scenery change at {at.get('beat')} changes nothing")
        for e in sc.get("edit") or []:
            kind = e.get("kind")
            if kind not in EDITS:
                problems.append(f"{sc.get('id', '?')}: unknown edit {kind}")
            for at in [e.get("at") or {}] + ([e.get("to") or {}] if kind in EDIT_SPANS else []):
                if at.get("beat") not in n_sent:
                    problems.append(f"{sc.get('id', '?')}: edit {kind} at beat {at.get('beat')}, which is not in this scene")
                elif not 0 <= int(at.get("sentence", 0)) < n_sent[at["beat"]]:
                    problems.append(f"{sc.get('id', '?')}: edit {kind} at sentence {at.get('sentence')} of {at['beat']}, "
                                    f"which has {n_sent[at['beat']]} sentence(s)")
            if kind == "freeze" and not float(e.get("sec") or 0) > 0:
                problems.append(f"{sc.get('id', '?')}: edit freeze needs sec")
        stage = sc.get("stage") or {}
        if stage.get("set", "keep") not in SETS:
            problems.append(f"{sc.get('id', '?')}: unknown stage set {stage.get('set')}")
        for e in stage.get("props") or []:
            if e.get("kind") not in PROPS:
                problems.append(f"{sc.get('id', '?')}: unknown prop {e.get('kind')}")
            for at in [e.get("at") or {}] + ([e["use"]] if e.get("use") else []):
                if at.get("beat") not in n_sent or not 0 <= int(at.get("sentence", 0)) < n_sent[at["beat"]]:
                    problems.append(f"{sc.get('id', '?')}: prop {e.get('kind')} at {at.get('beat')} sentence "
                                    f"{at.get('sentence')}, which is not in this scene")
        for layer, words in (("effects", EFFECTS), ("text", TEXTS)):
            for e in sc.get(layer) or []:
                at = e.get("at") or {}
                if e.get("kind") not in words:
                    problems.append(f"{sc.get('id', '?')}: unknown {layer} kind {e.get('kind')}")
                if e.get("kind") == "transform" and not e.get("into"):
                    problems.append(f"{sc.get('id', '?')}: transform needs into (the after form)")
                if e.get("theme") and e.get("theme") not in FX_THEMES:
                    problems.append(f"{sc.get('id', '?')}: unknown transform theme {e.get('theme')}")
                if at.get("beat") not in n_sent:
                    problems.append(f"{sc.get('id', '?')}: {layer} {e.get('kind')} at beat {at.get('beat')}, which is not in this scene")
                elif not 0 <= int(at.get("sentence", 0)) < n_sent[at["beat"]]:
                    problems.append(f"{sc.get('id', '?')}: {layer} {e.get('kind')} at sentence {at.get('sentence')} of "
                                    f"{at['beat']}, which has {n_sent[at['beat']]} sentence(s)")
                if layer == "text" and not str(e.get("text", "")).strip():
                    problems.append(f"{sc.get('id', '?')}: text {e.get('kind')} has no words")
        for e in sc.get("speech") or []:
            at = e.get("at") or {}
            if not str(e.get("kana") or e.get("text") or "").strip():
                problems.append(f"{sc.get('id', '?')}: a spoken line has no words")
            if at.get("beat") not in n_sent or not 0 <= int(at.get("sentence", 0)) < n_sent[at["beat"]]:
                problems.append(f"{sc.get('id', '?')}: spoken line at {at.get('beat')} sentence {at.get('sentence')}, "
                                f"which is not in this scene")
        snd = sc.get("sound") or {}  # a story.json from before the sound layer has none
        if snd.get("bgm", "none") not in BGM:
            problems.append(f"{sc.get('id', '?')}: unknown bgm {snd.get('bgm')}")
        for e in [{"kind": None, **c} for c in snd.get("change") or []] + list(snd.get("se") or []):
            what = f"sound {e['kind']}" if e.get("kind") else "bgm change"
            at = e.get("at") or {}
            if e.get("kind") is not None and e["kind"] not in SE:
                problems.append(f"{sc.get('id', '?')}: unknown sound {e['kind']}")
            if e.get("kind") is None and e.get("bgm", "none") not in BGM:
                problems.append(f"{sc.get('id', '?')}: bgm change to unknown bgm {e.get('bgm')}")
            if e.get("volume", "normal") not in VOLUMES:
                problems.append(f"{sc.get('id', '?')}: {what} has unknown volume {e.get('volume')}")
            if at.get("beat") not in n_sent or not 0 <= int(at.get("sentence", 0)) < n_sent[at["beat"]]:
                problems.append(f"{sc.get('id', '?')}: {what} at {at.get('beat')} sentence {at.get('sentence')}, "
                                f"which is not in this scene")
        for b in sc.get("beats", []):
            bid = b.get("id", "?")
            if bid in seen:
                problems.append(f"{bid}: duplicate beat id")
            seen.add(bid)
            if not str(b.get("intent", "")).strip():
                problems.append(f"{bid}: intent is empty")
            if not [m for m in b.get("must_read_as", []) if str(m).strip()]:
                problems.append(f"{bid}: must_read_as is empty")
            if not b.get("sentences"):
                problems.append(f"{bid}: no sentences")
            for c in b.get("checks", []):
                if c.get("kind") not in CHECKS:
                    problems.append(f"{bid}: unknown check {c.get('kind')}")
    return problems


def beats(story):
    for sc in story["scenes"]:
        for b in sc["beats"]:
            yield sc, b


def to_plan(story):
    """story.json -> the plan format script2video.py reads (clips -> sentences with shot words),
    plus the sentence range of every beat so judge.py can cut the motion per beat.
    The scenery of all scenes becomes one timeline on the plan: the first scene's words, then changes whose
    "when" is a sentence number of the plan (a later scene starts with a cut to its own words).
    The edits of all scenes become one list on the plan, with the same kind of "when"."""
    sents, ranges = [], {}
    for sc, b in beats(story):
        start = len(sents)
        cam = {"shot": b["shot"], "angle": b["angle"], "height": b["height"]}
        if b.get("state") in STATES and b["state"] != "normal":
            cam["state"] = b["state"]  # the cast state goes with the beat's sentences
        if b.get("grip") == "two_hands":
            cam["grip"] = "two_hands"  # so does the grip (retarget_kimodo.py)
        if b.get("move") in MOVES and b["move"] != "none":
            cam["move"] = b["move"]  # and the computed move (retarget_kimodo.py --swim)
        for s in b["sentences"]:
            sents.append({"text": s["text"], "sec": float(s["sec"]), **cam})
        ranges[b["id"]] = [start, len(sents)]
    scenery = None
    for sc in story["scenes"]:
        sn = scenery_of(sc)
        words = {ch: sn[ch] for ch in SCENERY}
        if scenery is None:
            scenery = {**words, "change": []}
        elif sc["beats"]:
            scenery["change"].append({"sentence": ranges[sc["beats"][0]["id"]][0], "at": "start", "sec": 0.0, **words})
        for c in sn["change"]:
            at = c.get("at") or {}
            if at.get("beat") not in ranges:
                continue  # validate() reports it
            a, b_ = ranges[at["beat"]]
            scenery["change"].append({"sentence": min(b_ - 1, a + max(0, int(at.get("sentence", 0)))),
                                      "at": at.get("at", "start"), "sec": float(c.get("sec", 0)),
                                      **{ch: c[ch] for ch, ws in SCENERY.items() if c.get(ch) in ws}})
    def when(at):
        a, b_ = ranges[at["beat"]]
        return min(b_ - 1, a + max(0, int(at.get("sentence", 0)))), at.get("at", "start")

    edit = []
    for sc in story["scenes"]:
        for e in sc.get("edit") or []:
            ats = [e.get("at") or {}] + ([e.get("to") or {}] if e.get("kind") in EDIT_SPANS else [])
            if e.get("kind") not in EDITS or any(at.get("beat") not in ranges for at in ats):
                continue  # validate() reports it
            n = {"kind": e["kind"]}
            n["sentence"], n["at"] = when(ats[0])
            if len(ats) == 2:
                n["to_sentence"], n["to_at"] = when(ats[1])
            if "sec" in e:
                n["sec"] = float(e["sec"])
            edit.append(n)
    moments = {"effects": [], "text": []}
    for sc in story["scenes"]:
        for layer, words in (("effects", EFFECTS), ("text", TEXTS)):
            for e in sc.get(layer) or []:
                at = e.get("at") or {}
                if e.get("kind") not in words or at.get("beat") not in ranges:
                    continue  # validate() reports it
                n = {"kind": e["kind"], **({"text": e["text"]} if layer == "text" else {})}
                if layer == "text":  # font / effect / pos, only when they differ from the kind's own
                    n.update({k: e[k] for k, words in TEXT_OPTIONS.items() if e.get(k) in words})
                else:  # color / size of a spell word
                    n.update({k: e[k] for k, words in FX_OPTIONS.items() if e.get(k) in words})
                    if e["kind"] == "transform":  # the after form and how it swaps
                        n.update({k: e[k] for k in ("into", "theme") if e.get(k)})
                n["sentence"], n["at"] = when(at)
                if "sec" in e:
                    n["sec"] = float(e["sec"])
                moments[layer].append(n)
    # the stage: one set per scene from its first sentence on; a prop shows during its scene
    stage = {"sets": [], "props": []}
    for sc in story["scenes"]:
        if not sc["beats"]:
            continue
        a, b_ = ranges[sc["beats"][0]["id"]][0], ranges[sc["beats"][-1]["id"]][1]
        st = sc.get("stage") or {}
        stage["sets"].append({"sentence": a, "set": st.get("set") if st.get("set") in SETS else "keep"})
        for e in st.get("props") or []:
            ats = [e.get("at") or {}] + ([e["use"]] if e.get("use") else [])
            if e.get("kind") not in PROPS or any(at.get("beat") not in ranges for at in ats):
                continue  # validate() reports it
            n = {"kind": e["kind"], "where": e.get("where") if e.get("where") in WHERE else "front",
                 "from_sentence": a, "to_sentence": b_ - 1}
            n["sentence"], n["at"] = when(ats[0])
            if len(ats) == 2:
                n["use_sentence"], n["use_at"] = when(ats[1])
            if e.get("show") in SHOW and e["show"] != "auto":
                n["show"] = e["show"]
            stage["props"].append(n)
    # the sound: one music entry per scene from its first sentence on (the same word as before = it goes on), its
    # changes, and the scene's sounds. A sound that lasts a span ends with its sentence or with the scene.
    # "auto" is the sentence ranges of the scenes that ask for automatic sounds.
    sound = {"bgm": [], "se": [], "auto": []}
    for sc in story["scenes"]:
        if not sc["beats"]:
            continue
        a, b_ = ranges[sc["beats"][0]["id"]][0], ranges[sc["beats"][-1]["id"]][1]
        snd = sc.get("sound") or {}
        cur = {"track": snd.get("bgm") if snd.get("bgm") in BGM else "none",
               "volume": snd.get("volume") if snd.get("volume") in VOLUMES else "normal"}
        sound["bgm"].append({"sentence": a, "at": "start", **cur, "sec": float(snd.get("fade", BGM_FADE))})
        for c in snd.get("change") or []:
            if (c.get("at") or {}).get("beat") not in ranges:
                continue  # validate() reports it
            cur = {"track": c["bgm"] if c.get("bgm") in BGM else cur["track"],
                   "volume": c["volume"] if c.get("volume") in VOLUMES else cur["volume"]}
            n = {**cur, "sec": float(c.get("sec", BGM_FADE))}
            n["sentence"], n["at"] = when(c["at"])
            sound["bgm"].append(n)
        for e in snd.get("se") or []:
            if e.get("kind") not in SE or (e.get("at") or {}).get("beat") not in ranges:
                continue  # validate() reports it
            n = {"kind": e["kind"]}
            n["sentence"], n["at"] = when(e["at"])
            if e.get("volume") in VOLUMES and e["volume"] != "normal":
                n["volume"] = e["volume"]
            if e.get("sec"):
                n["sec"] = float(e["sec"])
            elif SE_SPAN[e["kind"]] != "once":
                n["to_sentence"] = n["sentence"] if SE_SPAN[e["kind"]] == "sentence" else b_ - 1
            sound["se"].append(n)
        if snd.get("auto"):
            sound["auto"].append([a, b_])
    speech = []  # spoken lines, for the mouth
    for sc in story["scenes"]:
        for e in sc.get("speech") or []:
            if (e.get("at") or {}).get("beat") not in ranges:
                continue  # validate() reports it
            n = {"text": e.get("text") or e.get("kana"), "kana": e.get("kana") or e.get("text")}
            n["sentence"], n["at"] = when(e["at"])
            speech.append(n)
    plan = {"clips": [{"sentences": sents}], "scenery": scenery or {**SCENERY_DEFAULT, "change": []}, "edit": edit,
            **moments, "stage": stage, "sound": sound, "speech": speech}
    if story.get("style") in STYLES:  # the look of the whole video, only when the story says one
        plan["style"] = story["style"]
    return plan, ranges


def check_params(check):
    """Defaults merged with the beat's own values."""
    p = dict(DEFAULTS.get(check["kind"], {}))
    p.update({k: v for k, v in check.items() if k != "kind"})
    return p
