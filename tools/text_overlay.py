"""Text rules (文字): words laid over a rendered clip with ffmpeg, so they can be changed without rendering again.
Texts that are drawn letter by letter (kind "lyric", or any text with a "motion" or a "look": text_vocab.by_letter)
go to lyric_ass.py, which writes an ASS file; it is burnt in by the same ffmpeg call, after the plain texts.

    text_overlay.overlay(video_in, video_out, items)
items (from script2video.clip_moments; seconds are of the video):
    [{"kind": "caption", "text": "ようこそ、地下迷宮へ！", "start": 12.0, "sec": 3.0,
      "font": "mincho", "effect": "typewriter", "pos": "top"}]          font / effect / pos only when asked for

One word of text_vocab.py = one entry here:
  kind   rule(h) -> {"size", "deco", "pos"}: letter height in pixels, drawtext decoration, its usual place
  font   a font file (FONTS)
  pos    rule(m) -> (x, y) drawtext expressions for a margin of m pixels
  effect rule(a, b, x, y, ...) -> the drawtext options that move or fade the text between seconds a and b
Sizes are shares of the video height h, so preview and final look the same. The text itself goes to ffmpeg
through a file with expansion=none, so quotes, colons and percent signs in it need no escaping.
"""
import os
import subprocess

import lyric_ass
import text_vocab

WIN_FONTS = "C:/Windows/Fonts/"
OWN_FONTS = lyric_ass.FONT_DIR.replace(chr(92), "/") + "/"  # the decorative fonts: fonts/出典.md
FONTS = {"gothic": WIN_FONTS + "meiryob.ttc", "mincho": WIN_FONTS + "yumindb.ttf",
         "kyokasho": WIN_FONTS + "UDDigiKyokashoN-B.ttc", "thin": WIN_FONTS + "YuGothL.ttc",
         "dela": OWN_FONTS + "DelaGothicOne-Regular.ttf", "mochiy": OWN_FONTS + "MochiyPopOne-Regular.ttf",
         "zenmaru": OWN_FONTS + "ZenMaruGothic-Black.ttf", "yusei": OWN_FONTS + "YuseiMagic-Regular.ttf",
         "rocknroll": OWN_FONTS + "RocknRollOne-Regular.ttf"}
FADE = 0.3
FIT = 0.9  # a line may be this share of the picture's width at most


# ---------------------------------------------------------------- kinds

