"""Cast state words (キャストの材質の状態: what the character is made of during a beat) the planner may choose from.
Shared by story_schema.py / script2video.py (schema) and cast_rules.py (the rules, inside Blender).
To add a word: add it here with its Japanese meaning, then write its rule in cast_rules.py."""

STATES = {
    "normal": "そのまま（既定）",
    "stone": "石像。全身が石になり、その間は動かない（動き出す瞬間のポーズで固まっている）。持っている明かりも消える",
    "plamo": "プラモデル風。全身が成形色（明るい灰色）のつやのあるプラスチックになり、その間は動かない（模型、フィギュア、おもちゃの姿）。持っている明かりも消える",
    "ghost": "半透明。体が透けて向こうが見える（幽霊、回想の中の人物、消えかけ）",
    "glow": "光をまとう。体が内側から淡く光る（力がみなぎる、魔法、祝福）",
}
DEFAULT = "normal"
HOLD_STILL = ("stone", "plamo")  # in these states the motion is held: the time map shows the beat's last pose for its whole length

# How the held item is gripped during a beat (持ち方, 2026-10-23). Rules: retarget_kimodo.py (two_hands: character.json
# "items"[].two_hands names the second hand's grip point and IK switch). A character without it ignores the word.
GRIPS = {
    "one_hand": "片手で持つ（既定）。持ち物は持っている手だけで持つ",
    "two_hands": "両手で持つ。もう片方の手も持ち物の柄を握る（槍や剣を両手で構える、突く、振り下ろす）",
}
GRIP_DEFAULT = "one_hand"

# A way of moving that is computed on the rig instead of generated (動き方). Rules: retarget_kimodo.py (--swim).
# The beat's motion sentence stays "A person stands still."; the word replaces what the body does during the beat.
MOVES = {
    "none": "動きの文のとおりに動く（既定）",
    "swim": "泳ぐ。体を前に倒し、両手で水をかいて、足でけって、向いている方向へすーっと進む（泳いでくる、泳いで離れる）",
}
MOVE_DEFAULT = "none"
