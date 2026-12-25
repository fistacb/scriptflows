"""Music made for a script (BGM：作る): the script's words -> an English prompt -> Stable Audio 3 (local, no model
asked for the words). Used by sound_mix.py when a scene's bgm is gen1 / gen2 / gen3; runs on its own too.

    python tools\\bgm_gen.py "曲調=ローファイ、雰囲気=明るい・ゆったり、楽器=ピアノ・ギター、テンポ=85" [--sec 60] [--no-cache]
    python tools\\bgm_gen.py "..." --prompt-only        the English and the cache file only, nothing generated
    python tools\\bgm_gen.py --script scripts\\台本.txt  the script's 「BGM：作る（…）」 lines as gen1, gen2, ...
The script line: BGM：作る（曲調=ローファイ、雰囲気=明るい・ゆったり、楽器=ピアノ・ギター、テンポ=85、シード=0）
  曲調 / 雰囲気 / 楽器: words of bgm_vocab.json, several joined with ・ (the first instrument leads); a word not in
  the table is dropped with a warning, a word in English letters only is passed on as it is. テンポ: BPM (a number).
  シード: optional, 0 by default; another number = another take of the same words.
The prompt follows the official form "{曲調} track with {main instrument}, {others} for a {雰囲気} mood." (English,
45 words at most, no vocal words) behind audio-studio-mcp's music prefix (prompts.py).
Cache: sounds\\bgm_gen\\KEY.wav (+ KEY.wav.json: the words, the English, seed, length, model, when = its source).
KEY = sha256 of the sorted words + seed + model + steps + cfg + the English. The length is not in the key: a cached
track at least as long as needed is used (sound_mix.py fades it out where it ends); a shorter one is made again at
the needed length and replaced. --no-cache makes it again anyway.
Generation runs in audio-studio-mcp's .venv (SA3TorchBackend, no MCP) through gpu-run.ps1 (one GPU job at a time)."""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
import unicodedata

TOOLS = os.path.dirname(os.path.abspath(__file__))
ANIM = os.path.dirname(TOOLS)
VOCAB = os.path.join(TOOLS, "bgm_vocab.json")
CACHE = os.path.join(ANIM, "sounds", "bgm_gen")
# the worker runs with python -I (no script folder on sys.path), so paths is imported by path and then taken off again
sys.path.insert(0, TOOLS)
import paths as P  # noqa: E402  where things are on this PC (tools\paths.py, anim.config.json)
sys.path.remove(TOOLS)
STUDIO = P.AUDIO_STUDIO_DIR
STUDIO_PY = os.path.join(STUDIO, ".venv", "Scripts", "python.exe")
HF_HOME = P.HF_HOME
GPU_RUN = P.GPU_RUN

MODEL, STEPS, CFG = "medium", 8, 1.0  # the official distilled settings (audio-studio-mcp prompts.py)
MAX_SEC = 380.0        # the longest the medium model makes; a longer need loops (sound_mix.py plays bgm looped)
MARGIN = 2.0           # seconds made on top of what the video needs
MAX_WORDS = 45
PREFIX = "TrackType: Music, VocalType: Instrumental, "  # audio_studio_mcp.prompts.TRACK_TYPE_PREFIXES["music"]
PEAK_DB = -1.0         # safety ceiling like audio-studio-mcp's generate (never boosts)
VRAM_MB = 6000         # gpu-run.ps1 waits for this much free VRAM

WORDS = ("gen1", "gen2", "gen3")  # sound_vocab.BGM words: the 1st, 2nd, 3rd 「BGM：作る」 line of the script
LINE = re.compile(r"^\s*BGM\s*:\s*作る\s*\(([^()]*)\)", re.M)  # after NFKC (：→:, （→( )
KEYS = {"曲調": "曲調", "ジャンル": "曲調", "雰囲気": "雰囲気", "ムード": "雰囲気", "楽器": "楽器",
        "テンポ": "テンポ", "bpm": "テンポ", "シード": "シード", "seed": "シード"}
LISTS = ("曲調", "雰囲気", "楽器")
ASCII = re.compile(r"[A-Za-z][A-Za-z0-9 '\-]*")


def vocab():
    return json.load(open(VOCAB, encoding="utf-8"))


