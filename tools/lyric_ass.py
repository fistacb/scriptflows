"""Lyric motion (歌詞の文字の動き) as an ASS subtitle file, burnt in with ffmpeg's libass (system Python + Pillow).
A first version to judge the approach (docs\\演出の層\\歌詞の文字_検討.md); not wired into script2video.py yet.

    lyric_ass.write(lines, ass_path, width, height)
    lyric_ass.burn(video_in, ass_path, video_out)
lines: [{"text": "こんにちは", "start": 6.1, "end": 8.4,          seconds of the video
         "chars": [[6.1, 6.25], ...],                            when each letter is sung (optional: spread evenly)
         "motion": "pop", "look": "candy", "font_file": "...ttf", "pos": "bottom", "size": 0.11}]
Every letter is its own subtitle event with its own place, so each can move by itself. One word of
text_vocab.MOTIONS and LOOKS = one entry here; the fonts and where a kind stands come from text_overlay.py, which
calls this for the texts that are drawn letter by letter. Sizes are shares of the video height.
The decorative fonts are files in ..\\fonts (SIL Open Font License, see fonts\\出典.md); libass reads them from there
and finds the Windows fonts by name.
"""
import os
import random
import subprocess

from PIL import ImageFont

import text_vocab

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fonts")
# 見た目: fill, outline, glow (None = no glow), accent (every ACCENT_EVERY-th letter takes it; None = one color)
LOOKS = {
    "white": dict(fill="FFFFFF", line="202020", glow=None, accent=None),
    "candy": dict(fill="FFFFFF", line="E0306A", glow="FF9EC4", accent="FFE45C"),
    "neon": dict(fill="E8FFFF", line="00B8E0", glow="38E8FF", accent=None),
    "sunset": dict(fill="FFE9A8", line="B03A10", glow="FF8A3C", accent="FFFFFF"),
    "ink": dict(fill="181818", line="FFFFFF", glow=None, accent="D02030"),
}
ACCENT_EVERY = 4
POSITIONS = ("bottom", "center", "top", "right", "left")  # right / left are written top to bottom
DEFAULT_SIZE = {"bottom": 0.105, "center": 0.16, "top": 0.105, "right": 0.11, "left": 0.11}
OUT_SEC = 0.25  # every line fades out over this at its end


def _t(sec):
    cs = max(0, int(round(sec * 100)))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _bgr(rgb):  # ASS colors are &HBBGGRR&
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


# ---------------------------------------------------------------- motions
# Each returns the override tags of one letter: (x, y) its place, k its number in the line, n the letters of the line,
# size its height in pixels, ms how long after the event starts the letter is fully there (for the tags' own timing),
# rnd a random source that is the same for the same text. The event of a letter starts when it is sung, except for
# motions listed in WHOLE_LINE, whose letters are all there from the line's start.

def m_pop(x, y, k, n, size, rnd, **_):
    """ポン：1文字ずつ、小さい所から少しはみ出すまでふくらんで戻る。少しだけ傾く。"""
    tilt = rnd.uniform(-7, 7)
    return (f"\\pos({x},{y})\\frz{tilt:.1f}\\fscx20\\fscy20\\t(0,110,\\fscx128\\fscy128)\\t(110,220,\\fscx100\\fscy100)"
            f"\\t(110,260,\\frz0)")


def m_drop(x, y, k, n, size, rnd, **_):
    """落ちる：1文字ずつ上から落ちてきて、着地で少しつぶれて戻る。"""
    return (f"\\move({x},{y - size * 1.3:.0f},{x},{y},0,170)\\fad(70,0)\\t(170,230,\\fscy78\\fscx116)"
            f"\\t(230,330,\\fscy100\\fscx100)")


def m_rise(x, y, k, n, size, rnd, **_):
    """浮かぶ：1文字ずつ、下からぼやけた状態でふわっと上がってきてはっきりする。"""
    return f"\\move({x},{y + size * 0.45:.0f},{x},{y},0,320)\\fad(220,0)\\blur7\\t(0,320,\\blur0.6)"


