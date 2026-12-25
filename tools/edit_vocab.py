"""Edit words (編集: how pictures join, and how time runs) the planner may choose from.
Shared by story_schema.py / script2video.py (schema) and the rules: edit_time.py (the time words, system Python)
and edit_rules.py (the fade words, inside Blender). To add a word: add it here with its Japanese meaning,
then write its rule in one of the two. They are compared with this list when they start."""

# つなぎ: at one moment ("at"), lasting "sec" seconds
FADES = {
    "fade_in": "明転。その瞬間から sec 秒かけて、黒い画面から絵が現れる（動画の始まり、暗転のあとの場面の頭。最初の文の start に置く）",
    "fade_out": "暗転。その瞬間に真っ黒になるよう sec 秒前から暗くなり、次の fade_in まで黒いまま（動画の終わり、場面の締め。最後の文の end に置く）",
    "dip": "暗転でつなぐ。その瞬間を真ん中に、sec 秒で黒くなって戻る（時間の経過、場面の変わり目）",
}
# 時間: change how long the motion takes on screen (everything after it moves later or earlier)
TIMES = {
    "freeze": "止める。その瞬間のポーズのまま sec 秒止まる（驚き、見得、時間が止まる）",
    "slow": "スロー。at から to までを半分の速さで見せる（決めの動き、ジャンプの頂点）",
    "fast": "早回し。at から to までを2倍の速さで見せる（長い移動を縮める）",
}
EDITS = {**FADES, **TIMES}
SPANS = ("slow", "fast")  # these need "to"; the others need "sec"
DEFAULT_SEC = 1.0
