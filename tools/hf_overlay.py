"""Text rules on HyperFrames (文字の層を HTML で描く。2026-12-19、計画：HyperFrames文字の計画書).
Same call as text_overlay.overlay, so script2video.py can use either (--text-engine hyperframes):

    hf_overlay.overlay(video_in, video_out, items)

All plain texts of a clip go into ONE page (index.html) and are rendered ONCE as a transparent layer (ProRes 4444
MOV) that covers only the seconds from the first text to the last; ffmpeg lays it over the clip at that second.
HyperFrames starts Chrome for every render (about 10 s, 1段目の検証), so one render per clip, never one per text.
Texts drawn letter by letter (text_vocab.by_letter: lyric, motion, look) still go through lyric_ass.py and are
burnt in by the same ffmpeg call, after the layer (2段目; they move to HTML in 3段目).
The look is NOT matched to text_overlay.py on purpose (the author 2026-12-19: まずは揃えなくてよい).

One word of text_vocab.py = one entry here: KINDS (css + usual place), FONTS (css font), PLACES (where it
stands), EFFECTS (GSAP lines). Sizes are shares of the video height, so preview and final look the same.
HyperFrames: npm hyperframes@0.10.49 + gsap@3.14.2 in HF_DIR, telemetry off.
"""
import html
import json
import os
import shutil
import subprocess
import time

import lyric_ass
import text_overlay
import text_vocab

HF_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hf")  # <scriptflows>\hf
HF = os.path.join(HF_DIR, "node_modules", ".bin", "hyperframes.cmd")
GSAP = os.path.join(HF_DIR, "node_modules", "gsap", "dist", "gsap.min.js")
FADE = 0.3
FIT = 0.9  # a line may be this share of the picture's width at most (made smaller in the page until it fits)

# ---------------------------------------------------------------- kinds: css for the text box, its usual place
# {s} = font size px, {e} = edge px, {p} = padding px


def kind_caption(h):
    """字幕：下中央、帯なし。白い文字に紺の太い縁と、下へ落ちる影。"""
    return {"size": h // 14, "place": "bottom", "margin": h // 14,
            "css": "color:#fff;letter-spacing:.04em;-webkit-text-stroke:{e3}px #12324a;paint-order:stroke fill;"
                   "filter:drop-shadow(0 {e}px 0 rgba(8,28,44,.55));"}


def kind_title(h):
    """タイトル：中央に大きく。クリーム色の文字に紺の太い縁と、下へ落ちる影。"""
    return {"size": h // 8, "place": "center", "margin": h // 11,
            "css": "color:#fff6dc;letter-spacing:.02em;-webkit-text-stroke:{e4}px #12324a;paint-order:stroke fill;"
                   "filter:drop-shadow(0 {e3}px 0 rgba(8,28,44,.55));"}


def kind_place(h):
    """場所と時間の表示：左上に、クリーム色の紙の札。「見出し：中身」と書くと、見出しが色つきの札になる。"""
    return {"size": h // 19, "place": "top_left", "margin": h // 18,
            "css": "color:#1d3345;background:#fff6dc;padding:{p}px {p2}px;border-radius:{p}px;"
                   "box-shadow:0 {e}px 0 rgba(8,28,44,.45);"}


def with_tag(text):
    """A place text "見出し：中身": the heading before the first ： as a coloured tag (HTML)."""
    head, sep, body = text.partition("：")
    if not (sep and head and body):
        return html.escape(text)
    return f'<span class="tag">{html.escape(head)}</span>{html.escape(body)}'


KINDS = {"caption": kind_caption, "title": kind_title, "place": kind_place}

# ---------------------------------------------------------------- fonts: every font as a file in the page
# HyperFrames swaps a font named only by family for its own (Meiryo and Yu Mincho both became noto-sans-jp,
# 2段目の実装 2026-12-19), so each word's font file is copied next to index.html and named by @font-face.
WIN = r"C:\Windows\Fonts"
FILES = {"gothic": (WIN, "meiryob.ttc"), "mincho": (WIN, "yumindb.ttf"), "kyokasho": (WIN, "UDDigiKyokashoN-B.ttc"),
         "thin": (WIN, "YuGothL.ttc"),
         **{k: (None, f) for k, f in {"dela": "DelaGothicOne-Regular.ttf", "mochiy": "MochiyPopOne-Regular.ttf",
                                       "zenmaru": "ZenMaruGothic-Black.ttf", "yusei": "YuseiMagic-Regular.ttf",
                                       "rocknroll": "RocknRollOne-Regular.ttf"}.items()}}
FONTS = {k: (f"'hf_{k}',sans-serif", 400) for k in FILES}  # the file itself is the weight


def _font_file(k):
    folder, name = FILES[k]
    return os.path.join(folder or lyric_ass.FONT_DIR, name)


