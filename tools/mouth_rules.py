"""Mouth and blink timing (口とまばたき) for characters with face shape keys (system Python, no Blender).

    mouth_rules.from_text(kana, start)          -> [{"start", "end", "shape"}]   one spoken line, from its reading
    mouth_rules.blinks(length, seed, still)     -> [seconds]                      when the eyes close
The shapes are "a", "i", "u", "e", "o", "closed"; face_rules.py turns them into keys of the character's own shape
keys (character.json "shape_keys"). Between lines the mouth is at rest (no shape: the face as it was modelled).

Without a voice, a line's mouth comes from its reading: one mora after another at a fixed pace (from_text).
With a voice (character.json "voice": VOICEVOX speaks the line, voicevox.py), the same list comes from the audio
query, which gives every mora's vowel and length (from_query). Nothing after this file differs between the two.
"""
import random
import unicodedata

MORA_SEC = 0.14   # about 7 morae a second, a calm speaking pace
PAUSE_SEC = {"、": 0.25, "，": 0.25, ",": 0.25, "。": 0.4, "．": 0.4, "！": 0.4, "？": 0.4, "!": 0.4, "?": 0.4,
             "…": 0.3, "　": 0.15, " ": 0.15}
LIP_SHARE = 0.35  # ま・ば・ぱ行: the lips are closed for this share of the mora first
BLINK_EVERY = (3.0, 5.0)  # seconds between blinks, drawn evenly from this range
BLINK_FIRST = (1.0, 2.5)  # the first one

_ROWS = {"a": "あかさたなはまやらわがざだばぱぁゃゎ", "i": "いきしちにひみりぎじぢびぴぃゐ", "u": "うくすつぬふむゆるぐずづぶぷぅゅゔ",
         "e": "えけせてねへめれげぜでべぺぇゑ", "o": "おこそとのほもよろをごぞどぼぽぉょ"}
VOWEL = {c: v for v, cs in _ROWS.items() for c in cs}
SMALL = "ぁぃぅぇぉゃゅょゎ"  # they change the vowel of the mora before them (きゃ = a)
LIPS = "まみむめもばびぶべぼぱぴぷぺぽ"


def hiragana(text):
    """Katakana and half-width kana to hiragana; everything else as it is."""
    out = []
    for c in unicodedata.normalize("NFKC", text):
        out.append(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c)
    return "".join(out)


def morae(kana):
    """[(shape, lips closed first, seconds)] for a reading. A letter that is neither kana nor a pause (a kanji left
    in the reading) counts as one mora with the mouth open ("a"), so the line keeps its length."""
    out = []
    for c in hiragana(kana):
        if c in PAUSE_SEC:
            out.append(("closed", False, PAUSE_SEC[c]))
        elif c in "んっ":
            out.append(("closed", False, MORA_SEC))
        elif c == "ー":
            out.append((out[-1][0] if out and out[-1][0] != "closed" else "a", False, MORA_SEC))
        elif c in SMALL and out and out[-1][0] != "closed":
            out[-1] = (VOWEL[c], out[-1][1], out[-1][2])
        elif c in VOWEL:
            out.append((VOWEL[c], c in LIPS, MORA_SEC))
        elif c.isalnum():
            out.append(("a", False, MORA_SEC))
    return out


def from_text(kana, start):
    """The mouth of one line that starts at this second: spans in order, neighbours of one shape joined."""
    spans, t = [], float(start)

    def add(shape, sec):
        nonlocal t
        if spans and spans[-1]["shape"] == shape and abs(spans[-1]["end"] - t) < 1e-6:
            spans[-1]["end"] = round(t + sec, 3)
        else:
            spans.append({"start": round(t, 3), "end": round(t + sec, 3), "shape": shape})
        t += sec
    for shape, lips, sec in morae(kana):
        if lips:
            add("closed", sec * LIP_SHARE)
            add(shape, sec * (1 - LIP_SHARE))
        else:
            add(shape, sec)
    while spans and spans[-1]["shape"] == "closed":  # the line ends: the mouth goes back to rest by itself
        spans.pop()
    return spans