def m_spin(x, y, k, n, size, rnd, **_):
    """回る：1文字ずつ、くるっと回りながら現れる。"""
    return f"\\pos({x},{y})\\frz{rnd.choice((-1, 1)) * 200}\\fscx40\\fscy40\\fad(60,0)\\t(0,260,0.6,\\frz0\\fscx100\\fscy100)"


def m_type(x, y, k, n, size, rnd, **_):
    """打つ：1文字ずつ、ぱっと出る（タイプライター）。"""
    return f"\\pos({x},{y})"


def m_wipe(x, y, k, n, size, rnd, at=0, fill="", **_):
    """なぞる：行は最初から薄く出ていて、歌われた文字から色がつく（カラオケ）。"""
    return (f"\\pos({x},{y})\\fad(180,0)\\alpha&H90&\\t({at},{at + 90},\\alpha&H00&\\fscx112\\fscy112)"
            f"\\t({at + 90},{at + 220},\\fscx100\\fscy100)")


def m_zoom(x, y, k, n, size, rnd, **_):
    """ドン：行ごと、大きくぼやけた所から一気に縮んで決まる。"""
    return f"\\pos({x},{y})\\fscx260\\fscy260\\blur10\\alpha&HB0&\\t(0,150,0.7,\\fscx100\\fscy100\\blur0.6\\alpha&H00&)"


def m_wave(x, y, k, n, size, rnd, **_):
    """波：行ごと出て、文字が順番にぴょこっと跳ねる。"""
    a = 120 + k * 70
    return (f"\\pos({x},{y})\\fad(150,0)\\t({a},{a + 110},\\fscy135\\fscx92)\\t({a + 110},{a + 240},\\fscy100\\fscx100)")


MOTIONS = {"pop": m_pop, "drop": m_drop, "rise": m_rise, "spin": m_spin, "type": m_type, "wipe": m_wipe,
           "zoom": m_zoom, "wave": m_wave}
WHOLE_LINE = ("wipe", "zoom", "wave")  # all letters are there from the line's start
assert set(MOTIONS) == set(text_vocab.MOTIONS) and set(LOOKS) == set(text_vocab.LOOKS), "text_vocab.py and the letter rules differ"
UPRIGHT_TURN = "ー〜～…‥－―（）「」『』【】"  # in vertical writing these are turned a quarter


# ---------------------------------------------------------------- layout

def _family(font_file):
    """(the name libass finds the font by, bold or not) from the file itself."""
    family, style = ImageFont.truetype(font_file, 20).getname()
    if style in ("Regular", "", None):
        return family, 0
    if style == "Bold":
        return family, 1
    return f"{family} {style}", 0