def parse(text, voc=None):
    """「曲調=ローファイ、雰囲気=明るい・ゆったり、…」 -> ({"曲調": [...], "雰囲気": [...], "楽器": [...], "テンポ": int or
    None, "シード": int}, [warnings]). Words keep the script's order."""
    voc, warn = voc or vocab(), []
    attrs = {"曲調": [], "雰囲気": [], "楽器": [], "テンポ": None, "シード": 0}
    drop = {w.lower() for w in voc.get("_drop", [])}
    for part in re.split(r"[、,;]", unicodedata.normalize("NFKC", text)):
        if not part.strip():
            continue
        k, sep, v = part.partition("=")
        key = KEYS.get(k.strip()) or KEYS.get(k.strip().lower())
        if not sep or not key:
            warn.append(f"BGM：作る: 「{part.strip()}」は 曲調=… のような形でないので捨てた")
            continue
        if key in LISTS:
            for w in (w.strip() for w in re.split(r"[・/&+]", v)):
                if not w:
                    continue
                if w.lower() in drop or any(d in w.lower().split() for d in drop):
                    warn.append(f"BGM：作る: {key}「{w}」は歌の語なので捨てた（歌は作れない）")
                elif w in voc[key] or ASCII.fullmatch(w):
                    if w not in attrs[key]:
                        attrs[key].append(w)
                else:
                    warn.append(f"BGM：作る: {key}「{w}」は bgm_vocab.json にないので捨てた")
        else:
            m = re.search(r"\d+", v)
            n = int(m.group(0)) if m else None
            if n is None:
                warn.append(f"BGM：作る: {key}「{v.strip()}」が数でないので捨てた")
            elif key == "テンポ" and not 40 <= n <= 220:
                warn.append(f"BGM：作る: テンポ {n} は 40〜220 の外なので捨てた")
            else:
                attrs[key] = n
    return attrs, warn


def english(attrs, voc=None):
    """The words -> the prompt the model sees (official form, prefix + BPM like audio-studio-mcp prompts.py)."""
    voc = voc or vocab()

    def en(key):
        return [voc[key].get(w, w) for w in attrs[key]]
    genre, mood, inst = en("曲調"), en("雰囲気"), en("楽器")
    for _ in range(len(inst) + len(mood) + 1):  # the last words go first when it is too long
        g = " and ".join([genre[0]] + [x[0].lower() + x[1:] for x in genre[1:]]) if genre else "Instrumental"
        text = f"{g} track"
        if inst:
            text += " with " + (inst[0] if len(inst) == 1 else ", ".join(inst[:-1]) + " and " + inst[-1])
        if mood:
            text += f" for a {', '.join(mood)} mood"
        text += "."
        if len(text.split()) <= MAX_WORDS:
            break
        (inst if len(inst) >= len(mood) and inst else mood).pop()
    if attrs.get("テンポ"):
        text += f" BPM: {attrs['テンポ']}."
    return PREFIX + text


