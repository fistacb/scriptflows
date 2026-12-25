"""試験A: the image judge with a local vision model (Ollama), compared with Claude Sonnet's past answers.

  python eval_image_judge.py [--model qwen3-vl:8b] [--max-minutes 60] [--report]

Past answers: runs\\*\\judge_N.json (beats[].images). Pictures: the 6-frame sheet of each beat, runs\\*\\sheets\\ID.png.
A sheet is used only for the first judge_N.json written after it (a later judge run draws the sheets again, so the
older answers have no picture left); those are counted and left out.
The prompt is judge.image_judge's, for one beat with its picture attached instead of read with a tool.
Answers that judge.py later overruled with the numbers ("overruled") count as Claude's original "no".
Results: anim\\runs\\local_llm_eval\\A\\answers.jsonl (one line per beat), summary.json, summary.md
"""
import argparse
import base64
import glob
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import judge as J  # noqa: E402
import ollama_client as O  # noqa: E402

import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
RUNS = P.RUNS
OUT = os.path.join(RUNS, "local_llm_eval", "A")


def collect():
    """-> items (one per beat with a picture), counts of what was left out."""
    items, skipped = [], {"judge_files": 0, "no_image_answers": 0, "sheet_missing_or_redrawn": 0,
                          "answers_do_not_match_conditions": 0, "left_out_judgements": 0}
    by_dir = {}
    for p in glob.glob(os.path.join(RUNS, "**", "judge_*.json"), recursive=True):
        if "local_llm_eval" not in p:
            by_dir.setdefault(os.path.dirname(p), []).append(p)
    for d, files in sorted(by_dir.items()):
        files.sort(key=os.path.getmtime)
        story_path = os.path.join(d, "story.json")
        if not os.path.exists(story_path):
            continue
        story = json.load(open(story_path, encoding="utf-8"))
        beats = {b["id"]: b for sc in story["scenes"] for b in sc["beats"]}
        for jp in files:
            skipped["judge_files"] += 1
            j = json.load(open(jp, encoding="utf-8"))
            for b in j["beats"]:
                answers = b.get("images") or []
                if not answers:
                    skipped["no_image_answers"] += 1
                    continue
                png = os.path.join(d, "sheets", b["id"] + ".png")
                first = next((f for f in files if os.path.exists(png) and os.path.getmtime(f) >= os.path.getmtime(png)), None)
                if first != jp:
                    skipped["sheet_missing_or_redrawn"] += 1
                    skipped["left_out_judgements"] += len(answers)
                    continue
                conds = beats.get(b["id"], {}).get("must_read_as") or []
                if sorted(a["index"] for a in answers) != list(range(len(conds))):
                    skipped["answers_do_not_match_conditions"] += 1
                    skipped["left_out_judgements"] += len(answers)
                    continue
                t0, t1 = b.get("t") or (0, 0)
                items.append({"key": os.path.relpath(jp, RUNS) + "#" + b["id"], "run": os.path.basename(d),
                              "judge": os.path.basename(jp), "beat": b["id"], "png": png, "sec": round(t1 - t0, 1),
                              "item_hand": story.get("character", {}).get("item_hand", "none"), "conditions": conds,
                              "claude_beat_passed": b.get("passed"),
                              "claude": [{"index": a["index"], "yes": bool(a["yes"]) and "overruled" not in a,
                                          "reason": a.get("reason", ""), "suspect": a.get("suspect"),
                                          "overruled": a.get("overruled")} for a in sorted(answers, key=lambda a: a["index"])]})
    return items, skipped


def prompt_for(it):
    conds = "\n".join(f"    {i}. {c}" for i, c in enumerate(it["conditions"]))
    line = f"- {it['beat']}: the attached image ({it['sec']:.1f} s, 6 frames left to right)\n{conds}"
    return f"""The image shows one beat of a 3D character animation as 6 frames, left to right.
For the beat answer each condition with yes or no, judging only what the
frames show. The character holds an item in the {it['item_hand']} hand.
If the answer is no, pick the most likely suspect:
  pose_wrong (the body does a different action), motion_too_small (right action, too faint to read),
  item_covers_face, body_shape (the character's proportions make it read wrong), camera_framing
  (the action is out of frame or hidden), unclear.
Write reasons in Japanese, one short sentence each.

{line}
"""