def text_caption(h):
    """字幕：下中央、黒い帯つき。"""
    return {"size": h // 17, "deco": f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw={h // 60}", "pos": "bottom"}


def text_title(h):
    """タイトル：中央に大きく、縁取りつき。"""
    return {"size": h // 8, "deco": f"fontcolor=white:borderw={max(1, h // 180)}:bordercolor=black@0.8", "pos": "center"}


def text_place(h):
    """場所と時間の表示：左上に小さく、縁取りつき。"""
    return {"size": h // 22, "deco": f"fontcolor=white:borderw={max(1, h // 270)}:bordercolor=black@0.8", "pos": "top_left"}


def text_lyric(h):
    """歌詞・飾り文字：下中央。1文字ずつ lyric_ass.py が描く（大きさと飾りは そちらで決まる）。"""
    return {"size": h // 10, "deco": "fontcolor=white", "pos": "bottom"}


TEXTS = {"caption": text_caption, "title": text_title, "place": text_place, "lyric": text_lyric}


# ---------------------------------------------------------------- positions: (x, y) for a margin m; W = the text's width

def _pos(xk, yk):
    xs = {"left": "{m}", "mid": "(w-{W})/2", "right": "w-{W}-{m}"}
    ys = {"top": "{m}", "mid": "(h-text_h)/2", "bottom": "h-text_h-{m}"}
    return lambda m: (xs[xk].replace("{m}", str(m)), ys[yk].replace("{m}", str(m)))


POSITIONS = {"top": _pos("mid", "top"), "center": _pos("mid", "mid"), "bottom": _pos("mid", "bottom"),
             "top_left": _pos("left", "top"), "top_right": _pos("right", "top"),
             "bottom_left": _pos("left", "bottom"), "bottom_right": _pos("right", "bottom"),
             "right": _pos("right", "mid"), "left": _pos("left", "mid")}  # vertical writing only for letter-by-letter texts
# where a letter-by-letter text stands (lyric_ass.py has five places) for each place word
LETTER_POS = {"top": "top", "center": "center", "bottom": "bottom", "right": "right", "left": "left", "top_left": "top",
              "top_right": "top", "bottom_left": "bottom", "bottom_right": "bottom"}


# ---------------------------------------------------------------- effects
# Each returns a list of (text, options): usually one; typewriter returns one per letter count.
# Commas inside expressions are written "\\," (they would end the filter otherwise).

def _show(a, b):
    return f"enable='between(t,{a:.3f},{b:.3f})'"


def fx_fade(text, a, b, x, y, size):
    """ふわっと現れて消える。"""
    return [(text, f"x='{x}':y='{y}':alpha='min(1\\,min((t-{a:.3f})/{FADE}\\,({b:.3f}-t)/{FADE}))':{_show(a, b)}")]


def fx_cut(text, a, b, x, y, size):
    """ぱっと出て、ぱっと消える。"""
    return [(text, f"x='{x}':y='{y}':{_show(a, b)}")]


def fx_slide_up(text, a, b, x, y, size):
    """下からせり上がる（0.4秒で文字1つ分上がりながら現れ、最後はふわっと消える）。"""
    rise = f"{size}*(1-min(1\\,(t-{a:.3f})/0.4))*(1-min(1\\,(t-{a:.3f})/0.4))"
    return [(text, f"x='{x}':y='{y}+{rise}':alpha='min(1\\,min((t-{a:.3f})/0.4\\,({b:.3f}-t)/{FADE}))':{_show(a, b)}")]


def fx_typewriter(text, a, b, x, y, size):
    """1文字ずつ現れる（全体の半分の時間までに打ち終える。1文字は最長0.12秒）。"""
    n = max(1, len(text))
    step = min(0.12, 0.5 * (b - a) / n)
    out = []
    for k in range(1, n + 1):
        t0, t1 = a + (k - 1) * step, (a + k * step if k < n else b)
        fade = f"alpha='min(1\\,({b:.3f}-t)/{FADE})':" if k == n else ""
        out.append((text[:k], f"x='{x}':y='{y}':{fade}enable='between(t,{t0:.3f},{t1 - 0.0005:.4f})'"))
    return out


def fx_shake(text, a, b, x, y, size):
    """小刻みに震える（文字の高さの6%、1秒に12回ほど）。"""
    d = max(1.0, 0.06 * size)
    return [(text, f"x='{x}+{d:.1f}*sin(83*t)':y='{y}+{d:.1f}*cos(71*t)':{_show(a, b)}")]


EFFECTS = {"fade": fx_fade, "cut": fx_cut, "slide_up": fx_slide_up, "typewriter": fx_typewriter, "shake": fx_shake}

assert set(TEXTS) == set(text_vocab.TEXTS) and set(FONTS) == set(text_vocab.FONTS), "text_vocab.py and the text rules differ"
assert set(EFFECTS) == set(text_vocab.EFFECTS) and set(POSITIONS) | {"default"} == set(text_vocab.POSITIONS)


def _width(text, size):
    """The text's width in pixels, estimated (full-width letters are as wide as they are high, others about half).
    For typewriter, whose text grows (the place is worked out for the whole line so it does not slide), and to
    make a line that is too long smaller."""
    return int(sum(1.0 if ord(c) > 0x2E7F else 0.55 for c in text) * size)


def letter_lines(items, h):
    """The items that are drawn letter by letter, as lines for lyric_ass.py. A text of another kind keeps its
    kind's usual place and about its size; its letters come in when "chars" says (a spoken line: when the voice
    says them), else at a steady pace."""
    lines = []
    for it in items:
        kind = TEXTS[it["kind"]](h)
        pos = LETTER_POS[it["pos"] if it.get("pos") in LETTER_POS else kind["pos"]]
        a = float(it["start"])
        line = {"text": it["text"], "start": a, "end": a + max(0.5, float(it.get("sec") or text_vocab.DEFAULT_SEC)),
                "motion": it.get("motion") if it.get("motion") in text_vocab.MOTIONS else text_vocab.DEFAULTS["motion"],
                "look": it.get("look") if it.get("look") in text_vocab.LOOKS else text_vocab.DEFAULTS["look"],
                "font_file": FONTS.get(it.get("font"), FONTS[text_vocab.LYRIC_FONT]), "pos": pos}
        if it["kind"] != "lyric":  # a caption, a title or a place shown letter by letter: about its own size
            line["size"] = kind["size"] * 1.25 / h
        if it.get("chars"):
            line["chars"] = it["chars"]
        lines.append(line)
    return lines


def overlay(video_in, video_out, items, crf=18, beats=None):
    """Burn the items into the video (re-encoded once). Returns the ffmpeg filter file it used.
    beats: seconds of the music's beats, handed on to lyric_ass.py (not used yet)."""
    work = os.path.splitext(video_out)[0]
    w, h = (int(x) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
         video_in], capture_output=True, text=True, check=True).stdout.strip().split(",")[:2])
    parts, n = [], 0
    letters = [it for it in items if text_vocab.by_letter(it)]
    for it in (x for x in items if not text_vocab.by_letter(x)):
        kind = TEXTS[it["kind"]](h)
        # a line too long for the picture is made smaller until it fits (機能紹介 2026-10-11: a long title ran off
        # both sides; drawtext does not wrap)
        kind["size"] = min(kind["size"], int(FIT * w * kind["size"] / max(1, _width(it["text"], kind["size"]))))
        font = FONTS.get(it.get("font"), FONTS[text_vocab.DEFAULTS["font"]])
        effect = it.get("effect") if it.get("effect") in EFFECTS else text_vocab.DEFAULTS["effect"]
        pos = it.get("pos") if it.get("pos") in POSITIONS else kind["pos"]
        a, b = float(it["start"]), float(it["start"]) + max(0.5, float(it.get("sec") or text_vocab.DEFAULT_SEC))
        x, y = POSITIONS[pos](h // 16 if kind["pos"] == "top_left" else h // 11)
        x = x.replace("{W}", str(_width(it["text"], kind["size"])) if effect == "typewriter" else "text_w")
        for text, opts in EFFECTS[effect](it["text"], a, b, x, y, kind["size"]):
            tf = f"{work}_text{n:03d}.txt"
            open(tf, "w", encoding="utf-8").write(text)
            path = tf.replace("\\", "/").replace(":", "\\:")
            parts.append(f"drawtext=fontfile='{font.replace(':', chr(92) + ':')}':textfile='{path}':expansion=none:"
                         f"fontsize={kind['size']}:{kind['deco']}:{opts}")
            n += 1
    if letters:  # after the plain texts, in the same pass
        ass = work + "_letters.ass"
        lyric_ass.write(letter_lines(letters, h), ass, w, h, beats)

        def esc(p):
            return os.path.abspath(p).replace(chr(92), "/").replace(":", chr(92) + ":")
        parts.append(f"ass='{esc(ass)}':fontsdir='{esc(lyric_ass.FONT_DIR)}'")
    fs = work + "_filter.txt"
    open(fs, "w", encoding="utf-8").write("[0:v]" + ",".join(parts) + "[out]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video_in, "-/filter_complex", fs, "-map", "[out]",
                    "-c:v", "libx264", "-crf", str(crf), "-pix_fmt", "yuv420p", video_out], check=True)
    return fs