def key_of(attrs, prompt):
    norm = {k: sorted(attrs[k]) for k in LISTS}
    norm.update({"テンポ": attrs.get("テンポ"), "シード": int(attrs.get("シード") or 0), "model": MODEL, "steps": STEPS,
                 "cfg": CFG, "prompt": prompt})
    return hashlib.sha256(json.dumps(norm, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def from_script(text):
    """The script's 「BGM：作る（…）」 lines, in order -> ({"gen1": {"text": the words as written, **parse()}, ...},
    [warnings]). More lines than WORDS are left out with a warning."""
    gens, warn, voc = {}, [], vocab()
    for i, m in enumerate(LINE.finditer(unicodedata.normalize("NFKC", text or ""))):
        if i >= len(WORDS):
            warn.append(f"BGM：作る: {len(WORDS)}行目より後の行は使わない（{m.group(0).strip()}）")
            continue
        attrs, w = parse(m.group(1), voc)
        gens[WORDS[i]] = {"text": m.group(1).strip(), **attrs}
        warn += [f"{WORDS[i]}: {x}" for x in w]
    return gens, warn


def _generate(prompt, sec, seed, wav):
    """One take, written to WAV, in audio-studio-mcp's .venv through gpu-run.ps1. Returns the worker's result."""
    if not os.path.exists(STUDIO_PY):
        sys.exit(f"bgm_gen: {STUDIO_PY} not found (install audio-studio-mcp first)")
    os.makedirs(CACHE, exist_ok=True)
    job = wav + ".job.json"
    res = wav + ".result.json"
    json.dump({"prompt": prompt, "sec": sec, "seed": seed, "model": MODEL, "steps": STEPS, "cfg": CFG, "out": wav,
               "result": res}, open(job, "w", encoding="utf-8"), ensure_ascii=False)
    env = {**os.environ, "HF_HOME": HF_HOME, "PYTHONIOENCODING": "utf-8", "PYTHONNOUSERSITE": "1"}
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", GPU_RUN, "-Name", "bgm-gen",
           "-MinFreeVramMB", str(VRAM_MB), "--", STUDIO_PY, "-I", os.path.abspath(__file__), "--worker", job]
    rc = subprocess.call(cmd, env=env)
    if rc != 0 or not os.path.exists(res):
        sys.exit(f"bgm_gen: generation failed ({rc}); see {os.path.join(P.GPU_LOG_DIR, '*-bgm-gen.log')}")
    out = json.load(open(res, encoding="utf-8"))
    for p in (job, res):
        os.replace(p, os.path.join(CACHE, "_last_" + os.path.basename(p).split(".", 1)[1]))  # the last job, kept
    return out


def ensure(attrs, seconds, regen=False, log=print):
    """The cached file for these words, made (or made again, longer) when needed. Returns its path."""
    prompt = english(attrs)
    key = key_of(attrs, prompt)
    wav = os.path.join(CACHE, key[:16] + ".wav")
    meta_path = wav + ".json"
    need = min(MAX_SEC, float(seconds))
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
    if not regen and os.path.exists(wav) and float(meta.get("sec", 0)) + 1e-3 >= need:
        log(f"bgm_gen: cached {os.path.basename(wav)} ({meta.get('sec')} s >= {need:g} s)")
        return wav
    sec = min(MAX_SEC, math.ceil(need + MARGIN))
    why = "--no-cache" if regen else ("shorter than needed" if os.path.exists(wav) else "new")
    log(f"bgm_gen: making {sec:g} s ({why}): {prompt}")
    tmp = wav[:-4] + "_new.wav"
    t = time.time()
    res = _generate(prompt, sec, int(attrs.get("シード") or 0), tmp)
    os.replace(tmp, wav)
    meta = {"words": {k: attrs[k] for k in (*LISTS, "テンポ", "シード")}, "text": attrs.get("text"),
            "prompt": prompt, "seed": int(attrs.get("シード") or 0), "sec": sec, "model": MODEL, "steps": STEPS,
            "cfg": CFG, "backend": "audio-studio-mcp sa3-torch (Stable Audio 3)",
            "license": "Stability AI Community License (model output)", "key": key,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds_taken": round(time.time() - t, 1), **res}
    json.dump(meta, open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return wav


def worker(job_path):
    """Runs inside audio-studio-mcp's .venv (python -I): one generation with SA3TorchBackend, no MCP."""
    job = json.load(open(job_path, encoding="utf-8"))
    sys.path.insert(0, os.path.join(STUDIO, "src"))
    from audio_studio_mcp import post
    from audio_studio_mcp.backends.base import GenerationRequest
    from audio_studio_mcp.backends.sa3_torch import SA3TorchBackend
    t0 = time.time()
    b = SA3TorchBackend(model=job["model"])
    r = b._generate([int(job["seed"])], GenerationRequest(prompt=job["prompt"], seconds=float(job["sec"]),
                                                          steps=int(job["steps"]), cfg=float(job["cfg"])))
    audio, gain = post.peak_ceiling(r.audios[0], PEAK_DB)
    from pathlib import Path
    post.write(Path(job["out"]), audio, b.sample_rate, "wav")
    json.dump({"sample_rate": b.sample_rate, "device": b.device, "model_label": b.model_label,
               "generate_seconds": round(r.wall_seconds, 1), "included_model_load": r.included_model_load,
               "worker_seconds": round(time.time() - t0, 1), "ceiling_gain_db": round(gain, 2)},
              open(job["result"], "w", encoding="utf-8"))


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        return worker(sys.argv[2])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("words", nargs="?", help="曲調=…、雰囲気=…、楽器=…、テンポ=…、シード=…")
    ap.add_argument("--script", help="list the script's 「BGM：作る（…）」 lines")
    ap.add_argument("--sec", type=float, default=60.0)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--prompt-only", action="store_true")
    a = ap.parse_args()
    if a.script:
        gens, warn = from_script(open(a.script, encoding="utf-8").read())
        for w in warn:
            print("WARN", w)
        for k, g in gens.items():
            print(f"{k}: {g['text']}\n  -> {english(g)}")
        return
    if not a.words:
        ap.error("give the words or --script")
    attrs, warn = parse(a.words)
    for w in warn:
        print("WARN", w)
    prompt = english(attrs)
    print(prompt, f"({len(prompt[len(PREFIX):].split())} words)")
    print("cache:", os.path.join(CACHE, key_of(attrs, prompt)[:16] + ".wav"))
    if not a.prompt_only:
        print(ensure({**attrs, "text": a.words}, a.sec, a.no_cache))


if __name__ == "__main__":
    main()
