"""Scenery through the plan (system Python, no Blender): story.json -> to_plan -> check_plan -> clip_scenery.

  python tests\\test_scenery_plan.py
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import script2video as V  # noqa: E402
import story_schema as S  # noqa: E402

story = json.load(open(os.path.join(V.ANIM, "inputs", "s2v_phase5", "story.json"), encoding="utf-8"))  # walk 5, stand 2, wave 5, stand 3, bow 3

# 1. a story from before the scenery layer ("light" on the scene) still reads
old = copy.deepcopy(story)
old["scenes"][0]["light"] = "dusk"
plan, _ = S.to_plan(old)
assert plan["scenery"] == {"light": "dusk", "grade": "normal", "air": "clear", "change": []}, plan["scenery"]

# 2. scenery with changes: "when" = beat + sentence + at
new = copy.deepcopy(story)
del new["scenes"][0]["light"]
new["scenes"][0]["scenery"] = {"light": "dusk", "grade": "normal", "air": "mist", "change": [
    {"at": {"beat": "s1b2", "sentence": 1, "at": "start"}, "sec": 4, "light": "night"},
    {"at": {"beat": "s1b3", "sentence": 0, "at": 1.5}, "sec": 2, "air": "fog"},
    {"at": {"beat": "s1b4", "sentence": 0, "at": "end"}, "sec": 0, "grade": "mono"}]}
assert S.validate(new) == [], S.validate(new)
plan, ranges = S.to_plan(new)
assert [c["sentence"] for c in plan["scenery"]["change"]] == [2, 3, 4]
checked, problems = V.check_plan(plan, "right")
assert not problems, problems
sn = V.clip_scenery(checked, 0)
assert (sn["light"], sn["air"]) == ("dusk", "mist")
assert [(c["start"], c["sec"]) for c in sn["change"]] == [(7.0, 4.0), (13.5, 2.0)], sn["change"]  # the cut at 18 s is the clip's end

# 3. a second scene starts with a cut to its own words; a change in another clip is folded in or left out
two = copy.deepcopy(new)
sc2 = copy.deepcopy(two["scenes"][0])
sc2["id"] = "s2"
for b in sc2["beats"]:
    b["id"] = b["id"].replace("s1", "s2")
sc2["scenery"] = {"light": "day", "grade": "sepia", "air": "clear", "change": []}
two["scenes"].append(sc2)
assert S.validate(two) == []
plan, _ = S.to_plan(two)
checked, _ = V.check_plan(plan, "right")
sn = V.clip_scenery(checked, 0)
assert sn["change"][-1] == {"start": 18.0, "sec": 0.0, "light": "day", "grade": "sepia", "air": "clear"}, sn["change"]
saved, V.MAX_CLIP = V.MAX_CLIP, 18.0  # force two clips
checked, _ = V.check_plan(plan, "right")
V.MAX_CLIP = saved
assert len(checked["clips"]) == 2
a, b = V.clip_scenery(checked, 0), V.clip_scenery(checked, 1)
assert len(a["change"]) == 2 and (b["light"], b["grade"], b["air"], b["change"]) == ("day", "sepia", "clear", []), (a, b)

# 4. bad input is reported, not followed
bad = copy.deepcopy(new)
bad["scenes"][0]["scenery"]["change"].append({"at": {"beat": "s9b9", "sentence": 0, "at": "start"}, "sec": 1, "air": "fog"})
bad["scenes"][0]["scenery"]["change"].append({"at": {"beat": "s1b1", "sentence": 3, "at": "start"}, "sec": 1, "air": "fog"})
assert len(S.validate(bad)) == 2, S.validate(bad)
_, problems = V.check_plan({"clips": [{"sentences": [{"text": "A person bows.", "sec": 3}], "light": "noon"}]}, None)
assert any("unknown light" in p for p in problems), problems

# 5. a plan that asks for no scenery gets the default one
plan, _ = S.to_plan(story)
checked, _ = V.check_plan(plan, "right")
sn = V.clip_scenery(checked, 0)
assert not sn["change"] and all(sn[ch] == d for ch, d in V.scenery_vocab.DEFAULT.items()), sn
print("ok: scenery plan tests passed")

# ---------------------------------------------------------------- edits (編集)
import edit_time as T  # noqa: E402

ed = copy.deepcopy(story)
ed["scenes"][0]["edit"] = [
    {"kind": "fade_in", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}, "sec": 1},
    {"kind": "freeze", "at": {"beat": "s1b2", "sentence": 1, "at": 2}, "sec": 2},
    {"kind": "slow", "at": {"beat": "s1b4", "sentence": 0, "at": "start"}, "to": {"beat": "s1b4", "sentence": 0, "at": "end"}},
    {"kind": "fade_out", "at": {"beat": "s1b4", "sentence": 0, "at": "end"}, "sec": 1}]
ed["scenes"][0]["scenery"] = {"light": "dusk", "grade": "normal", "air": "clear", "change": [
    {"at": {"beat": "s1b3", "sentence": 0, "at": "start"}, "sec": 3, "light": "night"}]}
assert S.validate(ed) == [], S.validate(ed)
plan, _ = S.to_plan(ed)
checked, problems = V.check_plan(plan, "right")
assert not problems and len(checked["edit"]) == 4, (problems, checked["edit"])
import tempfile  # noqa: E402
tmp = os.path.join(tempfile.gettempdir(), "test_scenery_plan_shots.json")
spec = V.write_shots(checked, 0, tmp)
# 18 s of motion -> 23 s of video: the freeze at 9 s adds 2 s, the bow (15-18 s) at half speed adds 3 s
assert spec["edit"]["time_map"] == [[0.0, 0.0], [9.0, 9.0], [11.0, 9.0], [17.0, 15.0], [23.0, 18.0]], spec["edit"]["time_map"]
assert [s["start"] for s in spec["shots"]] == [0.0, 5.0, 7.0, 14.0, 17.0], spec["shots"]  # sentences after the freeze start 2 s later
assert spec["scenery"]["change"] == [{"start": 14.0, "sec": 3.0, "light": "night"}], spec["scenery"]["change"]
assert [(f["kind"], f["start"]) for f in spec["edit"]["fades"]] == [("fade_in", 0.0), ("fade_out", 23.0)]
plain = V.write_shots(checked, 0, tmp, edit=False)  # --no-edit: what the judge loop renders
assert "edit" not in plain and [s["start"] for s in plain["shots"]] == [0.0, 5.0, 7.0, 12.0, 15.0]
k = [tuple(x) for x in spec["edit"]["time_map"]]
assert T.to_src(k, 10.0) == 9.0 and T.to_src(k, 20.0) == 16.5 and T.to_out(k, 16.5) == 20.0
# a slow span across a sentence that is only partly in the clip, and bad input
assert T.build(10, [{"kind": "slow", "start": 8, "end": 14}]) == [(0.0, 0.0), (8.0, 8.0), (12.0, 10.0)]
bad = copy.deepcopy(ed)
bad["scenes"][0]["edit"] += [{"kind": "wipe", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}},
                             {"kind": "slow", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}},
                             {"kind": "freeze", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}}]
assert len(S.validate(bad)) == 3, S.validate(bad)
print("ok: edit plan tests passed")

# ---------------------------------------------------------------- cast states, effects, text
al = copy.deepcopy(story)
sc = al["scenes"][0]
sc["beats"][0]["state"] = "stone"  # the walk (0-5 s) becomes a statue: the pose of 5 s is held for 5 s
sc["effects"] = [{"kind": "unstone", "at": {"beat": "s1b2", "sentence": 0, "at": "start"}},
                 {"kind": "sparkle", "at": {"beat": "s1b2", "sentence": 1, "at": 2}, "sec": 1}]
sc["text"] = [{"kind": "caption", "text": "ようこそ: 100%", "at": {"beat": "s1b3", "sentence": 0, "at": "start"}, "sec": 3}]
sc["edit"] = [{"kind": "freeze", "at": {"beat": "s1b2", "sentence": 1, "at": 2}, "sec": 2}]
assert S.validate(al) == [], S.validate(al)
plan, _ = S.to_plan(al)
checked, problems = V.check_plan(plan, "right")
assert not problems, problems
spec = V.write_shots(checked, 0, tmp, character={"cast": {"exclude_materials": ["eye"]}})
assert spec["edit"]["time_map"] == [[0.0, 0.0], [9.0, 9.0], [11.0, 9.0], [20.0, 18.0]], spec["edit"]["time_map"]
assert spec["edit"]["pose_hold"] == [[0.0, 5.0]]
assert spec["cast"] == {"state": "stone", "change": [{"start": 5.0, "state": "normal"}]}, spec["cast"]
assert spec["character"] == {"cast": {"exclude_materials": ["eye"]}}
assert spec["effects"] == [{"kind": "unstone", "start": 5.0, "sec": 2.0}, {"kind": "sparkle", "start": 9.0, "sec": 1.0}], spec["effects"]  # on the frozen moment
assert spec["text"] == [{"kind": "caption", "text": "ようこそ: 100%", "start": 14.0, "sec": 3.0}], spec["text"]
k = [tuple(x) for x in spec["edit"]["time_map"]]
assert T.hold_pose(spec["edit"]["pose_hold"], T.to_src(k, 2.0)) == 5.0 and T.hold_pose(spec["edit"]["pose_hold"], T.to_src(k, 6.0)) == 6.0
plain = V.write_shots(checked, 0, tmp, edit=False)  # the judge loop: the state shows, the hold, freeze and text do not
assert "edit" not in plain and "text" not in plain and plain["cast"]["change"] == [{"start": 5.0, "state": "normal"}]
bad = copy.deepcopy(al)
bad["scenes"][0]["effects"].append({"kind": "boom", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}})
bad["scenes"][0]["text"].append({"kind": "caption", "text": " ", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}, "sec": 1})
assert len(S.validate(bad)) == 2, S.validate(bad)
print("ok: cast / effects / text plan tests passed")

# ---------------------------------------------------------------- text options (font / effect / pos)
tx = copy.deepcopy(al)
tx["scenes"][0]["text"] = [{"kind": "title", "text": "題", "at": {"beat": "s1b3", "sentence": 0, "at": "start"}, "sec": 2,
                            "font": "mincho", "effect": "typewriter", "pos": "top"},
                           {"kind": "caption", "text": "字", "at": {"beat": "s1b3", "sentence": 0, "at": "start"}, "sec": 2,
                            "font": "comic"}]  # an unknown font is dropped, the text stays
plan, _ = S.to_plan(tx)
checked, problems = V.check_plan(plan, "right")
spec = V.write_shots(checked, 0, tmp)
assert spec["text"] == [{"kind": "title", "text": "題", "font": "mincho", "effect": "typewriter", "pos": "top", "start": 14.0, "sec": 2.0},
                        {"kind": "caption", "text": "字", "start": 14.0, "sec": 2.0}], spec["text"]
print("ok: text option tests passed")

# ---------------------------------------------------------------- stage (舞台)
sg = copy.deepcopy(al)
sg["scenes"][0]["stage"] = {"set": "cave", "props": [
    {"kind": "chest", "at": {"beat": "s1b2", "sentence": 0, "at": "start"}, "where": "front",
     "use": {"beat": "s1b3", "sentence": 0, "at": "start"}},
    {"kind": "pillar", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}, "where": "left"}]}
sc2 = copy.deepcopy(story["scenes"][0])
sc2["id"] = "s2"
for b in sc2["beats"]:
    b["id"] = b["id"].replace("s1", "s2")
sc2["stage"] = {"set": "field", "props": []}
sg["scenes"].append(sc2)
assert S.validate(sg) == [], S.validate(sg)
plan, _ = S.to_plan(sg)
checked, problems = V.check_plan(plan, "right")
assert not problems, problems
spec = V.write_shots(checked, 0, tmp)
# the freeze at 9 s adds 2 s: the second scene starts at 20 s of the video, the chest is used at 12 + 2 = 14 s
assert spec["stage"]["sets"] == [{"start": 0.0, "set": "cave"}, {"start": 20.0, "set": "field"}], spec["stage"]["sets"]
assert spec["stage"]["props"] == [
    {"kind": "chest", "start": 5.0, "where": "front", "from": 0.0, "to": 20.0, "use": 14.0, "sec": 1.2},
    {"kind": "pillar", "start": 0.0, "where": "left", "from": 0.0, "to": 20.0}], spec["stage"]["props"]
plan, _ = S.to_plan(story)  # a story without a stage: nothing is written, the default stays the default
checked, _ = V.check_plan(plan, "right")
assert "stage" not in V.write_shots(checked, 0, tmp)
bad = copy.deepcopy(sg)
bad["scenes"][0]["stage"]["props"].append({"kind": "sofa", "at": {"beat": "s1b1", "sentence": 0, "at": "start"}, "where": "front"})
bad["scenes"][0]["stage"]["props"].append({"kind": "door", "at": {"beat": "s2b1", "sentence": 0, "at": "start"}, "where": "front"})
assert len(S.validate(bad)) == 2, S.validate(bad)  # an unknown kind, and a door whose beat is in another scene
print("ok: stage plan tests passed")
