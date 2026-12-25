"""Scenery words (情景: the state a scene stays in) the planner may choose from. Shared by story_schema.py /
script2video.py (schema, system Python) and scenery_rules.py (the rules, inside Blender).
To add a word: add it here with its Japanese meaning (the structuring model reads the meaning, so say when a
script calls for it), then write its rule in scenery_rules.py. The two are compared when the rules start."""

LIGHTS = {
    "keep": "舞台のもとの明かりのまま（既定）。前の場面の明かりを続けたいときは keep ではなく、その語をもう一度書く",
    "day": "昼。白っぽい太陽と明るい空",
    "dusk": "夕方。低いオレンジの太陽",
    "night": "夜。弱い青の月明かり",
    "dramatic": "劇的。横からの強い光と後ろからの縁取り、周りは暗い",
}
# 色味: laid over the finished picture (compositor), no material is touched
GRADES = {
    "normal": "そのまま（既定）",
    "warm": "暖色。全体を少しオレンジに寄せる（ぬくもり、安心、夕暮れの余韻）",
    "cool": "寒色。全体を青に寄せて少し色を抜く（冷たさ、不安、静けさ）",
    "sea": "海の色。赤を落として青緑に寄せる（水の中の場面。空気 water といっしょに選ぶ）",
    "sepia": "セピア。色を抜いて茶色に染める（昔の記憶、古い写真）",
    "mono": "モノクロ。色を完全に抜く（回想、時間が止まった感じ）",
}
# 空気: what hangs in the air
AIRS = {
    "clear": "何もない（既定）",
    "mist": "薄いもや。遠くがかすみ、明かりのまわりがぼんやり光る",
    "fog": "濃い霧。少し離れた物が霧に沈む",
    "water": "海の中・水の中。青くかすみ、上から光の筋が差す（夜は筋が弱くなる）。色味は sea を選ぶ",
}
CHANNELS = {"light": LIGHTS, "grade": GRADES, "air": AIRS}
DEFAULT = {"light": "keep", "grade": "normal", "air": "clear"}