# ---------------------------------------------------------------- places: (justify-content, align-items)
_X = {"left": "flex-start", "mid": "center", "right": "flex-end"}
_Y = {"top": "flex-start", "mid": "center", "bottom": "flex-end"}
PLACES = {"top": ("mid", "top"), "center": ("mid", "mid"), "bottom": ("mid", "bottom"),
          "top_left": ("left", "top"), "top_right": ("right", "top"),
          "bottom_left": ("left", "bottom"), "bottom_right": ("right", "bottom"),
          "right": ("right", "mid"), "left": ("left", "mid")}

# ---------------------------------------------------------------- effects: GSAP lines on the timeline `tl`
# el = the text's selector, a / b = its seconds in the page, size = font px. Each returns JS.


def fx_fade(el, a, b, size, n):
    """ふわっと現れて、ふわっと消える（最後のコマで0になる）。"""
    return (f'tl.fromTo("{el}",{{opacity:0}},{{opacity:1,duration:{FADE},ease:"none"}},{a:.3f});'
            f'tl.to("{el}",{{opacity:0,duration:{FADE},ease:"none"}},{b - FADE:.3f});')


def fx_cut(el, a, b, size, n):
    """ぱっと出て、ぱっと消える（区間の外は HyperFrames が隠す）。"""
    return f'tl.set("{el}",{{opacity:1}},{a:.3f});'


def fx_slide_up(el, a, b, size, n):
    """下からせり上がる（0.4秒で文字1つ分）。最後はふわっと消える。"""
    return (f'tl.fromTo("{el}",{{opacity:0,y:{size}}},{{opacity:1,y:0,duration:0.4,ease:"power2.out"}},{a:.3f});'
            f'tl.to("{el}",{{opacity:0,duration:{FADE},ease:"none"}},{b - FADE:.3f});')


def fx_typewriter(el, a, b, size, n):
    """1文字ずつ現れる（区間の半分までに打ち終える。1文字は最長0.12秒）。最後はふわっと消える。"""
    step = min(0.12, 0.5 * (b - a) / max(1, n))
    return (f'tl.set("{el}",{{opacity:1}},{a:.3f});'
            f'tl.fromTo("{el} .ch",{{opacity:0}},{{opacity:1,duration:0.001,stagger:{step:.4f}}},{a:.3f});'
            f'tl.to("{el}",{{opacity:0,duration:{FADE},ease:"none"}},{b - FADE:.3f});')


def fx_shake(el, a, b, size, n):
    """小刻みに震える（文字の高さの6%）。"""
    d = max(1.0, 0.06 * size)
    reps = max(1, int((b - a) * 24) - 1)
    return (f'tl.set("{el}",{{opacity:1}},{a:.3f});'
            f'tl.fromTo("{el}",{{x:-{d:.1f},y:{d / 2:.1f}}},{{x:{d:.1f},y:-{d / 2:.1f},duration:{1 / 24:.4f},'
            f'repeat:{reps},yoyo:true,ease:"none"}},{a:.3f});')


EFFECTS = {"fade": fx_fade, "cut": fx_cut, "slide_up": fx_slide_up, "typewriter": fx_typewriter, "shake": fx_shake}

assert set(KINDS) | {"lyric"} == set(text_vocab.TEXTS) and set(FONTS) == set(text_vocab.FONTS)
assert set(EFFECTS) == set(text_vocab.EFFECTS) and set(PLACES) | {"default"} == set(text_vocab.POSITIONS)


def _probe(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "csv=p=0", video],
                         capture_output=True, text=True, check=True).stdout.strip().split(",")
    return int(out[0]), int(out[1]), out[2]


def _fps(rate):
    num, _, den = rate.partition("/")
    return float(num) / float(den or 1)


def _span(it):
    a = float(it["start"])
    return a, a + max(0.5, float(it.get("sec") or text_vocab.DEFAULT_SEC))


