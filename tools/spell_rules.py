"""Spells (呪文): incantations in a script get a charge and a cast effect by themselves. No model is asked.

  python spell_rules.py SCRIPT.txt          prints the spells found (text, element, size)

Used by script2video.py --spells:
    plan, log = spell_rules.attach(plan, script_text, story, hand)
adds to the plan's "effects" (fx_vocab.py / fx_rules.py), per spell:
    spell_charge  from the start of the spell's sentences to the cast, in the element's color
    spell_cast    at the end of the spell's sentences
    impact        where the cast comes down, when its ball arrives (fx_rules.hits)
    shatter       with the impact, only when the spell's beat or the next one says the ground breaks (地面が割れる)
    lightning     with the cast of a thunder spell;  dust  with the cast of an earth spell
What it adds is marked "auto": "spell", so a second pass over a saved plan replaces it and never doubles it.

What counts as a spell
  - words in 《》, or in 「」 unless the line shows them on screen (字幕「…」, 「…」と表示)
  - a line that says 呪文, 唱える or 詠唱 and quotes nothing: the line itself
    (not scene headings 【…】, and not the lines before the first heading, which explain the script)
Which sentences a spell belongs to
  - a plan sentence that carries "spell": "the words" (hand-made plans), or
  - a beat of story.json whose "source" has a spell in it (structure.py copies the script words there).
Element: the keyword table below; none found -> story["spells"] (structure.py --spells asks for coined
incantations inside its one call) -> arcane. Size: words like 大 / 極 / メガ, the length and the number of "！".
"""
import json
import re
import sys

import fx_vocab

ELEMENT_WORDS = {
    "fire": ("炎", "火", "焔", "焰", "ファイア", "ファイヤ", "フレイム", "フレア", "燃", "灼", "紅蓮", "メラ"),
    "ice": ("氷", "凍", "ブリザード", "アイス", "フリーズ", "雪", "吹雪", "冷", "コールド"),
    "thunder": ("雷", "稲妻", "サンダー", "ライトニング", "ボルト", "電", "いかずち"),
    "holy": ("光", "聖", "ホーリー", "ライト", "輝", "天", "神"),
    "dark": ("闇", "影", "ダーク", "暗黒", "冥", "シャドウ", "黒"),
    "wind": ("風", "嵐", "ウィンド", "エアロ", "トルネード", "竜巻"),
    "earth": ("土", "岩", "大地", "アース", "ストーン", "石", "砂", "クエイク"),
}
LARGE_WORDS = ("究極", "極", "メガ", "ギガ", "超", "最大", "アルティメット", "滅", "爆", "大")
SMALL_WORDS = ("プチ", "ミニ", "ちょっと", "軽く", "小")
NOT_SIZE = ("大地", "小さき者")  # words that hold a size letter but are not about the size
SPELL_WORDS = ("呪文", "唱え", "詠唱")
# the script says the ground breaks: 地面が割れる, 大地が砕け散る, 床にひびが入る, 地面をえぐる
BREAKS = re.compile(r"(地面|大地|床|岩盤|足場|石畳)[^。、「」]{0,8}(割れ|砕け|砕く|裂け|ひび|えぐ|陥没|崩れ)")
SWITCH = re.compile(r"呪文(の)?(効果|エフェクト)\s*[:：]")  # a script's own on/off line, never a spell
SWITCH_ON = re.compile(r"呪文(の)?(効果|エフェクト)\s*[:：]\s*(あり|オン|on|ON|入|有効)")

QUOTE = re.compile(r"《([^》]+)》|「([^」]+)」")
# 「」 that is text for the screen (the text layer), not something said
SCREEN_BEFORE = re.compile(r"(字幕|タイトル|テロップ|キャプション|表示|(右上|左上|右下|左下|上|下|中央|真ん中)に)[^「」。]{0,10}$")
SCREEN_AFTER = re.compile(r"^[^「」。]{0,4}(と表示|を表示|と出|を出|を、[^「」。]{0,30}出|という(字幕|タイトル|テロップ))")

assert set(ELEMENT_WORDS) | {fx_vocab.DEFAULT_COLOR} == set(fx_vocab.COLORS), "fx_vocab.COLORS and the element table differ"


