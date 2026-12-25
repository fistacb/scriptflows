"""作品紹介テンプレート（HyperFrames）。works.json の中身を場面ごとのHTMLに流し込み、MP4に書き出す。

    python showcase\\showcase.py showcase\\works_sample.json [--name NAME] [--preview]

流れ：オープニング → 作品カード × 作品数 → ギャラリー（画像・GIF）→ エンディング。
作品カードの素材は "media" に書く（"video" も同じ意味で使える）。拡張子で種類が決まる：
  .mp4 .mov .webm .mkv → 動画カード（"from" から再生。"audio": true で元の音を使う）
  .gif                 → GIFカード（GIFアニメをそのまま動かす）
  .jpg .png など        → 写真カード（ゆっくりズームとパン）
works.json（パスは scriptflows のフォルダからの相対か絶対）:
  {"title": "...", "subtitle": "...", "credit": "",            credit が空なら出さない
   "theme": "night",                                           見た目：night（夜）/ pop（ポップ）/ note（ノート）。--theme でも指定可
   "accents": ["#ff8a5c", ...],                                差し色だけ変えたいとき（省略可）
   "size": "landscape",                                        画面：landscape（1920×1080）/ portrait（1080×1920）。--portrait でも指定可
   "bgm": {"file": "sounds\\bgm\\x.mp3", "volume": 0.35},       BGM を1曲敷く（"audio": true の場面の間は自動で下がる）
   "card_sec": 7,                                              作品1つの長さ（作品ごとに "sec" で上書き可）
   "works": [{"title": "...", "text": "...", "tags": ["Blender", ...],
              "media": "runs\\...\\x.mp4", "from": 0, "sec": 7, "audio": true}],
   "gallery": {"title": "...", "sec": 5, "images": ["docs\\...\\a.png", "...gif"]},
   "ending": {"text": "...", "sec": 3}}
書き出し：runs\\showcase_NAME\\NAME.mp4（作業用の HTML と素材は runs\\showcase_NAME\\page\\）。
page\\index.html が全体の流れ、page\\compositions\\*.html が場面1つずつ（HyperFrames のサブコンポジション）。
時刻は場面の置き場所（index.html 側）と、場面の中の動画（場面の中での時刻）にだけ付ける。
"""
import argparse
import html
import json
import os
import shutil
import subprocess
import time

