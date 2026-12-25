"""試験B: script -> story.json with a local model (Ollama), compared with the story.json Claude made.

  python eval_structure.py [--model qwen3:8b] [--only cave,all] [--think]

B1 (baseline): structure.prompt_for + story_schema.STORY_SCHEMA as they are, the whole story in one call
    (one redo with the validate problems, like structure.structure).
B2 (read / choose split): beats, source, intent and must_read_as are copied from Claude's story.json; the local
    model fills sentences, checks, camera, emotion, gaze, state and the scene layers, one call per scene.
    Sentences (and tmr text / vs) are an enum of the dictionary; "at" beats are an enum of the scene's beat ids.

Nothing in tools\\ is changed; structure.py, story_schema.py and script2video.py are imported read-only.
Results: anim\\runs\\local_llm_eval\\B\\
"""
import argparse
import collections
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import story_schema as S  # noqa: E402
import structure as T  # noqa: E402
import script2video as V  # noqa: E402
import ollama_client as O  # noqa: E402

import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
ANIM = P.ANIM
OUT = os.path.join(ANIM, "runs", "local_llm_eval", "B")
# script, and the run whose story.json Claude (Sonnet) made from it (anim\logs\llm_calls.jsonl, label "structure")
CASES = [
    ("cave", r"scripts\test_cave.txt", r"runs\s2v_phase5"),
    ("cave_scenery", r"scripts\test_cave_scenery.txt", r"runs\scenery_struct_test"),
    ("cave_edit", r"scripts\test_cave_edit.txt", r"runs\edit_struct_test"),
    ("all_layers", r"scripts\test_all_layers.txt", r"runs\all_struct"),
    ("intro_v1", r"docs\演出の層\機能紹介_台本.txt", r"runs\intro_struct"),
    ("intro_v2", r"scripts\機能紹介.txt", r"runs\intro_struct2"),
]
BEAT_FILL = ["emotion", "gaze", "state", "shot", "angle", "height", "sentences", "checks"]
LAYERS = ["scenery", "edit", "effects", "text"]
TIMEOUT = 7200  # seconds per call; --timeout


def load(path):
    return json.load(open(path, encoding="utf-8"))