def element_of(text):
    """The element whose words show up most (the earliest one on a tie); None when none does."""
    hits, left = {}, text
    for el, word in sorted(((el, w) for el, ws in ELEMENT_WORDS.items() for w in ws), key=lambda x: -len(x[1])):
        n = left.count(word)
        if n:
            hits.setdefault(el, [0, len(text)])
            hits[el][0] += n
            hits[el][1] = min(hits[el][1], text.find(word))
            left = left.replace(word, " " * len(word))  # ライトニング is not ライト
    return min(hits, key=lambda el: (-hits[el][0], hits[el][1])) if hits else None


def size_of(text):
    t = text
    for w in NOT_SIZE:
        t = t.replace(w, "")
    if any(w in t for w in LARGE_WORDS):
        return "large"
    if any(w in t for w in SMALL_WORDS):
        return "small"
    points = len(re.findall(r"[!！]", text)) + (len(text) >= 12) + (len(text) >= 20)
    return "small" if points <= 1 else "medium" if points <= 3 else "large"


def classify(text, context="", chosen=None):
    """{"text", "element", "size", "known"}: known is False when no keyword named the element."""
    el = element_of(text) or element_of(context)
    picked = (chosen or {}).get(text.strip())
    return {"text": text.strip(), "element": el or (picked if picked in fx_vocab.COLORS else fx_vocab.DEFAULT_COLOR),
            "size": size_of(text), "known": el is not None}


def find(script, chosen=None):
    """The spells of a script (or of any piece of it), in order. chosen: {the words: element} for coined ones."""
    out = []
    lines = script.splitlines()
    # what stands before the first scene heading explains the script (「呪文を3つ唱えます」); nothing is said there
    first = next((n for n, line in enumerate(lines) if line.lstrip().startswith("【")), 0)
    for n, line in enumerate(lines):
        if SWITCH.search(line) or line.lstrip().startswith("【"):
            continue
        said = n >= first and any(w in line for w in SPELL_WORDS)
        quotes = [m for m in QUOTE.finditer(line) if m.group(1) or not (
            SCREEN_BEFORE.search(line[:m.start()]) or SCREEN_AFTER.search(line[m.end():]))]
        rest = QUOTE.sub("", line)
        for w in SPELL_WORDS:
            rest = rest.replace(w, "")
        for m in quotes:
            # the words around the quote name the element only when the line talks about a spell (炎の呪文「エル・フラム」)
            out.append({**classify(m.group(1) or m.group(2), rest if said else "", chosen), "line": n})
        if said and not quotes and not QUOTE.search(line):
            out.append({**classify(line.strip(), "", chosen), "line": n})
            out[-1]["element"] = element_of(rest) or out[-1]["element"]
            out[-1]["known"] = element_of(rest) is not None
    return out


def enabled(script):
    """A script may switch the option on itself: 「呪文エフェクト：あり」."""
    return bool(SWITCH_ON.search(script))


def _chosen(story):
    return {str(x.get("text", "")).strip(): x.get("element") for x in (story or {}).get("spells") or []}


def breaks(story):
    """[(first sentence, last sentence + 1)] of the beats whose script words say the ground breaks."""
    out, n = [], 0
    for sc in (story or {}).get("scenes") or []:
        for b in sc.get("beats") or []:
            a, n = n, n + len(b.get("sentences") or [])
            if BREAKS.search(b.get("source") or ""):
                out.append((a, n))
    return out


def spans(plan, story=None):
    """[(first sentence, last sentence + 1, spell)] in sentence numbers of the plan, and notes about what did not fit."""
    sents = [s for c in plan["clips"] for s in c["sentences"]]
    chosen, out, notes = _chosen(story), [], []
    i = 0
    while i < len(sents):  # hand-made plans: "spell" on the sentences
        words = sents[i].get("spell")
        if not words:
            i += 1
            continue
        j = i
        while j < len(sents) and sents[j].get("spell") == words:
            j += 1
        out.append((i, j, classify(words, "", chosen)))
        i = j
    if out or not story:
        return out, notes
    n = 0
    for sc in story.get("scenes") or []:
        for b in sc.get("beats") or []:
            a, n = n, n + len(b.get("sentences") or [])
            found = find(b.get("source") or "", chosen)
            if found:
                out.append((a, n, found[0]))
                if len(found) > 1:
                    notes.append(f"{b.get('id')}: {len(found)} spells in one beat, using the first ({found[0]['text']})")
    if n != len(sents):
        return [], [f"spells: the story has {n} sentences and the plan {len(sents)}; not from the same structuring, nothing added"]
    return out, notes


