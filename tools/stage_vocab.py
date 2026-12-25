"""Stage words (舞台: where a scene is, what stands there, and what changes when used) the planner may choose from.
Shared by story_schema.py / script2video.py (schema) and stage_rules.py (the rules, inside Blender).
To add a word: add it here with its Japanese meaning, then write its rule in stage_rules.py."""

# 場所: built along the way the character walks in that scene, so it never walks out of it
SETS = {
    "keep": "キャラのファイルに入っている舞台のまま（既定）。長く歩くと舞台の外に出る",
    "cave": "洞窟。暗い土の床、両脇に岩と石筍、奥は大きな岩の壁",
    "field": "草原。緑の地面、まばらな草と小さな岩、遠くに木",
    "forest": "森。木に囲まれた道、下草",
    "room": "石造りの部屋。石の床、四方の壁、隅に柱",
    "seabed": "海底。白っぽい砂の床、まばらな岩と揺れない海藻、遠くに大きな岩（水の中の見え方は 情景の空気 water で付ける。海底の場面では必ず両方を選ぶ）",
    "empty": "何もない場所。平らな灰色の床だけ（説明、抽象的な場面）",
}
# 置く物: stands where the character is at the moment "at", on the side "where"
PROPS = {
    "door": "扉。枠つきの木の扉。使うと開く",
    "chest": "宝箱。使うとふたが開いて、中が金色に光る",
    "brazier": "かがり火。台の上の火皿。使うと火がつく（最初は消えている）",
    "crystal": "水晶。大きな結晶。使うと光りだす",
    "pillar": "石の柱。動かない",
    "rock": "大きな岩。動かない",
}
WHERE = {
    "front": "人物の正面（既定）", "front_left": "左前", "front_right": "右前",
    "left": "左", "right": "右", "behind": "後ろ",
}
# what the camera does while a prop changes
SHOW = {
    "auto": "カメラが少し引いて、人物と物の両方を画面に入れる（既定）",
    "stay": "カメラは動かさない。画面の端や外で変わってよい（さりげなく見せる、気づかせない演出）",
}
USE_SEC = {"door": 1.5, "chest": 1.2, "brazier": 0.6, "crystal": 1.5, "pillar": 0.0, "rock": 0.0}
DEFAULT_SET, DEFAULT_WHERE = "keep", "front"
