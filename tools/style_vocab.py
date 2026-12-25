"""Look words (画風: how the whole video is drawn). One word for the whole video, not per scene, and no LLM chooses it:
the script says it in one line 「画風：アニメ」 (read here, like 「呪文エフェクト：あり」), or script2video.py --style,
or story.json "style" (direct.py --set style=anime).
Shared by story_schema.py / script2video.py / direct.py / vocab_doc.py and style_rules.py (the rules, inside Blender).
To add a word: add it here with its Japanese meaning and the script words that call it, then write its rule in
style_rules.py."""
import re

STYLES = {
    "normal": "そのまま（既定）。今までの見た目",
    "anime": "アニメ調。影は2段（くっきり明るい面と影の面）、体のまわりに黒い輪郭線、動きは2コマ打ち（1秒12枚。カメラはなめらかなまま）",
}
DEFAULT = "normal"
# the script line: 「画風：アニメ」. The words after the colon that call each look
WORDS = {
    "anime": ("アニメ", "アニメ調", "アニメ風", "トゥーン", "セル", "セルルック", "anime", "toon"),
    "normal": ("ふつう", "普通", "通常", "そのまま", "なし", "normal"),
}
LINE = re.compile(r"^\s*画風\s*[:：]\s*(\S+)", re.M)


def from_script(script):
    """The look the script asks for in its 画風 line, or None when it has no such line (or an unknown word)."""
    m = LINE.search(script or "")
    if not m:
        return None
    w = m.group(1).strip().rstrip("。.")
    return next((k for k, ws in WORDS.items() if w in ws or w.lower() in ws), None)
