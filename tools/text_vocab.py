"""Text words (文字: words laid over the finished video) the planner may choose from.
Shared by story_schema.py / script2video.py (schema) and the rules: text_overlay.py (ffmpeg drawtext, after the
render) and lyric_ass.py (letters that move one by one: an ASS file burnt in by the same ffmpeg call).
To add a word: add it here with its Japanese meaning, then write its rule in one of the two.

A text has a kind (what it is: size, decoration and its usual place) and, only when the script asks for them,
a font, an effect (how it appears as a whole), a pos (where it stands instead of the kind's usual place),
a motion (how its letters come in one by one) and a look (colors, outline and glow).
A text of the kind "lyric", or any text with a motion or a look, is drawn letter by letter (lyric_ass.py);
the others are drawn as one piece (text_overlay.py)."""

TEXTS = {
    "caption": "字幕。画面の下中央に出す（セリフ、ナレーション）",
    "title": "タイトル。画面の中央に大きく出す（題名、章の名前、決めの一言）",
    "place": "場所と時間の表示。画面の左上に小さく出す（「地下迷宮 入口」「三日後」など）",
    "lyric": "歌詞・飾り文字。1文字ずつ動きながら、画面の下中央に大きめに出す（歌詞、MV、決めゼリフ、リリックモーション）",
}
FONTS = {
    "gothic": "ゴシック体の太字（既定）。はっきり読める",
    "mincho": "明朝体。落ち着いた、物語らしい、古風な感じ",
    "kyokasho": "教科書体。手書きに近い、やわらかい、子ども向けの感じ",
    "thin": "細いゴシック体。静か、上品、控えめ",
    "dela": "極太の飾りゴシック。力強い、サビ、決めの言葉",
    "mochiy": "丸くて太いポップ体。かわいい、元気",
    "zenmaru": "太い丸ゴシック。やさしい、読みやすい（歌詞の既定）",
    "yusei": "マーカーで書いたような手書き。親しみ、つぶやき",
    "rocknroll": "角の丸いロック調。軽快、アップテンポ",
}
EFFECTS = {
    "fade": "ふわっと現れて、ふわっと消える（既定）",
    "cut": "ぱっと出て、ぱっと消える",
    "slide_up": "下からせり上がって現れる",
    "typewriter": "1文字ずつ打たれるように現れる（手紙、記録、ナレーション）",
    "shake": "小刻みに震える（怒り、衝撃、叫び）",
}
POSITIONS = {
    "default": "その種類のいつもの場所（既定）",
    "top": "上の中央", "center": "中央", "bottom": "下の中央",
    "top_left": "左上", "top_right": "右上", "bottom_left": "左下", "bottom_right": "右下",
    "right": "右側に縦書き（1文字ずつ動く文字のとき。ほかは右の中ほど）",
    "left": "左側に縦書き（1文字ずつ動く文字のとき。ほかは左の中ほど）",
}
# 動き: how the letters come in, one by one. A spoken line's letters come in as the voice says them.
MOTIONS = {
    "pop": "ポン。1文字ずつ、ふくらんで少しはみ出してから戻る（歌詞の既定。元気、かわいい）",
    "drop": "落ちる。1文字ずつ上から落ちてきて、着地で少しつぶれる（コミカル、弾む）",
    "rise": "浮かぶ。1文字ずつ、下からぼやけて上がってきて はっきりする（静か、しみじみ）",
    "spin": "回る。1文字ずつ、くるっと回りながら現れる（にぎやか）",
    "type": "打つ。1文字ずつ、ぱっと出る（淡々と、語り）",
    "wipe": "なぞる。行は最初から薄く出ていて、歌われた文字から色がつく（カラオケ）",
    "zoom": "ドン。行ごと、大きくぼやけた所から一気に縮んで決まる（サビの頭、決めの一言）",
    "wave": "波。行ごと出て、文字が順番にぴょこっと跳ねる（楽しい、ゆれる）",
}
# 見た目: colors, outline and glow
LOOKS = {
    "white": "白い文字に黒い縁（歌詞の既定）。どの絵にも乗る",
    "candy": "白にピンクの縁と光、ところどころ黄色。かわいい、明るい曲",
    "neon": "水色に光るネオン。夜、クール",
    "sunset": "夕焼けの橙の縁と光。あたたかい、しみじみ",
    "ink": "黒い文字に白い縁、ところどころ赤。強い言葉、明るい絵の上",
}
OPTIONS = {"font": FONTS, "effect": EFFECTS, "pos": POSITIONS, "motion": MOTIONS, "look": LOOKS}
DEFAULTS = {"font": "gothic", "effect": "fade", "pos": "default", "motion": "pop", "look": "white"}
LYRIC_FONT = "zenmaru"  # the font of a letter-by-letter text that names none
DEFAULT_SEC = 3.0


def by_letter(item):
    """Is this text drawn letter by letter (lyric_ass.py)?"""
    return item.get("kind") == "lyric" or item.get("motion") in MOTIONS or item.get("look") in LOOKS