def dump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(obj, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


# ---- schema check (jsonschema is not installed; this covers the keywords STORY_SCHEMA uses) ----
def violations(schema, v, path="$"):
    out = []
    if "anyOf" in schema:
        if all(violations(s, v, path) for s in schema["anyOf"]):
            out.append(f"{path}: matches none of anyOf")
        return out
    t = schema.get("type")
    ok = {"object": isinstance(v, dict), "array": isinstance(v, list), "string": isinstance(v, str),
          "number": isinstance(v, (int, float)) and not isinstance(v, bool),
          "integer": isinstance(v, int) and not isinstance(v, bool), "boolean": isinstance(v, bool)}.get(t, True)
    if not ok:
        return [f"{path}: not {t}"]
    if "enum" in schema and v not in schema["enum"]:
        out.append(f"{path}: {v!r} not in enum")
    if t == "string" and len(v) < schema.get("minLength", 0):
        out.append(f"{path}: shorter than minLength")
    if t == "array":
        if len(v) < schema.get("minItems", 0):
            out.append(f"{path}: fewer than minItems")
        for i, x in enumerate(v):
            out += violations(schema.get("items", {}), x, f"{path}[{i}]")
    if t == "object":
        for k in schema.get("required", []):
            if k not in v:
                out.append(f"{path}: missing {k}")
        for k, s in schema.get("properties", {}).items():
            if k in v:
                out += violations(s, v[k], f"{path}.{k}")
    return out


def sentence_rule_problems(story):
    """The sentence rules of the prompt that a machine can check."""
    out = []
    for _, b in S.beats(story):
        for x in b.get("sentences") or []:
            t, sec = str(x.get("text", "")), x.get("sec")
            if not t.startswith("A person") or not t.endswith(".") or "." in t[:-1]:
                out.append(f"{b.get('id')}: form: {t}")
            if not isinstance(sec, (int, float)) or not V.MIN_SEC <= sec <= V.MAX_SENT:
                out.append(f"{b.get('id')}: sec {sec}: {t}")
    return out


# ---- B1 ----
def run_b1(case, script, char, model, think, folder):
    calls, extra, story, problems = [], "", None, ["not run"]
    for attempt in range(2):
        prompt = T.prompt_for(script, char, extra)
        story, meta, text = O.chat(model, prompt, S.STORY_SCHEMA, think=think, timeout=TIMEOUT, num_predict=12000)
        meta.update({"case": case, "test": "B1", "attempt": attempt})
        calls.append(meta)
        open(os.path.join(folder, f"b1_raw_{attempt}.txt"), "w", encoding="utf-8").write(text)
        if story is None:
            problems = [meta["error"] or "no output"]
            break  # the same prompt at temperature 0 gives the same answer
        problems = S.validate(story)
        if not problems:
            break
        extra = "\nYour previous answer had these problems, fix them:\n" + "\n".join(problems) + "\n"
    if story is not None:
        dump(story, os.path.join(folder, "b1_story.json"))
    return story, calls, problems


# ---- B2 ----
def _fix_when(schema, ids):
    """Every 「いつ」 (beat / sentence / at) may only name a beat of this scene."""
    if isinstance(schema, dict):
        p = schema.get("properties")
        if isinstance(p, dict) and {"beat", "sentence", "at"} <= set(p):
            p["beat"] = {"type": "string", "enum": ids}
        for v in schema.values():
            _fix_when(v, ids)
    elif isinstance(schema, list):
        for v in schema:
            _fix_when(v, ids)


def b2_schema(ids, words):
    beat = S.STORY_SCHEMA["properties"]["scenes"]["items"]["properties"]["beats"]["items"]
    fill = {k: copy.deepcopy(beat["properties"][k]) for k in BEAT_FILL}
    fill["sentences"]["items"] = {"type": "object",
                                  "properties": {"text": {"type": "string", "enum": words}, "sec": {"type": "number"}},
                                  "required": ["text", "sec"]}
    check = fill["checks"]["items"]["properties"]
    check["text"] = {"type": "string", "enum": words}
    check["vs"] = {"type": "array", "items": {"type": "string", "enum": words}}
    one = {"type": "object", "properties": fill, "required": BEAT_FILL}
    scene = S.STORY_SCHEMA["properties"]["scenes"]["items"]["properties"]
    schema = {"type": "object",
              "properties": {**{k: copy.deepcopy(scene[k]) for k in LAYERS},
                             "beats": {"type": "object", "properties": {i: copy.deepcopy(one) for i in ids},
                                       "required": ids}},
              "required": [*LAYERS, "beats"]}
    _fix_when(schema, ids)
    return schema


def b2_extra(scene):
    fixed = {"id": scene["id"], "summary": scene["summary"],
             "beats": [{k: b[k] for k in ("id", "source", "intent", "must_read_as")} for b in scene["beats"]]}
    return f"""
The script is already cut into scenes and beats, and every beat's source, intent and must_read_as are decided.
Do NOT write or change them. Your work is to choose, for ONE scene, how each beat is acted and shown:
- for every beat id below: sentences (dictionary sentences only, character for character, with seconds), checks,
  shot, angle, height, emotion, gaze, state;
- for the scene: scenery, edit, effects, text. A "beat" in an "at" is one of this scene's beat ids.
Answer for this scene only (the rest of the script is given so you know what comes before and after):
{json.dumps(fixed, ensure_ascii=False, indent=1)}
"""


def run_b2(case, script, char, claude, model, think, folder):
    words = T._dictionary()
    story = {"title": claude.get("title", ""), "character": claude.get("character", {}), "scenes": []}
    calls, failed = [], []
    for sc in claude["scenes"]:
        ids = [b["id"] for b in sc["beats"]]
        prompt = T.prompt_for(script, char, b2_extra(sc))
        got, meta, text = O.chat(model, prompt, b2_schema(ids, words), think=think, timeout=TIMEOUT, num_predict=4000)
        meta.update({"case": case, "test": "B2", "scene": sc["id"], "beats": len(ids)})
        calls.append(meta)
        open(os.path.join(folder, f"b2_raw_{sc['id']}.txt"), "w", encoding="utf-8").write(text)
        if got is None:
            failed.append(f"{sc['id']}: {meta['error']}")
            continue
        new = {"id": sc["id"], "summary": sc["summary"], **{k: got.get(k) for k in LAYERS}, "beats": []}
        for b in sc["beats"]:
            f = (got.get("beats") or {}).get(b["id"]) or {}
            new["beats"].append({**{k: b[k] for k in ("id", "source", "intent", "must_read_as")},
                                 **{k: f.get(k) for k in BEAT_FILL if k in f}})
        story["scenes"].append(new)
    dump(story, os.path.join(folder, "b2_story.json"))
    return story, calls, failed


# ---- comparison ----
def overlap(a, b):
    """Shared items of two lists (as multisets) / the longer list. 1.0 = the same items."""
    ca, cb = collections.Counter(a), collections.Counter(b)
    n = max(len(a), len(b))
    return round(sum((ca & cb).values()) / n, 3) if n else 1.0


def flat(story):
    beats = [b for _, b in S.beats(story)]
    sents = [x.get("text") for b in beats for x in b.get("sentences") or []]
    return {"beats": beats, "sents": sents,
            "checks": [c.get("kind") for b in beats for c in b.get("checks") or []],
            "sec": round(sum(float(x.get("sec") or 0) for b in beats for x in b.get("sentences") or []), 1)}


def rate(pairs):
    pairs = list(pairs)
    return {"same": sum(1 for a, b in pairs if a == b), "of": len(pairs)}


def compare(local, claude):
    known = {t for t, _ in V.dictionary()}
    L, C = flat(local), flat(claude)
    r = {"scenes": [len(local["scenes"]), len(claude["scenes"])], "beats": [len(L["beats"]), len(C["beats"])],
         "sentences": [len(L["sents"]), len(C["sents"])], "total_sec": [L["sec"], C["sec"]],
         "dictionary_sentences": [sum(t in known for t in L["sents"]), sum(t in known for t in C["sents"])],
         "sentence_overlap_with_claude": overlap(L["sents"], C["sents"]),
         "claude_sentences_not_in_dictionary": sorted({t for t in C["sents"] if t not in known}),
         "local_sentences_not_in_dictionary": sorted({str(t) for t in L["sents"] if t not in known}),
         "check_kind_overlap_with_claude": overlap(L["checks"], C["checks"]),
         "check_kinds": [dict(collections.Counter(L["checks"])), dict(collections.Counter(C["checks"]))],
         # story_schema.py gained a required scene layer "stage" while this test was running (11 Oct, another
         # thread); answers made before that cannot have it, so it is not counted
         "schema_violations": [v for v in violations(S.STORY_SCHEMA, local) if not v.endswith("missing stage")],
         "validate_problems": S.validate(local),
         "sentence_rule_problems": sentence_rule_problems(local)}
    aligned = [len(s["beats"]) for s in local["scenes"]] == [len(s["beats"]) for s in claude["scenes"]]
    r["beats_aligned"] = aligned
    if aligned:  # same cut: compare beat by beat
        pairs = list(zip(L["beats"], C["beats"]))
        texts = lambda b: [x.get("text") for x in b.get("sentences") or []]  # noqa: E731
        kinds = lambda b: sorted(c.get("kind") for c in b.get("checks") or [])  # noqa: E731
        r["per_beat"] = {"sentences_identical": rate((texts(a), texts(b)) for a, b in pairs),
                         "check_kinds_identical": rate((kinds(a), kinds(b)) for a, b in pairs),
                         **{k: rate((a.get(k), b.get(k)) for a, b in pairs)
                            for k in ("shot", "angle", "height", "emotion", "gaze")},
                         # a story.json from before the cast layer has no "state": that is "normal"
                         "state": rate((a.get("state") or "normal", b.get("state") or "normal") for a, b in pairs)}
        r["differences"] = [{"id": b["id"], "source": b.get("source"),
                             "local": {"sentences": [[x.get("text"), x.get("sec")] for x in a.get("sentences") or []],
                                       "checks": kinds(a), "camera": [a.get("shot"), a.get("angle"), a.get("height")],
                                       "emotion": a.get("emotion"), "gaze": a.get("gaze"), "state": a.get("state")},
                             "claude": {"sentences": [[x.get("text"), x.get("sec")] for x in b.get("sentences") or []],
                                        "checks": kinds(b), "camera": [b.get("shot"), b.get("angle"), b.get("height")],
                                        "emotion": b.get("emotion"), "gaze": b.get("gaze"), "state": b.get("state")}}
                            for a, b in pairs
                            if texts(a) != texts(b) or kinds(a) != kinds(b)
                            or any(a.get(k) != b.get(k) for k in ("shot", "angle", "height"))
                            or (a.get("state") or "normal") != (b.get("state") or "normal")]
    else:
        cam = lambda bs: dict(collections.Counter(f"{b.get('shot')}/{b.get('angle')}/{b.get('height')}" for b in bs))  # noqa: E731
        r["camera_words"] = [cam(L["beats"]), cam(C["beats"])]
    if len(local["scenes"]) == len(claude["scenes"]):
        sc = {"scenery_words": {"same": 0, "of": 0}}
        for layer in ("change", "edit", "effects", "text"):
            sc[layer + "_kinds_overlap"] = []
        for a, b in zip(local["scenes"], claude["scenes"]):
            sa, sb = S.scenery_of(a), S.scenery_of(b)
            for ch in S.SCENERY:
                sc["scenery_words"]["of"] += 1
                sc["scenery_words"]["same"] += sa[ch] == sb[ch]
            sc["change_kinds_overlap"].append([len(sa["change"]), len(sb["change"])])
            for layer in ("edit", "effects", "text"):
                ka = [e.get("kind") for e in a.get(layer) or []]
                kb = [e.get("kind") for e in b.get(layer) or []]
                sc[layer + "_kinds_overlap"].append([len(ka), len(kb), overlap(ka, kb)])
            if a.get("text") or b.get("text"):
                sc.setdefault("text_words_overlap", []).append(
                    overlap([e.get("text") for e in a.get("text") or []], [e.get("text") for e in b.get("text") or []]))
        r["scene_layers"] = sc
    return r


def intent_table(case, local, claude):
    lines = [f"## {case}", "", f"ビート数：ローカル {sum(len(s['beats']) for s in local['scenes'])} / "
             f"Claude {sum(len(s['beats']) for s in claude['scenes'])}（行は上から順に並べただけで、同じ場面とは限らない）", ""]
    cell = lambda b: "—" if b is None else (  # noqa: E731
        f"**{b.get('id')}** {b.get('source', '')}<br>意図：{b.get('intent', '')}<br>"
        + "<br>".join(f"・{m}" for m in b.get("must_read_as") or [])).replace("|", "｜").replace("\n", " ")
    lb, cb = [b for _, b in S.beats(local)], [b for _, b in S.beats(claude)]
    lines += ["| ローカル（qwen3:8b） | Claude（Sonnet） |", "|---|---|"]
    for i in range(max(len(lb), len(cb))):
        lines.append(f"| {cell(lb[i] if i < len(lb) else None)} | {cell(cb[i] if i < len(cb) else None)} |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--only", default="")
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--timeout", type=int, default=7200)
    a = ap.parse_args()
    global TIMEOUT
    TIMEOUT = a.timeout
    out = OUT + (("_" + a.tag) if a.tag else "")
    char = T.load_character(os.path.join(os.path.dirname(V.DEFAULT_TARGET), "character.json"))
    only = [x for x in a.only.split(",") if x]
    summary, tables = {}, []
    for case, script_path, run in CASES:
        if only and case not in only:
            continue
        folder = os.path.join(out, case)
        os.makedirs(folder, exist_ok=True)
        done = os.path.join(folder, "compare.json")
        if os.path.exists(done):  # the model's answers are kept; only the comparison is redone
            res, claude = load(done), load(os.path.join(ANIM, run, "story.json"))
            for t in ("b1", "b2"):
                p = os.path.join(folder, t + "_story.json")
                s = load(p) if os.path.exists(p) else None
                res[t]["compare"] = compare(s, claude) if s and len(s.get("scenes") or []) and (
                    t == "b1" or len(s["scenes"]) == len(claude["scenes"])) else None
            dump(res, done)
            summary[case] = res
        else:
            script = open(os.path.join(ANIM, script_path), encoding="utf-8").read()
            claude = load(os.path.join(ANIM, run, "story.json"))
            print(case, "B1 ...", flush=True)
            s1, calls1, problems1 = run_b1(case, script, char, a.model, a.think, folder)
            print(case, "B2 ...", flush=True)
            s2, calls2, failed2 = run_b2(case, script, char, claude, a.model, a.think, folder)
            res = {"case": case, "script": script_path, "claude_story": run + r"\story.json",
                   "script_chars": len(script),
                   "b1": {"calls": calls1, "final_problems": problems1,
                          "compare": compare(s1, claude) if s1 and s1.get("scenes") else None},
                   "b2": {"calls": calls2, "failed_scenes": failed2,
                          "compare": compare(s2, claude) if len(s2["scenes"]) == len(claude["scenes"]) else None}}
            dump(res, done)
            summary[case] = res
            print(case, "done", [c["wall_sec"] for c in calls1 + calls2], flush=True)
        b1 = os.path.join(folder, "b1_story.json")
        if os.path.exists(b1):
            tables.append(intent_table(case, load(b1), load(os.path.join(ANIM, run, "story.json"))))
    dump(summary, os.path.join(out, "summary.json"))
    open(os.path.join(out, "b1_intent_table.md"), "w", encoding="utf-8").write(
        "# 試験B1：intent と must_read_as の並び（左 ローカル、右 Claude）\n\n" + "\n".join(tables))


if __name__ == "__main__":
    main()