ANIM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the scriptflows folder
HF_DIR = os.path.join(ANIM, "hf")
HF = os.path.join(HF_DIR, "node_modules", ".bin", "hyperframes.cmd")
GSAP = os.path.join(HF_DIR, "node_modules", "gsap", "dist", "gsap.min.js")
FONT_DIR = os.path.join(ANIM, "fonts")
W, H, FPS = 1920, 1080, 30  # 横長。"size": "portrait" のときは build() で 1080×1920 に入れ替える
SIZES = {"landscape": (1920, 1080), "portrait": (1080, 1920)}
# 縦長の安全な範囲（px）。ショート動画アプリは上に検索など、下に説明と操作ボタン、右にボタンの列を重ねるので、
# 大事な文字はこの内側に置く。目安は上15%・下25〜35%・左右10〜15%（公式の決まりではない）
SAFE = {"top": 300, "bottom": 520, "side": 130}
OPEN_SEC = 3.0
SWAP = 0.6  # 場面の入れ替わり（前の場面が出ていく秒数＝次の場面が入る秒数）
OUT = 0.3   # 出ていく場面が消えきるまでの秒数（SWAP より短くして、入ってくる場面と重ならないようにする）
IN_DELAY = 0.25  # 入ってくる場面が動き出すまでの待ち
# 見た目のまとまり。works.json の "theme" で名前を選ぶ（"accents" を書けば差し色だけ上書きできる）
THEMES = {
    "night": {  # 夜：紺の背景に、ぼかした光の玉
        "head": "DelaGothicOne-Regular.ttf", "body": "ZenMaruGothic-Black.ttf",
        "fg": "#f4f4fa", "bg": "radial-gradient(1200px 800px at 20% 10%,#2a2f5a 0%,#0e1020 60%)", "base": "#0e1020",
        "blob1": "#ff8a5c", "blob2": "#5c8aff", "blob_op": ".35",
        "ring": "0 30px 80px rgba(0,0,0,.55),0 0 0 6px var(--c)", "radius": "28px",
        "tag_bg": "rgba(255,255,255,.1)", "badge_fg": "#14162a", "letter": "4px",
        "accents": ["#ff8a5c", "#5cc8ff", "#ffd45c", "#9b8cff", "#5cffb0", "#ff6fae"]},
    "pop": {  # ポップ：明るいクリーム地に、はっきりした色と丸い書体
        "head": "MochiyPopOne-Regular.ttf", "body": "ZenMaruGothic-Black.ttf",
        "fg": "#2a2238", "bg": "radial-gradient(1400px 900px at 80% 0%,#fff1c9 0%,#fff8ee 55%,#ffe9f1 100%)", "base": "#fff8ee",
        "blob1": "#ff7eb6", "blob2": "#6fd3ff", "blob_op": ".30",
        "ring": "0 24px 60px rgba(80,40,90,.25),0 0 0 10px var(--c)", "radius": "40px",
        "tag_bg": "rgba(42,34,56,.06)", "badge_fg": "#ffffff", "letter": "2px",
        "accents": ["#ff5d8f", "#2bb3ff", "#ffb627", "#7c5cff", "#21c47e", "#ff7a3d"]},
    "note": {  # ノート：紙の色の地に、白縁の写真と手書き風の見出し（旅行・日記向け）
        "head": "YuseiMagic-Regular.ttf", "body": "ZenMaruGothic-Black.ttf",
        "fg": "#3b342c", "bg": "linear-gradient(160deg,#f6f0e4 0%,#efe6d4 100%)", "base": "#f3ede2",
        "blob1": "#e0a458", "blob2": "#8fb8a8", "blob_op": ".22",
        "ring": "0 0 0 16px #fffdf8,0 26px 60px rgba(60,40,20,.28)", "radius": "6px",
        "tag_bg": "rgba(59,52,44,.06)", "badge_fg": "#fffdf8", "letter": "2px",
        "accents": ["#c8553d", "#2f6690", "#d99a3a", "#588157", "#8e5572", "#3d7068"]},
}


def theme_of(spec):
    t = spec.get("theme") or "night"
    if t not in THEMES:
        raise SystemExit(f"theme '{t}' がありません（使えるのは {', '.join(THEMES)}）")
    th = dict(THEMES[t])
    if spec.get("accents"):
        th["accents"] = list(spec["accents"])
    return th
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
esc = html.escape


def headline(text, base, box):
    """見出しの HTML と字の大きさ(px)。"\n" で改行でき、いちばん長い行が box の幅に収まるまで字を小さくする。
    幅は全角1字=1em、半角1字=0.75em として、少し余裕をみて見積もる（太い書体は半角も幅が広い）"""
    lines = str(text).split("\n")
    units = max(sum(0.75 if ord(ch) < 0x2000 else 1.0 for ch in ln) for ln in lines) or 1
    size = min(base, int(box * 0.9 / units))
    return "<br>".join(esc(ln) for ln in lines), size


def portrait():
    return W < H


def inner_w(landscape_box):
    """見出しを置ける幅。縦長は安全な範囲の内側"""
    return W - 2 * SAFE["side"] if portrait() else landscape_box


def _path(p):
    return p if os.path.isabs(p) else os.path.join(ANIM, p)


def _kind(p):
    ext = os.path.splitext(p)[1].lower()
    return "video" if ext in VIDEO_EXT else ("gif" if ext == ".gif" else "image")