def from_query(query, start):
    """The mouth of one line spoken by VOICEVOX, from its audio query (voicevox.synth): every mora's consonant and
    vowel with their lengths. Same list as from_text(). Vowels a i u e o (capital = whispered, still that shape),
    N (ん) and cl (っ) and pauses closed; the consonants m, b, p close the lips for as long as they last."""
    speed = float(query.get("speedScale") or 1.0)
    spans, t = [], float(start) + float(query.get("prePhonemeLength") or 0.0) / speed

    def add(shape, sec):
        nonlocal t
        sec = sec / speed
        if sec <= 0:
            return
        if spans and spans[-1]["shape"] == shape and abs(spans[-1]["end"] - t) < 1e-3:
            spans[-1]["end"] = round(t + sec, 3)
        else:
            spans.append({"start": round(t, 3), "end": round(t + sec, 3), "shape": shape})
        t += sec
    for ph in query.get("accent_phrases") or []:
        for m in list(ph.get("moras") or []) + ([ph["pause_mora"]] if ph.get("pause_mora") else []):
            v = str(m.get("vowel") or "")
            shape = v.lower() if v.lower() in ("a", "i", "u", "e", "o") else "closed"
            cons = float(m.get("consonant_length") or 0.0)
            lips = str(m.get("consonant") or "").rstrip("y") in ("m", "b", "p")
            add("closed" if lips else shape, cons)
            add(shape, float(m.get("vowel_length") or 0.0))
    while spans and spans[-1]["shape"] == "closed":
        spans.pop()
    return spans


def letter_times(text, query, start):
    """When each letter of a spoken line is said: ([[from, to], ...] one per letter that is not a space, the second
    the line ends), for texts that show the line letter by letter (lyric_ass.py). The query's morae in order: a
    small kana goes with the letter before it, a pause mark takes the pause, and a letter the morae do not cover
    (a kanji read as several morae uses one, the last letters share the end) keeps the time of the one before."""
    speed = float(query.get("speedScale") or 1.0)
    t = float(start) + float(query.get("prePhonemeLength") or 0.0) / speed
    said = []
    for ph in query.get("accent_phrases") or []:
        for m in ph.get("moras") or []:
            d = (float(m.get("consonant_length") or 0) + float(m.get("vowel_length") or 0)) / speed
            said.append((t, t + d, False))
            t += d
        if ph.get("pause_mora"):
            d = float(ph["pause_mora"].get("vowel_length") or 0) / speed
            said.append((t, t + d, True))
            t += d
    out, i = [], 0
    for c in text:
        if c.isspace():
            continue
        if out and hiragana(c) in SMALL:
            out.append(list(out[-1]))
            continue
        pause = c in PAUSE_SEC
        while i < len(said) and said[i][2] != pause and (pause or said[i][2]):
            i += 1
        if i < len(said) and said[i][2] == pause:
            out.append([round(said[i][0], 3), round(said[i][1], 3)])
            i += 1
        else:
            out.append(list(out[-1]) if out else [round(float(start), 3)] * 2)
    return out, round(t, 3)


def length(kana):
    return round(sum(sec for _, _, sec in morae(kana)), 3)


def blinks(total, seed, still=()):
    """Seconds at which a blink starts, for a clip of this length. The same seed gives the same blinks.
    still: [(a, b)] spans without blinks (a statue does not blink)."""
    rnd, out, t = random.Random(seed), [], 0.0
    t += rnd.uniform(*BLINK_FIRST)
    while t < total - 0.3:
        if not any(a - 0.3 <= t < b for a, b in still):
            out.append(round(t, 3))
        t += rnd.uniform(*BLINK_EVERY)
    return out
