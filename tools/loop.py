"""Script -> story.json -> generate -> judge -> fix, with a cap on rounds.

  python loop.py 台本.txt --name NAME [--story story.json] [--rounds 2] [--tmr] [--images]
                 [--character character.json] [--model sonnet] [--allow-new] [--target TARGET.blend]
(script2video.py --judge N runs this and copies the best round's video to runs\\NAME\\NAME.mp4)
Stops before a round whose plan has sentences that are not encoded yet, unless --allow-new.

Each round is a normal script2video.py run (runs\\NAME_r0, NAME_r1, ...), so script2video.py itself is
not changed. After each round judge.py decides per beat:
  generation      -> the fixed step (text / seconds / seed / holding the hips) goes into the next round's plan
  interpretation  -> structure.py --rebeat rewrites only those beats (upper model), next round uses them
  correction      -> reported (post-process rules), not regenerated
The round with the most passed beats is copied to runs\\NAME\\best.txt. loop.json has every round,
cost.json the claude -p calls of the run (structuring, image judging, rewrites) with their cost estimates.
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import judge as J  # noqa: E402
import llm  # noqa: E402
import story_schema as S  # noqa: E402
import post_spec as post_spec_rules  # noqa: E402
import structure  # noqa: E402
from script2video import DEFAULT_TARGET, ITEM_HAND, cached  # noqa: E402  same cache-key rule as kgen_cached.py

import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
ANIM = P.ANIM
TOOLS = P.TOOLS
VENV_PY = P.VENV_PY
KIMODO_ENV = {"HF_HOME": P.HF_HOME, "TEXT_ENCODER_DEVICE": "cpu", "PYTHONIOENCODING": "utf-8",
              "EMB_AUTO_SYNC": "0"}


def sh(cmd, log, env=None):
    with open(log, "a", encoding="utf-8") as f:
        f.write("\n== " + " ".join(cmd) + "\n")
        f.flush()
        return subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT, env=env)


def fix_story(story, jd, seed):
    """Put the judge's 'generation' fixes into the story's sentences. Returns (seed, list of changes)."""
    by_id = {b["id"]: b for _, b in S.beats(story)}
    plan = {"clips": [{"sentences": [s for _, b in S.beats(story) for s in b["sentences"]]}]}
    ranges, i = {}, 0
    for _, b in S.beats(story):
        ranges[b["id"]] = [i, i + len(b["sentences"])]
        i += len(b["sentences"])
    _, seed, changed = J.apply_fixes(plan, ranges, jd, seed)  # edits the sentence dicts in place
    assert all(bid in by_id for bid in ranges)
    return seed, changed


def post_spec(story, run):
    """clip01_post.json for script2video.py (nods to boost, bows to make shallower): post_spec.py."""
    post_spec_rules.write(story, run)


def hold_prepass(story, plan, run, seed, log, env):
    """Hips held still where this round's own motion is when the held sentence starts. The position comes
    from a quick generation with the same sentences and seed but no constraint (motion only, no retarget):
    taking it from the previous round failed when the seed differed (loop_cave4: the walk covered 3.3 m
    instead of 4.7 m and jumped 1.7-2.0 m in its last 0.5 s to reach the pinned spot)."""
    pre = os.path.join(run, "prepass")
    os.makedirs(pre, exist_ok=True)
    _, ranges = S.to_plan(story)
    json.dump(plan, open(os.path.join(pre, "beats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(ranges, open(os.path.join(pre, "beat_ranges.json"), "w", encoding="utf-8"), indent=1)
    sents = plan["clips"][0]["sentences"]
    pf = os.path.join(pre, "clip01_prompt.txt")
    open(pf, "w", encoding="utf-8").write(" ".join(x["text"] for x in sents))
    sh(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(TOOLS, "run_cached.ps1"),
        "-Out", os.path.join(pre, "clip01"), "-PromptFile", pf, "-Duration", " ".join(f"{x['sec']:g}" for x in sents),
        "-Seed", str(seed)], log, env)
    if not os.path.exists(os.path.join(pre, "clip01.npz")):
        print("hold_prepass: no motion, generating without the constraint", flush=True)
        return
    json.dump(story, open(os.path.join(pre, "story.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    sh([VENV_PY, os.path.join(TOOLS, "hold_root.py"), os.path.join(pre, "story.json"), pre,
        os.path.join(run, "clip01_constraints.json")], log, env)


def character_for(path, target):
    """--character, else character.json next to the target .blend, else the item hand script2video.py uses
    for the target (ITEM_HAND). s2v_judge1: with no character.json the story waved the right hand, while
    check_plan moved the wave to the free left hand, so the judge measured the wrong hand every round."""
    target = target or DEFAULT_TARGET
    for p in (path, os.path.join(os.path.dirname(target), "character.json")):
        if p and os.path.exists(p):
            return structure.load_character(p)
    char = structure.load_character(None)
    hand = ITEM_HAND.get(target)
    if hand in ("right", "left"):
        char.update(item_hand=hand, gesture_hand={"right": "left", "left": "right"}[hand])
    return char


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("--name", required=True)
    ap.add_argument("--story", help="use this story.json instead of structuring the script")
    ap.add_argument("--rounds", type=int, default=2, help="fix rounds after the first generation")
    ap.add_argument("--tmr", action="store_true")
    ap.add_argument("--images", action="store_true")
    ap.add_argument("--character")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--rebeat-model", default="opus")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--allow-new", action="store_true", help="allow sentences that still need encoding")
    ap.add_argument("--target", help="character .blend for script2video.py (default: its own)")
    a = ap.parse_args()

    base = os.path.join(ANIM, "runs", a.name)
    os.makedirs(base, exist_ok=True)
    log = os.path.join(base, "loop.log")
    os.environ["ANIM_RUN"] = a.name  # llm.py tags every claude -p call with it (also in judge.py, a child process)
    if a.story:
        story = json.load(open(a.story, encoding="utf-8"))
    else:
        char = character_for(a.character, a.target)
        story, _ = structure.structure(open(a.script, encoding="utf-8").read(), char, a.model)
        story["character"] = {**story.get("character", {}), **{k: v for k, v in char.items() if v not in ("", [], None)}}
    structure.save(story, base)
    hashes = {b["id"]: S.intent_hash(b) for _, b in S.beats(story)}
    plan = json.load(open(os.path.join(base, "beats.json"), encoding="utf-8"))
    seed, rounds = a.seed, []
    env = {**os.environ, **KIMODO_ENV, "PATH": P.MINGW_BIN + ";" + os.environ.get("PATH", "")}

    for r in range(a.rounds + 1):
        name = f"{a.name}_r{r}"
        run = os.path.join(ANIM, "runs", name)
        os.makedirs(run, exist_ok=True)
        pf = os.path.join(run, "plan_in.json")
        json.dump(plan, open(pf, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        # pre-check (環境構築計画.md フェーズ4の5): a sentence that is not encoded yet loads the 8B encoder
        # (minutes, and free memory fell to 0.06 GB in the loop test), so stop unless --allow-new
        new = sorted({x["text"] for c in plan["clips"] for x in c["sentences"] if not cached(x["text"])})
        if new and not a.allow_new:
            print("NEW_SENTENCES", json.dumps(new, ensure_ascii=False), flush=True)
            rounds.append({"round": r, "stopped": "new sentences, rerun with --allow-new", "new": new})
            break
        if any(x.get("hold_root") for _, b in S.beats(story) for x in b["sentences"]):
            hold_prepass(story, plan, run, seed, log, env)
        post_spec(story, run)
        # --no-edit: the judge reads every beat at the motion's own time, and must not see a faded picture;
        # script2video.py puts the edits on the best round afterwards
        rc = sh([sys.executable, os.path.join(TOOLS, "script2video.py"), a.script, "--name", name, "--beats", pf,
                 "--no-edit", "--seed", str(seed)] + (["--target", a.target] if a.target else []), log, env)  # env: EMB_AUTO_SYNC=0 also for generation
        if rc != 0:
            sys.exit(f"round {r}: script2video failed, see {log} and {run}\\run.log")
        checked = json.load(open(os.path.join(run, "beats.json"), encoding="utf-8"))  # script2video's checked plan
        structure.save(story, run)  # story.json, beat_ranges.json, intent_hash.json for the judge
        json.dump(checked, open(os.path.join(run, "beats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        cmd = [VENV_PY if a.tmr else sys.executable, os.path.join(TOOLS, "judge.py"), run, "--attempt", str(r)]
        cmd += (["--tmr"] if a.tmr else []) + (["--images"] if a.images else [])
        if sh(cmd, log, env) != 0:
            sys.exit(f"round {r}: judge failed, see {log}")
        jd = json.load(open(os.path.join(run, f"judge_{r}.json"), encoding="utf-8"))
        changed_intent = [b["id"] for b in jd["beats"] if hashes.get(b["id"]) not in (None, b["intent_hash"])]
        passed = sum(b["passed"] for b in jd["beats"])
        info = {"round": r, "run": run, "seed": seed, "passed": passed, "beats": len(jd["beats"]),
                "causes": {b["id"]: b["cause"] for b in jd["beats"] if b["cause"]}, "intent_changed": changed_intent}
        rounds.append(info)
        print(json.dumps(info, ensure_ascii=False), flush=True)
        todo = {b["cause"] for b in jd["beats"] if b["cause"]}
        if jd["passed"] or r == a.rounds or not (todo & {"generation", "interpretation"}):
            break
        seed, info["fixes"] = fix_story(story, jd, seed)
        structure.save(story, base)
        if "interpretation" in todo:  # rebeat_log.json in the base folder keeps the per-beat cap across rounds
            story, rebeats = structure.rebeat(base, jd, a.rebeat_model)
            info["rebeat"] = rebeats  # rebeat restores intent / must_read_as, so hashes stay the originals
        structure.save(story, base)
        plan, _ = S.to_plan(story)

    # what the run cost in claude -p calls: structuring, image judging (both opinions) and rewrites
    cost = llm.run_costs(a.name)
    json.dump(cost, open(os.path.join(base, "cost.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("COST", json.dumps({"total_usd_estimate": cost["total_usd_estimate"], **cost["by_label"]}, ensure_ascii=False),
          flush=True)
    done = [x for x in rounds if "passed" in x]
    if not done:
        json.dump(rounds, open(os.path.join(base, "loop.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        sys.exit("stopped before generating: " + json.dumps(rounds[-1], ensure_ascii=False))
    # ties: fewer motion failures first (a "correction" beat moves right and only reads wrong in the image;
    # s2v_judge4: r0 kept walking, r1 only had a bow that looked deep, and r0 won on the earlier round)
    best = max(done, key=lambda x: (x["passed"], -sum(c != "correction" for c in x["causes"].values()), -x["round"]))
    json.dump(rounds, open(os.path.join(base, "loop.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(os.path.join(base, "best.txt"), "w", encoding="utf-8").write(best["run"] + "\n")
    print("BEST", json.dumps(best, ensure_ascii=False))


if __name__ == "__main__":
    main()