def _probe_sec(p):
    """動画の長さ（秒）。読めなければ None。"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", _path(p)],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


class Page:
    def __init__(self, page):
        self.page = page
        self.assets = os.path.join(page, "assets")
        self.comps = os.path.join(page, "compositions")
        os.makedirs(self.assets, exist_ok=True)
        os.makedirs(self.comps, exist_ok=True)
        self.hosts = []      # index.html に置く場面の枠
        self.theme = None
        self.voiced = []     # 元の音を鳴らす場面の (始まり, 終わり)。BGM をその間だけ下げる
        self.t = 0.0

    def copy(self, src, name):
        shutil.copy(_path(src), os.path.join(self.assets, name))
        return "assets/" + name

    def scene(self, sid, start, dur, body, js, cls=""):
        """場面1つを compositions/<sid>.html に書き、index.html 側の枠を覚えておく。
        body と js の中の時刻は、場面の頭を 0 とした秒数。"""
        doc = f'''<template id="{sid}-template">
<div data-composition-id="{sid}" data-width="{W}" data-height="{H}" class="scene {cls}">
{body}
<script>
(() => {{
  const tl = gsap.timeline({{ paused: true }});
{chr(10).join("  " + x for x in js)}
  window.__timelines["{sid}"] = tl;
}})();
</script>
</div>
</template>
'''
        open(os.path.join(self.comps, sid + ".html"), "w", encoding="utf-8").write(doc)
        track = 1 + len(self.hosts) % 2  # 重なる場面は別の段に置く（エディタでの見え方だけ）
        self.hosts.append(f'<div id="host-{sid}" class="host" data-composition-id="{sid}" '
                          f'data-composition-src="compositions/{sid}.html" data-start="{start:.2f}" '
                          f'data-duration="{dur:.2f}" data-track-index="{track}"></div>')


def opening(pg, spec):
    d = OPEN_SEC + SWAP
    t_html, t_size = headline(spec.get("title", "作品紹介"), 104 if portrait() else 150, inner_w(1500))
    body = f'''<div class="open-box"><div id="o-bar" class="bar"></div>
  <h1 id="o-title" style="font-size:{t_size}px">{t_html}</h1>
  <p id="o-sub">{esc(spec.get("subtitle", ""))}</p></div>'''
    js = ['tl.from("#o-bar",{scaleX:0,transformOrigin:"left",duration:0.6,ease:"power3.out"},0.1);',
          'tl.from("#o-title",{y:60,opacity:0,duration:0.7,ease:"back.out(1.6)"},0.3);',
          'tl.from("#o-sub",{y:30,opacity:0,duration:0.6,ease:"power2.out"},0.7);',
          f'tl.to(".open-box",{{x:-260,opacity:0,duration:{OUT},ease:"power2.in"}},{OPEN_SEC:.2f});']
    pg.scene("open", 0, d, body, js)
    pg.t = OPEN_SEC


def card(pg, spec, i, wk):
    sid = f"w{i}"
    src = wk.get("media") or wk["video"]
    kind = _kind(src)
    sec = float(wk.get("sec") or spec.get("card_sec", 7))
    frm = float(wk.get("from", 0))
    if kind == "video":
        total = _probe_sec(src)
        if total is not None and frm + sec + SWAP > total:  # 素材が足りないときは短くする（最後のコマで止まらないように）
            sec = max(2.0, total - frm - SWAP)
    d = sec + SWAP
    a = pg.t
    accents = pg.theme["accents"]
    color = accents[i % len(accents)]
    url = pg.copy(src, sid + os.path.splitext(src)[1].lower())
    if kind == "video":
        sound = ('data-has-audio="true" data-volume="0.9" data-fade-in="0.4" data-fade-out="0.5"'
                 if wk.get("audio") else "muted")
        if wk.get("audio"):
            pg.voiced.append((a, a + d))
        media = (f'<video id="{sid}-m" class="clip media" src="{url}" data-start="0" data-duration="{d:.2f}" '
                 f'data-media-start="{frm:.2f}" data-track-index="0" playsinline {sound}></video>')
    else:
        media = f'<img id="{sid}-m" class="media" src="{url}" alt="" />'
    tags = "".join(f'<span class="tag">{esc(x)}</span>' for x in wk.get("tags", []))
    badge = {"video": "", "gif": '<span class="badge">GIF</span>', "image": '<span class="badge">PHOTO</span>'}[kind]
    num = f"{i + 1:02d}" if len(spec["works"]) > 1 else ""  # 作品が1本だけなら番号は出さない
    body = f'''<div class="card" id="{sid}-card" style="--c:{color}">
  <div class="frame" id="{sid}-frame">{media}{badge}</div>
  <div class="info">
    <div class="num" id="{sid}-num">{num}</div>
    <h2 id="{sid}-title">{esc(wk.get("title", ""))}</h2>
    <p id="{sid}-text">{esc(wk.get("text", ""))}</p>
    <div class="tags" id="{sid}-tags">{tags}</div>
  </div></div>'''
    js = [f'tl.from("#{sid}-frame",{{x:420,opacity:0,rotation:3,duration:{SWAP},ease:"power3.out"}},{IN_DELAY});',
          f'tl.from("#{sid}-num",{{scale:0.3,opacity:0,duration:0.5,ease:"back.out(2)"}},{0.3 + IN_DELAY:.2f});',
          f'tl.from("#{sid}-title",{{y:40,opacity:0,duration:0.5,ease:"power2.out"}},{0.45 + IN_DELAY:.2f});',
          f'tl.from("#{sid}-text",{{y:30,opacity:0,duration:0.5,ease:"power2.out"}},{0.6 + IN_DELAY:.2f});',
          f'tl.from("#{sid}-tags .tag",{{y:20,opacity:0,duration:0.35,stagger:0.08,ease:"back.out(2)"}},{0.8 + IN_DELAY:.2f});',
          f'tl.to("#{sid}-frame",{{scale:{1.02 if portrait() else 1.04},duration:{sec - 1.0:.2f},ease:"none"}},0.8);']
    if kind == "image":  # 写真：ゆっくりズームしながら横に流す
        js.append(f'tl.fromTo("#{sid}-m",{{scale:1.0,xPercent:-3}},{{scale:1.15,xPercent:3,duration:{d:.2f},ease:"none"}},0);')
    js.append(f'tl.to("#{sid}-card",{{x:-300,opacity:0,duration:{OUT},ease:"power2.in"}},{sec:.2f});')
    pg.scene(sid, a, d, body, js, cls="scene-card")
    pg.t = a + sec


def gallery(pg, spec):
    g = spec.get("gallery") or {}
    imgs = g.get("images") or []
    if not imgs:
        return
    sec = float(g.get("sec", 5))
    d = sec + SWAP
    a = pg.t
    cols = min(len(imgs), 4)
    cells = "".join(f'<div class="cell"><img src="{pg.copy(p, f"g{k}{os.path.splitext(p)[1].lower()}")}" alt="" /></div>'
                    for k, p in enumerate(imgs))
    body = f'''<div class="gal-box" id="gal-box"><h2 id="g-title">{esc(g.get("title", "ギャラリー"))}</h2>
  <div class="grid" style="grid-template-columns:repeat({cols},1fr)">{cells}</div></div>'''
    js = [f'tl.from("#g-title",{{y:40,opacity:0,duration:0.5,ease:"power2.out"}},{SWAP:.2f});',  # 前の場面が出ていってから
          'tl.from("#gal-box .cell",{scale:0.6,opacity:0,rotation:function(k){return (k%2?1:-1)*6},'
          f'duration:0.5,stagger:0.15,ease:"back.out(1.8)"}},{SWAP + 0.2:.2f});',
          f'tl.to("#gal-box",{{opacity:0,y:-40,duration:{OUT},ease:"power2.in"}},{sec:.2f});']
    pg.scene("gal", a, d, body, js)
    pg.t = a + sec


def ending(pg, spec):
    e = spec.get("ending") or {}
    sec = float(e.get("sec", 3))
    credit = spec.get("credit") or ""
    e_html, e_size = headline(e.get("text", "ありがとうございました"), 80 if portrait() else 110, inner_w(1760))
    body = f'''<div class="end-box" id="end-box"><h1 id="e-text" style="font-size:{e_size}px">{e_html}</h1>
  {f'<p id="e-credit">{esc(credit)}</p>' if credit else ''}</div>'''
    js = [f'tl.from("#e-text",{{scale:0.8,opacity:0,duration:0.7,ease:"back.out(1.6)"}},{SWAP * 0.5:.2f});']
    if credit:
        js.append(f'tl.from("#e-credit",{{opacity:0,y:20,duration:0.5}},{SWAP * 0.5 + 0.5:.2f});')
    js.append(f'tl.to("#end-box",{{opacity:0,duration:0.5}},{sec - 0.5:.2f});')
    pg.scene("end", pg.t, sec, body, js)
    pg.t += sec


def bgm_tag(pg, spec, total):
    """BGM を1曲、全体に敷く <audio>。元の音を鳴らす場面の間は duck 倍まで下げる。
    "bgm": {"file": "sounds\\bgm\\x.mp3", "from": 0, "volume": 0.35, "duck": 0.25, "fade_in": 1, "fade_out": 2}"""
    b = spec.get("bgm")
    if not b:
        return ""
    if isinstance(b, str):
        b = {"file": b}
    src = b["file"]
    url = pg.copy(src, "bgm" + os.path.splitext(src)[1].lower())
    frm = float(b.get("from", 0))
    length = _probe_sec(src)
    loop = " loop" if length is not None and length - frm < total else ""  # 曲が短いときは頭に戻ってくり返す
    duck, ramp = float(b.get("duck", 0.25)), 0.4
    pts = [{"t": 0, "v": 1}]
    for s0, s1 in pg.voiced:
        pts += [{"t": round(max(0.0, s0 - ramp), 2), "v": 1}, {"t": round(s0 + 0.2, 2), "v": duck},
                {"t": round(s1 - 0.3, 2), "v": duck}, {"t": round(s1 + ramp - 0.3, 2), "v": 1}]
    auto = html.escape(json.dumps({"version": 1, "lanes": [{"target": "volume", "points": pts}]}), quote=True)
    return (f'<audio id="bgm" class="clip" src="{url}" data-start="0" data-duration="{total:.2f}" '
            f'data-media-start="{frm:.2f}" data-volume="{float(b.get("volume", 0.35))}" '
            f'data-fade-in="{float(b.get("fade_in", 1.0))}" data-fade-out="{float(b.get("fade_out", 2.0))}" '
            f'data-track-index="9" data-automation="{auto}"{loop}></audio>')


CSS = """@font-face{font-family:'sc_head';src:url('./%(head)s');}
@font-face{font-family:'sc_body';src:url('./%(body)s');}
html,body{margin:0;background:%(base)s;}
#root{position:relative;width:%(W)dpx;height:%(H)dpx;overflow:hidden;font-family:'sc_body',sans-serif;color:%(fg)s;
  background:%(bg)s;}
