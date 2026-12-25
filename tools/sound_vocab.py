"""Sound words (音: music under a scene, and sounds at a moment) the planner may choose from.
Shared by story_schema.py / script2video.py (schema) and sound_mix.py (the rules: ffmpeg, after the join).
To add a word: put the file into sounds\\bgm or sounds\\se (and its source into sounds\\出典.md), then add the word
here with its Japanese meaning and its file. Nothing else: sound_mix.py measures a new file's loudness by itself.

Nothing sounds unless the script asks for it: a scene's music is "none" and its sounds are [] by default.
Voices and lip sync are not part of this file yet."""

# 曲: one per scene. The same word in the next scene = the music goes on without starting again.
# The meanings are written from the titles and the composers' pages, not from listening: correct them freely.
BGM = {
    "none": ("音楽なし（既定）。前の場面の曲は止まる", None),
    "cave_glass": ("「玻璃の洞窟」。洞窟の曲（静かな探検、澄んだ雰囲気）", "玻璃の洞窟.mp3"),
    "cave_glow": ("「洞窟の奥で光り輝くもの」。洞窟の曲（奥で何かを見つける、神秘的）", "洞窟の奥で光り輝くもの_M313.mp3"),
    "cave_mystery": ("「謎の洞窟」。洞窟の曲（謎めいた、不安、先が見えない）", "謎の洞窟.mp3"),
    "shine": ("「Shine in the Next Phase」。明るい曲（始まり、紹介、前向きな締め）", "Shine_in_the_Next_Phase.mp3"),
    # made for the script (bgm_gen.py): the file is made from the words of the script's 「BGM：作る（…）」 line
    "gen1": ("台本の「BGM：作る（…）」の1つめの行で作る曲。その行の場面から", None),
    "gen2": ("台本の「BGM：作る（…）」の2つめの行で作る曲", None),
    "gen3": ("台本の「BGM：作る（…）」の3つめの行で作る曲", None),
}
DEFAULT_BGM = "none"
GEN_BGM = ("gen1", "gen2", "gen3")  # their file comes from bgm_gen.ensure, not from sounds\bgm

# 効果音: (meaning, file, span, loudness it is brought to in LUFS)
#   span "once"     the file plays once from the moment (or for "sec" seconds)
#        "sentence" it goes on until the end of that motion sentence, repeating if the file is shorter (footsteps)
#        "scene"    it goes on until the end of the scene, repeating (the sound of a place)
SE = {
    "walk": ("土の上を歩く足音。その動きのあいだ鳴る", "walk-soil1.mp3", "sentence", -26.0),
    "walk_gravel": ("砂利の上を歩く足音。その動きのあいだ鳴る", "walk-gravel1.mp3", "sentence", -26.0),
    "run": ("土の上を走る足音。その動きのあいだ鳴る", "dash-soil1.mp3", "sentence", -24.0),
    "jump": ("ジャンプの踏み切り", "jump1.mp3", "once", -18.0),
    "land": ("着地のドスン", "landing1.mp3", "once", -16.0),
    "fire": ("たき火のぱちぱち。場面の終わりまで鳴る（かがり火、たいまつ）", "fire1.mp3", "scene", -30.0),
    "cave_drip": ("水のしたたる洞窟の響き。場面の終わりまで鳴る", "cave1.mp3", "scene", -32.0),
    "stone_break": ("石が砕ける", "stone-break1.mp3", "once", -16.0),
    "rock_crack": ("岩にひびが入る（石が解ける、石になる）", "rock-crack1.mp3", "once", -18.0),
    "thunder": ("雷の魔法。バリバリという電撃（稲妻、雷）", "magic-electron4.mp3", "once", -16.0),
    "heal": ("回復の魔法。やわらかい光の音（魔法の発動、祝福）", "magic-cure4.mp3", "once", -18.0),
    "shine": ("きらきら輝く。長めのきらめき（光の粒、水晶が光る）", "shine4.mp3", "once", -20.0),
    "kira": ("キラッ。短いきらめき（宝箱が開く、ひらめき、決めの瞬間）", "kira2.mp3", "once", -18.0),
    "ghost": ("幽霊が現れる。ひゅうっという音（半透明になる、不気味な気配）", "ghost1.mp3", "once", -18.0),
    "switch": ("場面の切り替えの音（暗転、場面転換）", "sceneswitch2.mp3", "once", -20.0),
    "title": ("タイトルが出る音（題名、章の名前）", "title1.mp3", "once", -18.0),
}

# 音量: how far from the loudness the word is brought to, in dB
VOLUMES = {"soft": ("小さめ", -8.0), "normal": ("ふつう（既定）", 0.0), "loud": ("大きめ", 6.0)}
DEFAULT_VOLUME = "normal"

VOICE_LUFS = -16.0     # a spoken line (VOICEVOX, script2video.speak) is the loudest thing
DUCK_DB = -9.0         # while a line is spoken the music goes down by this much (0 = no ducking)
DUCK_RAMP = 0.3        # seconds the music takes to go down before a line and to come back after it
DUCK_JOIN = 1.0        # lines closer than this keep the music down in between
BGM_LUFS = -20.0      # music sits under the sounds (-26 at first: 機能紹介5 measured -41 dB mean with "soft", too faint)
BGM_FADE = 1.5         # seconds a track takes to come in, to leave, or to cross into the next one
END_FADE = 2.0         # the music fades out over the last seconds of the video
SE_FADE = 0.3          # a sound that is cut short, or goes on for a span, ends (and a span begins) with this fade
PEAK_DB = -1.0         # no file is made louder than this peak

# 自動: off unless the script has a line 「効果音：自動」, script2video.py gets --auto-se, or a scene says "auto": true.
# Then the moments the other layers already have get a sound; a sound the script gives itself for the same kind
# at the same moment is not doubled. layer -> {its word: sound word}
AUTO = {
    "effects": {"lightning": "thunder", "sparkle": "shine", "unstone": "rock_crack", "petrify": "rock_crack",
                "dust": "land", "spell_charge": "shine", "spell_cast": "heal"},
    "props": {"chest": "kira", "crystal": "shine", "brazier": "fire"},  # at the moment the prop is used
    "text": {"title": "title"},
    "edit": {"dip": "switch"},
    "sets": {"cave": "cave_drip"},  # while the scene is in this place
}
AUTO_CUT = ("shine",)  # long sounds that are cut to the length of what they go with (plus half a second)
AUTO_SPELL ={"thunder": "thunder"}  # spell_cast in this color sounds like this instead
# motion sentences (English, as the motion model gets them): the first pattern found in a sentence gives its sound
AUTO_MOTION = [(r"\b(runs?|running|jogs?|jogging|dashes)\b", "run"), (r"\b(walks?|walking)\b", "walk")]
AUTO_LINE = r"^\s*効果音\s*[:：]\s*(自動|あり)"  # the script line that switches it on