def _place(text, pos, size, w, h, font_file):
    """[(letter, x, y, turned)] centres of the letters, spaces left out (they only make room)."""
    font = ImageFont.truetype(font_file, size)
    adv = [font.getlength(c) for c in text]
    gap = size * 0.04
    out = []
    if pos in ("right", "left"):
        # vertical writing: a line too long for one column goes on in the next one (to the left, as Japanese reads),
        # broken after a pause mark when there is one near the middle
        step = size * 1.04
        fit = max(1, int(h * 0.84 / step))
        cols, rest = [], text
        while len(rest) > fit:
            cut = max((i + 1 for i, c in enumerate(rest[:fit]) if c in "、。，．！？!? 　" and i >= fit // 3), default=fit)
            cols.append(rest[:cut].strip())
            rest = rest[cut:].strip()
        cols.append(rest)
        if len(cols) > 3:
            raise ValueError("long")
        x0 = w * (0.9 if pos == "right" else 0.1 + (len(cols) - 1) * size * 1.25 / w)
        for ci, col in enumerate(cols):
            x, y = x0 - ci * size * 1.25, h * 0.08 + step / 2
            for c in col:
                if not c.isspace():
                    out.append((c, round(x), round(y), c in UPRIGHT_TURN))
                y += step
        return out
    total = sum(adv) + gap * (len(text) - 1)
    if total > w * 0.92:
        raise ValueError("long")
    y = {"bottom": h * 0.82, "center": h * 0.5, "top": h * 0.16}[pos]
    x = (w - total) / 2
    for c, a in zip(text, adv):
        if not c.isspace():
            out.append((c, round(x + a / 2), round(y), False))
        x += a + gap
    return out


def write(lines, ass_path, width, height, beats=None):
    """The ASS file for these lines. Returns the number of events.
    beats: seconds of the music's beats (not used yet: the place where a motion will be able to move on the beat)."""
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: L,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for li, ln in enumerate(lines):
        text = ln["text"]
        motion = ln.get("motion") if ln.get("motion") in MOTIONS else "pop"
        look = LOOKS.get(ln.get("look"), LOOKS["white"])
        file = ln.get("font_file") or os.path.join(FONT_DIR, "ZenMaruGothic-Black.ttf")
        family, bold = _family(file)
        pos = ln.get("pos") if ln.get("pos") in POSITIONS else "bottom"
        size = int(float(ln.get("size") or DEFAULT_SIZE[pos]) * height)
        while True:  # a line too long for its place is made smaller until it fits
            try:
                placed = _place(text, pos, size, width, height, file)
                break
            except ValueError:
                size = int(size * 0.92)
        # libass takes \fs as the font's whole line height (ascent + descent), not the letter's box: without this
        # the letters come out smaller than the room the layout gives them (first sample: about 70 %)
        asc, desc = ImageFont.truetype(file, 1000).getmetrics()
        fs = int(round(size * (asc + desc) / 1000.0))
        a, b = float(ln["start"]), float(ln["end"])
        n = len(placed)
        times = ln.get("chars")
        if not times or len(times) != n:  # no timing per letter: spread over the first 70 % of the line
            span = (b - a) * 0.7 / max(1, n)
            times = [[a + k * span, a + (k + 1) * span] for k in range(n)]
        rnd = random.Random(f"{li}/{text}")
        edge, glow_w = max(2, size // 14), max(3, size // 9)
        for k, ((c, x, y, turned), (t0, _)) in enumerate(zip(placed, times)):
            start = a if motion in WHOLE_LINE else max(a, float(t0))
            at = int(round((float(t0) - start) * 1000))
            fill = look["accent"] if look["accent"] and k % ACCENT_EVERY == ACCENT_EVERY - 1 else look["fill"]
            tags = MOTIONS[motion](x, y, k, n, size, rnd, at=max(0, at), fill=fill)
            if turned:
                tags += "\\frz-90" if "\\frz" not in tags else ""
            out_ms = int(round((b - start) * 1000))
            fade = f"\\t({max(0, out_ms - int(OUT_SEC * 1000))},{out_ms},\\alpha&HFF&)"  # the whole line leaves together
            base = f"\\an5\\fn{family}\\fs{fs}\\b{bold}"
            if look["glow"]:  # a blurred copy underneath = the glow
                ev.append(f"Dialogue: 0,{_t(start)},{_t(b)},L,,0,0,0,,{{{base}\\1c{_bgr(look['glow'])}\\3c{_bgr(look['glow'])}"
                          f"\\bord{glow_w}\\blur{glow_w}\\1a&H40&\\3a&H40&{tags}{fade}}}{c}")
            ev.append(f"Dialogue: 1,{_t(start)},{_t(b)},L,,0,0,0,,{{{base}\\1c{_bgr(fill)}\\3c{_bgr(look['line'])}"
                      f"\\bord{edge}\\shad0\\blur0.6{tags}{fade}}}{c}")
    open(ass_path, "w", encoding="utf-8-sig", newline="\n").write(head + "\n".join(ev) + "\n")
    return len(ev)


def burn(video_in, ass_path, video_out, crf=18):
    """Burn the ASS file into the video (picture encoded once more, sound copied)."""
    def esc(p):
        return os.path.abspath(p).replace("\\", "/").replace(":", "\\:")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video_in, "-vf",
                    f"ass='{esc(ass_path)}':fontsdir='{esc(FONT_DIR)}'", "-c:v", "libx264", "-crf", str(crf), "-pix_fmt",
                    "yuv420p", "-c:a", "copy", video_out], check=True)