.blob{position:absolute;border-radius:50%%;filter:blur(80px);opacity:%(blob_op)s;}
#b1{width:700px;height:700px;background:%(blob1)s;left:-200px;top:500px;}
#b2{width:600px;height:600px;background:%(blob2)s;left:1400px;top:-200px;}
.host{position:absolute;inset:0;}
.scene{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;}
.open-box{width:1500px;}
.bar{height:14px;width:420px;background:linear-gradient(90deg,%(a0)s,%(a2)s);border-radius:7px;margin-bottom:36px;}
h1{font-family:'sc_head',sans-serif;font-weight:400;font-size:150px;margin:0;letter-spacing:%(letter)s;}
#o-sub{font-size:52px;margin:28px 0 0;opacity:.85;}
.card{display:flex;align-items:center;gap:70px;width:1760px;}
.frame{position:relative;width:1120px;height:630px;border-radius:%(radius)s;overflow:hidden;flex:none;background:#000;
  box-shadow:%(ring)s;}
.media{width:100%%;height:100%%;object-fit:cover;display:block;}
.badge{position:absolute;right:22px;top:22px;font-family:'sc_head',sans-serif;font-size:30px;padding:6px 18px;
  border-radius:12px;background:var(--c);color:%(badge_fg)s;}
.info{flex:1;}
.num{font-family:'sc_head',sans-serif;font-size:120px;color:var(--c);line-height:1;}
h2{font-family:'sc_head',sans-serif;font-weight:400;font-size:76px;margin:18px 0 22px;line-height:1.15;}
.info p{font-size:40px;line-height:1.5;margin:0 0 34px;opacity:.9;}
.tags{display:flex;flex-wrap:wrap;gap:14px;}
.tag{display:inline-block;font-size:30px;padding:8px 22px;border-radius:999px;background:%(tag_bg)s;
  border:3px solid var(--c);}
