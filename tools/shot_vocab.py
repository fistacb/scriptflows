"""Camera words the planner may choose from (light words: scenery_vocab.py). Shared by script2video.py (schema, system Python)
and camera_rules.py (the rules, inside Blender). To add a word: add it here with its Japanese meaning,
then write its rule in camera_rules.py."""

SHOTS = {
    "follow": "追従。全身が入り、カメラが向きを保ったまま人物について動く（既定）",
    "wide": "引き。カメラは止まり、ショット中に動く範囲ごと全身と周りが入る",
    "medium": "腰から上。人物について動く",
    "closeup": "寄り。顔と肩が入る。頭について動く",
    "pan": "パン。カメラの位置は止まり、向きだけで人物を追う",
    "dolly_in": "寄っていく。全身から腰上までゆっくり近づく",
}
ANGLES = {"front": "正面（既定）", "front_left": "人物の左前40度", "front_right": "人物の右前40度", "back": "後ろ"}
HEIGHTS = {"eye": "目線（既定）", "low": "あおり（下から）", "high": "俯瞰（上から）"}
from scenery_vocab import LIGHTS  # noqa: E402,F401  moved to the scenery layer (2026-10-11); kept for old scripts
