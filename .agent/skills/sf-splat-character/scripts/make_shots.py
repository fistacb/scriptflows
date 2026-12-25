# make_shots.py - shots.json for the splat character from the MV's shots.json
#   python make_shots.py MV_SHOTS.json TARGET_DIR\character.json OUT.json [normal|anime]
# normal (default): "style" removed -> no toon pass (the splat looks like itself). anime: style kept (toon + outline).
# "character" becomes only the new character's toon section (the old shape_keys mapping must go: the splat has no face_parts).
import json, sys
src, chj, out = sys.argv[1:4]; style = sys.argv[4] if len(sys.argv) > 4 else "normal"
d = json.load(open(src, encoding="utf-8")); ch = json.load(open(chj, encoding="utf-8"))
if style == "normal":
    d.pop("style", None)
d["character"] = {"toon": ch.get("toon", {"no_outline": ["splat_proxy"], "outline_ratio": 0.004})}
json.dump(d, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("SHOTS", out, "style", d.get("style"), "character", d["character"])