def run(model, max_minutes, think):
    items, skipped = collect()
    os.makedirs(OUT, exist_ok=True)
    json.dump({"usable_beats": len(items), "usable_judgements": sum(len(i["conditions"]) for i in items),
               "left_out": skipped}, open(os.path.join(OUT, "inventory.json"), "w", encoding="utf-8"), indent=1)
    path = os.path.join(OUT, "answers.jsonl")
    done = set()
    if os.path.exists(path):
        done = {json.loads(line)["key"] for line in open(path, encoding="utf-8") if line.strip()}
    random.Random(0).shuffle(items)  # a time limit then cuts a mixed sample, not the first runs only
    started = time.time()
    for it in items:
        if it["key"] in done:
            continue
        if max_minutes and time.time() - started > max_minutes * 60:
            break
        img = base64.b64encode(open(it["png"], "rb").read()).decode("ascii")
        out, meta, text = O.chat(model, prompt_for(it), J.IMAGE_SCHEMA, images=[img], think=think, timeout=900, num_predict=800)
        local = None
        if out and out.get("beats"):
            local = sorted(out["beats"][0].get("answers") or [], key=lambda a: a.get("index", 0))
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({**it, "local": local, "meta": meta, "raw": None if local else text[:2000]},
                               ensure_ascii=False) + "\n")
        print(it["key"], meta["wall_sec"], meta["error"], flush=True)


def report():
    rows = [json.loads(line) for line in open(os.path.join(OUT, "answers.jsonl"), encoding="utf-8") if line.strip()]
    inv = json.load(open(os.path.join(OUT, "inventory.json"), encoding="utf-8"))
    conf = {"yes/yes": 0, "no/no": 0, "local yes / claude no": 0, "local no / claude yes": 0}
    bad, diffs, beat_same, beat_n, suspects_same, suspects_n = 0, [], 0, 0, 0, 0
    for r in rows:
        loc = {a.get("index"): a for a in r["local"] or []}
        if r["local"] is None or sorted(loc) != list(range(len(r["conditions"]))):
            bad += 1
            continue
        beat_n += 1
        beat_same += all(loc[c["index"]]["yes"] for c in r["claude"]) == all(c["yes"] for c in r["claude"])
        for c in r["claude"]:
            a = loc[c["index"]]
            if a["yes"] == c["yes"]:
                conf["yes/yes" if c["yes"] else "no/no"] += 1
                if not c["yes"]:
                    suspects_n += 1
                    suspects_same += a.get("suspect") == c["suspect"]
            else:
                conf["local yes / claude no" if a["yes"] else "local no / claude yes"] += 1
                diffs.append({"key": r["key"], "condition": r["conditions"][c["index"]],
                              "local": {"yes": a["yes"], "reason": a.get("reason"), "suspect": a.get("suspect")},
                              "claude": {"yes": c["yes"], "reason": c["reason"], "suspect": c["suspect"],
                                         "overruled": c["overruled"]}})
    n = sum(conf.values())
    ok = [r["meta"] for r in rows if not r["meta"]["error"]]
    judged = sum(len(r["conditions"]) for r in rows if not r["meta"]["error"])
    secs = sum(m["wall_sec"] for m in ok)
    s = {"inventory": inv, "beats_asked": len(rows), "beats_with_unusable_answer": bad, "judgements_compared": n,
         "agree": conf["yes/yes"] + conf["no/no"], "agree_rate": round((conf["yes/yes"] + conf["no/no"]) / n, 3) if n else None,
         "confusion": conf, "claude_no_total": conf["no/no"] + conf["local yes / claude no"],
         "claude_yes_total": conf["yes/yes"] + conf["local no / claude yes"],
         "suspect_same_when_both_no": [suspects_same, suspects_n],
         "beat_all_yes_agree": [beat_same, beat_n],
         "sec_per_beat_call": round(secs / len(ok), 1) if ok else None,
         "sec_per_judgement": round(secs / judged, 1) if judged else None,
         "tokens_per_call": {"prompt": round(sum(m["prompt_tokens"] or 0 for m in ok) / len(ok)) if ok else None,
                             "output": round(sum(m["output_tokens"] or 0 for m in ok) / len(ok)) if ok else None},
         "tokens_per_sec": round(sum(m["tokens_per_sec"] or 0 for m in ok) / len(ok), 1) if ok else None,
         "vram_peak_mb": max((m["vram_peak_mb"] or 0 for m in ok), default=None),
         "loaded": next((m["loaded"] for m in ok if m["loaded"]), None)}
    json.dump({**s, "differences": diffs}, open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    md = ["# 試験A：画像判定（ローカルの視覚モデルと Claude Sonnet の過去の判定）", "",
          "```json", json.dumps(s, ensure_ascii=False, indent=1), "```", "", "## 不一致", ""]
    for d in diffs:
        md += [f"- **{d['key']}** 条件「{d['condition']}」",
               f"  - ローカル: {'はい' if d['local']['yes'] else 'いいえ'}（{d['local']['suspect']}）{d['local']['reason']}",
               f"  - Claude: {'はい' if d['claude']['yes'] else 'いいえ'}（{d['claude']['suspect']}）{d['claude']['reason']}"
               + (f" ※後で数値により合格扱い（{d['claude']['overruled']}）" if d["claude"]["overruled"] else "")]
    open(os.path.join(OUT, "summary.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print(json.dumps(s, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3-vl:8b")
    ap.add_argument("--max-minutes", type=float, default=0)
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if not a.report:
        run(a.model, a.max_minutes, a.think)
    report()
