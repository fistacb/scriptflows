"""Effect words (効果: things that happen at one moment and are over) the planner may choose from.
Shared by story_schema.py / script2video.py (schema) and fx_rules.py (the rules, inside Blender).
To add a word: add it here with its Japanese meaning and how long it lasts when the script gives no "sec",
then write its rule in fx_rules.py."""

EFFECTS = {
    "unstone": "固まった姿が解ける。足元から上へ、石や模型の色が元の色に戻っていく（石像 stone や模型 plamo のビートの次のビートの頭に置く。変身して動き出す場面）",
    "petrify": "固まる。足元から上へ、石や模型に変わっていく（石像 stone や模型 plamo になるビートの頭に置く）",
    "lightning": "稲妻。青白い光が2回またたく（雷、不吉な知らせ、衝撃の瞬間）",
    "flash": "白フラッシュ。画面全体が一瞬白く飛ぶ（爆発、変身の瞬間、場面の強い切り替え）",
    "sparkle": "光の粒。人物のまわりを小さな光が舞い上がる（魔法、喜び、回復、宝物を見つけた）",
    "bubbles": "泡。人物のまわりから丸い泡がゆれながら上がっていく（水の中。息を吐く、泳ぐ、泡が出る。\"size\": \"large\" でたくさん）",
    "dust": "土煙。足元から土ぼこりが広がって消える（着地、踏み込み、急停止）",
    "spell_charge": "呪文の溜め。足元に属性の色の魔法陣が回りながら現れ、手元へ光の粒が集まる（詠唱のあいだ。--spells を付けると呪文の文に自動で付くので、ふだんは選ばない。台本が「魔法陣」と書いたときだけ）",
    "spell_cast": "呪文の発動。属性の色のフラッシュと、手元から前へ飛ぶ光の玉（詠唱の終わり。--spells を付けると自動で付くので、ふだんは選ばない。台本が「光の玉を放つ」と書いたときだけ）",
    "impact": "着弾の爆発。当たった所で、芯が白く外が属性の色の火の玉がふくらんで散り、火花と土煙と輪の衝撃波が出る（魔法や攻撃が当たった、爆発した。直前に spell_cast があればその玉が落ちた所、なければ人物の前。--spells を付けると呪文に自動で付く）",
    "transform": "変身。キャラ（スプラットのキャラ）が別の姿に入れ替わる。\"into\" に変身後の姿の名前（assets フォルダの transform の中の名前）、\"theme\" に入れ替わり方（台本が「光って変身する」「溶けて変わる」「ぬるっと着替える」などと書いたとき。変身のあとは次の場面以降もその姿のまま）",
    "shatter": "地面が砕ける。当たった所の地面が割れて破片が跳ね上がり、落ちて、えぐれた跡が残る（台本が「地面が割れる」「大地が砕ける」などと書いたときだけ。場所は impact と同じ）",
}
SEC = {"unstone": 2.0, "petrify": 2.0, "lightning": 0.6, "flash": 0.4, "sparkle": 2.5, "bubbles": 3.0, "dust": 1.2,
       "spell_charge": 3.0, "spell_cast": 0.9, "impact": 1.0, "shatter": 1.5,
       "transform": 1.5}

# The spell words (spell_charge, spell_cast) and impact take a color and a size, shatter a size. spell_rules.py picks
# them from the incantation; a script or a story may also give them by hand ("color": "ice", "size": "large").
# impact and shatter happen where the spell_cast before them came down (fx_rules.hits), else in front of the character.
COLORS = {  # element -> (Japanese meaning, the color it glows in)
    "fire": ("炎（赤橙）", (1.0, 0.25, 0.04)),
    "ice": ("氷（水色）", (0.3, 0.85, 1.0)),
    "thunder": ("雷（青白）", (0.3, 0.5, 1.0)),
    "holy": ("光・聖（金）", (1.0, 0.76, 0.2)),
    "dark": ("闇（紫）", (0.5, 0.1, 0.9)),
    "wind": ("風（緑）", (0.25, 1.0, 0.4)),
    "earth": ("土（茶）", (0.6, 0.33, 0.1)),
    "arcane": ("属性なし（白っぽい青紫）", (0.76, 0.66, 1.0)),
}
SIZES = {"small": "小", "medium": "中", "large": "大"}
DEFAULT_COLOR, DEFAULT_SIZE = "arcane", "medium"
OPTIONS = {"color": {k: v[0] for k, v in COLORS.items()}, "size": SIZES}  # option -> {word: Japanese meaning}

# transform takes "into" (the after form: a folder name in assets/transform) and "theme" (how the forms swap).
# THEMES is not in OPTIONS: OPTIONS are the spell words' color / size.
THEMES = {
    "flash": "白い光で隠して一瞬で入れ替わる（光って変身する、ぱっと変わる）",
    "dissolve": "光る境目が足元から頭へ上がり、溶けるように入れ替わる（溶けて変わる、光に包まれて変わる）",
    "morph": "腰から波のように、形と色がつながったまま変わっていく（ぬるっと変わる、ぬるっと着替える、じわじわ変わる）",
}
DEFAULT_THEME = "dissolve"
TRANSFORM_KEYS = ("into", "theme")