def attach(plan, script="", story=None, hand=None):
    """Adds the spell effects to plan["effects"] (replacing the ones a pass before added). Returns (plan, log lines)."""
    effects = [e for e in plan.get("effects") or [] if e.get("auto") != "spell"]
    sents = [s for c in plan["clips"] for s in c["sentences"]]
    secs = [float(s["sec"]) for s in sents]
    starts = [sum(secs[:i]) for i in range(len(secs))]
    total = sum(secs)
    found, log = spans(plan, story)
    if not found and len(effects) != len(plan.get("effects") or []):
        return plan, log + ["spells: kept the ones already in the plan (no story.json or \"spell\" to place them again)"]
    cast_sec, hit_sec = fx_vocab.SEC["spell_cast"], fx_vocab.SEC["impact"]
    broken = breaks(story)
    added = []
    for a, b, sp in found:
        t0, t1 = starts[a], starts[b - 1] + secs[b - 1]
        # the cast is at the end of the incantation; at the very end of the video it is moved in, so it and its
        # impact are seen
        cast_t = max(t0 + 0.5, min(t1, total - cast_sec - hit_sec - 0.1))
        ci = max(i for i in range(len(sents)) if starts[i] <= cast_t + 1e-6)
        mark = {"color": sp["element"], "size": sp["size"], "auto": "spell", "spell": sp["text"],
                **({"hand": hand} if hand in ("left", "right") else {})}
        cast_at = {"sentence": ci, "at": round(cast_t - starts[ci], 3)}
        effects.append({"kind": "spell_charge", "sentence": a, "at": "start", "sec": round(cast_t - t0, 3), **mark})
        effects.append({"kind": "spell_cast", **cast_at, **mark})
        extra = {"thunder": "lightning", "earth": "dust"}.get(sp["element"])
        if extra:
            effects.append({"kind": extra, **cast_at, "auto": "spell"})
        # where the ball comes down: the impact, and the ground breaking when the beat or the next one says so
        hit_t = min(cast_t + cast_sec, total - 0.1)
        hi = max(i for i in range(len(sents)) if starts[i] <= hit_t + 1e-6)
        hit_at = {"sentence": hi, "at": round(hit_t - starts[hi], 3)}
        effects.append({"kind": "impact", **hit_at, **{k: mark[k] for k in ("color", "size", "auto", "spell")}})
        brk = any(x < b and y > a or x == b for x, y in broken)  # the spell's beat, or the beat right after it
        if brk:
            effects.append({"kind": "shatter", **hit_at, "size": sp["size"], "auto": "spell", "spell": sp["text"]})
        added.append(hit_t)
        log.append(f"spell 「{sp['text']}」 {sp['element']}/{sp['size']}{'' if sp['known'] else ' (no keyword)'}: "
                   f"charge {t0:g}-{cast_t:g}s, cast {cast_t:g}s{' + ' + extra if extra else ''}, "
                   f"impact {hit_t:g}s{' + shatter' if brk else ''}")
    # an impact / shatter the structuring put by hand at the same moment would come down twice
    def when(e):
        i = int(e.get("sentence", 0))
        return starts[i] + (secs[i] if e.get("at") == "end" else 0.0 if e.get("at") in (None, "start") else float(e["at"])) \
            if 0 <= i < len(starts) else -99.0
    dropped = [e for e in effects if e.get("kind") in ("impact", "shatter") and e.get("auto") != "spell"
               and any(abs(when(e) - t) <= (1.0 if e["kind"] == "impact" else 2.5) for t in added)]
    if dropped:
        effects = [e for e in effects if not any(e is d for d in dropped)]
        log.append(f"spells: left out {len(dropped)} impact/shatter of the structuring at the same moment as a spell's")
    in_script = find(script, _chosen(story)) if script else []
    if len(in_script) > len(found):
        log.append(f"spells: {len(in_script)} in the script, {len(found)} placed (a spell needs a beat whose source "
                   f"quotes it, or \"spell\" on its sentences)")
    plan["effects"] = effects
    return plan, log


if __name__ == "__main__":
    for sp in find(open(sys.argv[1], encoding="utf-8").read()):
        print(json.dumps(sp, ensure_ascii=False))