def page(items, w, h, t0, dur):
    """The page for the plain texts; seconds in it are video seconds minus t0."""
    fonts, boxes, js = set(), [], []
    for i, it in enumerate(items):
        k = KINDS[it["kind"]](h)
        size = k["size"]
        font = it.get("font") if it.get("font") in FONTS else text_vocab.DEFAULTS["font"]
        fonts.add(font)
        family, weight = FONTS[font]
        effect = it.get("effect") if it.get("effect") in EFFECTS else text_vocab.DEFAULTS["effect"]
        pos = it.get("pos") if it.get("pos") in PLACES else k["place"]
        xk, yk = PLACES[pos]
        a, b = (x - t0 for x in _span(it))
        css = k["css"].format(p=max(2, h // 90), p2=max(4, h // 40), e=max(1, h // 180), e2=max(1, h // 180),
                              e3=max(2, h // 90), e4=max(3, h // 60))
        text = it["text"]
        inner = "".join(f'<span class="ch">{html.escape(c)}</span>' for c in text) if effect == "typewriter" \
            else with_tag(text) if it["kind"] == "place" else html.escape(text)
        m = k["margin"]
        boxes.append(
            f'<section id="s{i}" class="clip" data-start="{a:.3f}" data-duration="{b - a:.3f}" data-track-index="{i + 1}">'
            f'<div class="place" style="padding:{m}px;justify-content:{_X[xk]};align-items:{_Y[yk]};">'
            f'<div id="t{i}" class="txt" data-size="{size}" style="font-family:{family};font-weight:{weight};'
            f'font-size:{size}px;{css}">{inner}</div></div></section>')
        js.append(EFFECTS[effect](f"#t{i}", a, b, size, len(text)))
    faces = "".join(f"@font-face{{font-family:'hf_{f}';src:url('./{FILES[f][1]}');}}" for f in sorted(fonts))
    return f"""<!doctype html>
<html lang="ja"><head><meta charset="UTF-8" />
<meta name="viewport" content="width={w}, height={h}" />
<script src="./gsap.min.js"></script>
<style>
{faces}
html,body{{margin:0;background:transparent;}}
#root{{position:relative;width:{w}px;height:{h}px;overflow:hidden;}}
.clip{{position:absolute;inset:0;}}
.place{{position:absolute;inset:0;box-sizing:border-box;display:flex;}}
.txt{{white-space:nowrap;line-height:1.25;opacity:0;}}
.tag{{display:inline-block;background:#d8503f;color:#fff;font-size:.78em;padding:.05em .55em;margin-right:.55em;border-radius:.3em;vertical-align:.08em;}}
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{dur:.3f}" data-width="{w}" data-height="{h}">
{chr(10).join(boxes)}
</div>
<script>
// a line too long for the picture is made smaller until it fits (drawtext could not measure; the page can)
function fit() {{
  document.querySelectorAll(".txt").forEach(function (el) {{
    var s = +el.dataset.size;
    el.style.fontSize = s + "px";
    while (el.scrollWidth > {FIT * w:.0f} && s > 8) {{ s = Math.floor(s * 0.94); el.style.fontSize = s + "px"; }}
  }});
}}
fit();
if (document.fonts) document.fonts.ready.then(fit);  // own font files load late: measure again
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{ paused: true }});
{chr(10).join(js)}
tl.set({{}}, {{}}, {dur:.3f});
window.__timelines.main = tl;
</script></body></html>
"""


def overlay(video_in, video_out, items, crf=18, beats=None):
    """Burn the items into the video (re-encoded once). Returns the layer file (None when only letter texts)."""
    plain = [it for it in items if not text_vocab.by_letter(it) and it.get("kind") in KINDS]
    letters = [it for it in items if text_vocab.by_letter(it)]
    if not plain:  # nothing for the page: the ffmpeg rules as they are
        text_overlay.overlay(video_in, video_out, items, crf=crf, beats=beats)
        return None
    w, h, rate = _probe(video_in)
    spans = [_span(it) for it in plain]
    t0, t1 = min(a for a, _ in spans), max(b for _, b in spans)
    work = os.path.splitext(os.path.abspath(video_out))[0] + "_hf"
    os.makedirs(work, exist_ok=True)
    shutil.copy(GSAP, work)
    for f in {it.get("font") if it.get("font") in FILES else text_vocab.DEFAULTS["font"] for it in plain}:
        shutil.copy(_font_file(f), work)
    open(os.path.join(work, "index.html"), "w", encoding="utf-8").write(page(plain, w, h, t0, t1 - t0))

    layer = os.path.join(work, "layer.mov")
    env = dict(os.environ, HYPERFRAMES_NO_TELEMETRY="1", DO_NOT_TRACK="1")
    t = time.time()
    r = subprocess.run([HF, "render", "--format", "mov", "--fps", rate, "--output", layer], cwd=work, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    sec_render = time.time() - t
    open(os.path.join(work, "render.log"), "w", encoding="utf-8").write(r.stdout + "\n----\n" + r.stderr)
    if r.returncode != 0 or not os.path.exists(layer):
        raise RuntimeError(f"hyperframes render failed ({r.returncode}): see {work}\\render.log")

    def esc(p):
        return os.path.abspath(p).replace(chr(92), "/").replace(":", chr(92) + ":")
    chain = f"[1:v]format=rgba,setpts=PTS-STARTPTS+{t0:.3f}/TB[t];[0:v][t]overlay=eof_action=pass:format=auto"
    if letters:  # letter-by-letter texts: the ASS file of lyric_ass.py, in the same pass
        ass = os.path.join(work, "letters.ass")
        lyric_ass.write(text_overlay.letter_lines(letters, h), ass, w, h, beats)
        chain += f",ass='{esc(ass)}':fontsdir='{esc(lyric_ass.FONT_DIR)}'"
    t = time.time()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video_in, "-i", layer, "-filter_complex",
                    chain + "[out]", "-map", "[out]", "-map", "0:a?", "-c:v", "libx264", "-crf", str(crf),
                    "-pix_fmt", "yuv420p", "-c:a", "copy", video_out], check=True)
    json.dump({"texts": len(plain), "letters": len(letters), "from": t0, "to": t1, "frames_rendered":
               round((t1 - t0) * _fps(rate)), "render_sec": round(sec_render, 1),
               "overlay_sec": round(time.time() - t, 1), "layer_bytes": os.path.getsize(layer)},
              open(os.path.join(work, "timing.json"), "w", encoding="utf-8"), indent=1)
    return layer