.gal-box{width:1760px;text-align:center;}
.grid{display:grid;width:1760px;gap:36px;margin-top:40px;}
.cell{border-radius:%(radius)s;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,.35);background:#000;aspect-ratio:16/9;}
.cell img{width:100%%;height:100%%;object-fit:cover;display:block;}
.end-box{text-align:center;}
#e-text{font-size:110px;}
#e-credit{font-size:40px;margin-top:30px;opacity:.8;}
"""


PORTRAIT_CSS = """/* 縦長：安全な範囲の内側に収める。カードは上寄せで、動画の左上に番号を重ねる */
#b1{left:-300px;top:1300px;}
#b2{left:500px;top:-250px;}
.scene{box-sizing:border-box;padding:%(top)dpx %(side)dpx %(bottom)dpx;}
.open-box{width:%(inner)dpx;margin-top:-120px;}
.end-box{margin-top:-120px;}
h1{font-size:104px;letter-spacing:2px;}
#o-sub{font-size:44px;}
.card{position:relative;flex-direction:column;align-items:flex-start;gap:40px;width:%(inner)dpx;}
.frame{width:%(inner)dpx;height:%(frame_h)dpx;}
.info{flex:none;width:%(inner)dpx;}
.num{position:absolute;left:18px;top:16px;z-index:2;font-size:76px;padding:6px 20px 10px;border-radius:18px;
  background:rgba(10,10,20,.72);}
h2{font-size:66px;margin:0 0 20px;}
.info p{font-size:38px;margin:0 0 28px;}
.tag{font-size:28px;}
.gal-box{width:%(inner)dpx;}
.grid{width:%(inner)dpx;grid-template-columns:repeat(2,1fr)!important;gap:24px;}
#e-text{font-size:80px;}
"""

SAFE_GUIDE = """<div id="safe-guide" style="position:absolute;left:%(side)dpx;top:%(top)dpx;width:%(gw)dpx;height:%(gh)dpx;
  outline:4px dashed rgba(255,50,50,.9);pointer-events:none;z-index:99;"></div>"""


def build(spec, page):
    """page に index.html と compositions/*.html を書く。返り値は全体の秒数。"""
    global W, H
    size = spec.get("size") or "landscape"
    if size not in SIZES:
        raise SystemExit(f"size '{size}' がありません（使えるのは {', '.join(SIZES)}）")
    W, H = SIZES[size]
    th = theme_of(spec)
    for k in ("head", "body"):
        shutil.copy(os.path.join(FONT_DIR, th[k]), page)
    shutil.copy(GSAP, page)
    pg = Page(page)
    pg.theme = th
    opening(pg, spec)
    for i, wk in enumerate(spec.get("works", [])):
        card(pg, spec, i, wk)
    gallery(pg, spec)
    ending(pg, spec)
    total = pg.t
    css = CSS % dict(th, W=W, H=H, a0=th["accents"][0], a2=th["accents"][2 % len(th["accents"])])
    guide = ""
    if size == "portrait":
        inner = W - 2 * SAFE["side"]
        css += PORTRAIT_CSS % dict(SAFE, inner=inner, frame_h=round(inner * 9 / 16))
        if spec.get("safe_guide"):  # 確かめ用：安全な範囲の線を重ねる
            guide = SAFE_GUIDE % dict(SAFE, gw=inner, gh=H - SAFE["top"] - SAFE["bottom"])
    elif spec.get("safe_guide"):
        print("note: --safe-guide は縦長のときだけ線を出します")
    doc = f"""<!doctype html>
<html lang="ja"><head><meta charset="UTF-8" />
<meta name="viewport" content="width={W}, height={H}" />
<script src="./gsap.min.js"></script>
<style>
{css}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{total:.2f}" data-width="{W}" data-height="{H}">
<div class="blob" id="b1"></div><div class="blob" id="b2"></div>
{chr(10).join(pg.hosts)}
{bgm_tag(pg, spec, total)}
{guide}
</div>
<script>
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{ paused: true }});
tl.to("#b1",{{x:500,y:-300,duration:{total:.2f},ease:"sine.inOut"}},0);
tl.to("#b2",{{x:-600,y:400,duration:{total:.2f},ease:"sine.inOut"}},0);
window.__timelines.main = tl;
</script></body></html>
"""
    open(os.path.join(page, "index.html"), "w", encoding="utf-8").write(doc)
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("works")
    ap.add_argument("--name", help="書き出しの名前（既定：works.json のファイル名）")
    ap.add_argument("--theme", choices=list(THEMES), help="見た目（works.json の theme より優先）")
    ap.add_argument("--portrait", action="store_true", help="縦長（1080×1920）で書き出す（works.json の size より優先）")
    ap.add_argument("--safe-guide", action="store_true", help="縦長で、安全な範囲の線を重ねて書き出す（確かめ用）")
    ap.add_argument("--preview", action="store_true", help="書き出さず、ブラウザで見る（hyperframes preview）")
    a = ap.parse_args()
    spec = json.load(open(a.works, encoding="utf-8"))
    if a.theme:
        spec["theme"] = a.theme
    if a.portrait:
        spec["size"] = "portrait"
    if a.safe_guide:
        spec["safe_guide"] = True
    name = a.name or os.path.splitext(os.path.basename(a.works))[0]
    out = os.path.join(ANIM, "runs", "showcase_" + name)
    page = os.path.join(out, "page")
    if os.path.isdir(page):  # 前回の場面ファイルが残らないように、作業フォルダは名前を変えて退避する
        os.rename(page, page + time.strftime("_old%Y%m%d_%H%M%S"))
    os.makedirs(page)
    total = build(spec, page)
    env = dict(os.environ, HYPERFRAMES_NO_TELEMETRY="1", DO_NOT_TRACK="1")
    if a.preview:
        subprocess.run([HF, "preview"], cwd=page, env=env)
        return
    video = os.path.join(out, name + ".mp4")
    t = time.time()
    r = subprocess.run([HF, "render", "--format", "mp4", "--fps", str(FPS), "--output", video], cwd=page, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    sec = time.time() - t
    open(os.path.join(out, "render.log"), "w", encoding="utf-8").write(r.stdout + "\n----\n" + r.stderr)
    if r.returncode != 0 or not os.path.exists(video):
        raise SystemExit(f"hyperframes render failed ({r.returncode}): see {out}\\render.log")
    info = {"video": video, "sec": round(total, 2), "render_sec": round(sec, 1), "bytes": os.path.getsize(video)}
    json.dump(info, open(os.path.join(out, "timing.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    main()
