"""Sound rules (音): music and sounds laid under the joined video with ffmpeg, so they can be changed without
rendering again (script2video.py --resound).

    sound_mix.mix(video_in, video_out, spec)     -> the cue list it used (also written next to video_out)
    python tools\\sound_mix.py --measure           the loudness of every file in sounds\\ (sounds\\levels.json)
spec (from script2video.sound_spec; seconds are of the video):
    {"bgm": [{"track": "cave_glass", "start": 0.0, "volume": "normal", "sec": 1.5}, ...],   one per scene or change
     "se":  [{"kind": "thunder", "start": 12.0, "volume": "loud"},                          plays once
             {"kind": "walk", "start": 3.0, "end": 9.0}]}                                   goes on for a span
     "gen": {"gen1": {"曲調": [...], ...}}, "regen": False}   the words of bgm gen1/gen2/gen3 (bgm_gen.py makes or
                                                              reuses their file); regen: make them again (--no-cache)
One word of sound_vocab.py = one file. A track that goes on into the next entry (the same word) is not started
again; another track crosses into it over "sec" seconds; "none" lets the music fade out. The music fades out
over the last seconds of the video. Every file is brought to the loudness of its word first (measured once per
file, kept in sounds\\levels.json), so a new file needs no gain worked out by hand.
The picture is copied, not encoded again. Nothing here changes the speed or the pitch of a file.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sound_vocab as V  # noqa: E402

SOUNDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sounds")
LEVELS = os.path.join(SOUNDS, "levels.json")


MISSING = []  # (layer, word, file) whose sound file is not in sounds\ (not redistributable: see sounds\出典.md)


def path_of(layer, word):
    """The file of a word: layer "bgm" or "se". None when the word has no file, or the file is not there
    (then that word is silent)."""
    f = (V.BGM if layer == "bgm" else V.SE)[word][1]
    if not f:
        return None
    p = os.path.join(SOUNDS, layer, f)
    return p if os.path.exists(p) else None


for _layer, _words in (("bgm", V.BGM), ("se", V.SE)):
    for _w in _words:
        _f = (V.BGM if _layer == "bgm" else V.SE)[_w][1]
        if _f and not os.path.exists(os.path.join(SOUNDS, _layer, _f)):
            MISSING.append((_layer, _w, _f))
if MISSING:
    print(f"sound_mix: {len(MISSING)} sound file(s) not found in sounds\\ (see sounds\\出典.md); "
          "those words stay silent", file=sys.stderr)


# ---------------------------------------------------------------- loudness, measured once per file

def measure(path):
    """{"lufs", "peak", "sec"} of a file (ffmpeg loudnorm, first pass only)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr)
    j = json.loads(m.group(0)) if m else {}
    sec = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()

    def num(k):
        try:
            v = float(j.get(k))
            return v if v == v and abs(v) != float("inf") else None
        except (TypeError, ValueError):
            return None
    return {"lufs": num("input_i"), "peak": num("input_tp"), "sec": round(float(sec), 3) if sec else None}


def level(path):
    """The measured values of a file, from sounds\\levels.json (measured and added when the file is new or changed)."""
    table = json.load(open(LEVELS, encoding="utf-8")) if os.path.exists(LEVELS) else {}
    key = os.path.relpath(path, SOUNDS).replace("\\", "/")
    size = os.path.getsize(path)
    if (table.get(key) or {}).get("size") != size:
        table[key] = {**measure(path), "size": size}
        json.dump(table, open(LEVELS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return table[key]


def gain_db(path, target, volume):
    """dB to bring the file to the word's loudness, then the volume word on top. A file too short or too quiet to
    have a loudness is brought to a peak instead; no file is pushed over PEAK_DB before the volume word."""
    lv = level(path)
    peak = lv["peak"] if lv["peak"] is not None else 0.0
    g = (target - lv["lufs"]) if lv["lufs"] is not None and lv["lufs"] > -60 else (target + 12.0 - peak)
    return round(min(g, V.PEAK_DB - peak) + V.VOLUMES.get(volume, V.VOLUMES[V.DEFAULT_VOLUME])[1], 2)


# ---------------------------------------------------------------- the cue list

def bgm_cues(entries, length):
    """The plan's music entries -> pieces [{"track", "start", "end", "pos", "in", "out", "volume"}]: each plays the
    file from second "pos" between "start" and "end" of the video, fading in and out over "in" / "out" seconds
    (a piece runs "out" seconds past the next one's start, so the two cross)."""
    es = []
    for e in sorted((e for e in entries if 0 <= e["start"] < length), key=lambda e: e["start"]):
        if es and (es[-1]["track"], es[-1]["volume"]) == (e["track"], e["volume"]):
            continue  # the same music goes on
        if es and es[-1]["start"] == e["start"]:
            es.pop()  # two entries at one moment: the later one counts
        es.append(e)
    out, prev = [], None
    for e, nxt in zip(es, es[1:] + [None]):
        if e["track"] != V.DEFAULT_BGM:
            fade_in = float(e.get("sec", V.BGM_FADE))
            going_on = prev is not None and prev["track"] == e["track"]  # only the volume changes: no restart
            pos = round(prev["pos"] + e["start"] - prev["start"], 3) if going_on else 0.0
            if nxt is None:
                end, fade_out = length, min(V.END_FADE, length - e["start"])
            else:
                fade_out = float(nxt.get("sec", V.BGM_FADE))
                end = min(length, nxt["start"] + fade_out)
            out.append({"track": e["track"], "start": round(e["start"], 3), "end": round(end, 3), "pos": pos,
                        "in": round(min(fade_in, end - e["start"]), 3), "out": round(min(fade_out, end - e["start"]), 3),
                        "volume": e["volume"]})
            prev = out[-1]
        else:
            prev = None
    return out


def se_cues(entries, length):
    """The plan's sounds -> [{"kind", "start", "end" or None, "volume"}], those that start inside the video."""
    out = []
    for e in sorted(entries, key=lambda e: e["start"]):
        if not 0 <= e["start"] < length:
            continue
        end = min(length, e["end"]) if e.get("end") is not None else None
        if end is not None and end - e["start"] < 0.05:
            continue
        out.append({"kind": e["kind"], "start": round(e["start"], 3), "end": None if end is None else round(end, 3),
                    "volume": e.get("volume", V.DEFAULT_VOLUME)})
    return out


# ---------------------------------------------------------------- automatic sounds (only when asked for)

def auto(plan):
    """Sounds for the moments the other layers already have (sound_vocab.AUTO), in the plan's own form
    ({"kind", "sentence", "at", ...}), for the sentences plan["sound"]["auto"] covers (True = all, or [[a, b], ...]).
    A sound the plan gives itself for the same kind at the same moment is not doubled. No model asked."""
    import cast_vocab
    import fx_vocab
    import stage_vocab
    snd = plan.get("sound") or {}
    rng = snd.get("auto")
    if not rng:
        return []
    sents = [s for c in plan["clips"] for s in c["sentences"]]

    def inside(i):
        return rng is True or any(a <= int(i) < b for a, b in rng)
    out = []

    def add(kind, i, at, why, **more):
        if kind and inside(i):
            out.append({"kind": kind, "sentence": int(i), "at": at, "auto": why, **more})

    def cut(kind, sec):  # a long shimmer is cut to what it goes with
        return {"sec": max(2.5, sec + 0.5)} if kind in V.AUTO_CUT else {}
    for e in plan.get("effects") or []:
        kind = V.AUTO["effects"].get(e["kind"])
        if e["kind"] == "spell_cast":
            kind = V.AUTO_SPELL.get(e.get("color"), kind)
        add(kind, e["sentence"], e.get("at", "start"), "effect " + e["kind"],
            **cut(kind, float(e.get("sec") or fx_vocab.SEC[e["kind"]])))
    st = plan.get("stage") or {}
    for e in st.get("props") or []:
        kind = V.AUTO["props"].get(e["kind"])
        if kind and "use_sentence" in e:
            more = {"to_sentence": e["to_sentence"]} if V.SE[kind][2] == "scene" else cut(kind, stage_vocab.USE_SEC[e["kind"]])
            add(kind, e["use_sentence"], e.get("use_at", "start"), "prop " + e["kind"], **more)
    for e in plan.get("text") or []:
        add(V.AUTO["text"].get(e["kind"]), e["sentence"], e.get("at", "start"), "text " + e["kind"])
    for e in plan.get("edit") or []:
        add(V.AUTO["edit"].get(e["kind"]), e["sentence"], e.get("at", "start"), "edit " + e["kind"])
    sets = sorted(st.get("sets") or [], key=lambda e: e["sentence"])
    for e, nxt in zip(sets, sets[1:] + [None]):  # the sound of a place, as long as the scenes stay there
        kind, last = V.AUTO["sets"].get(e["set"]), (nxt["sentence"] if nxt else len(sents)) - 1
        prev = out[-1] if out and out[-1]["auto"] == "set " + e["set"] else None
        if prev and prev["to_sentence"] == e["sentence"] - 1 and inside(e["sentence"]):
            prev["to_sentence"] = last
        elif last >= e["sentence"]:
            add(kind, e["sentence"], "start", "set " + e["set"], to_sentence=last)
    for i, s in enumerate(sents):  # footsteps for the sentences that walk or run (a statue does not move)
        kind = next((k for pat, k in V.AUTO_MOTION if re.search(pat, s["text"], re.I)), None)
        if not kind or s.get("state") in cast_vocab.HOLD_STILL or not inside(i):
            continue
        prev = out[-1] if out and out[-1]["auto"] == "motion" and out[-1]["kind"] == kind else None
        if prev and prev["to_sentence"] == i - 1:
            prev["to_sentence"] = i
        else:
            add(kind, i, "start", "motion", to_sentence=i)
    own = {(e["kind"], int(e["sentence"]), str(e.get("at", "start"))) for e in snd.get("se") or []}
    own_span = {(e["kind"], int(e["sentence"])) for e in snd.get("se") or [] if V.SE[e["kind"]][2] != "once"}
    kept = []
    for e in out:  # two moments that give the same sound at once (a thunder spell and its lightning) sound once
        key = (e["kind"], e["sentence"], str(e["at"]).replace("0.0", "start"))
        if key not in own and (e["kind"], e["sentence"]) not in own_span:
            own.add(key)
            kept.append(e)
    return kept


# ---------------------------------------------------------------- music made for the script (BGM：作る)

def made_bgm(pieces, spec):
    """{word: file} for the gen1/gen2/gen3 pieces: bgm_gen.ensure with the words of spec["gen"][word], long enough
    for the furthest second a piece reads (a longer cached file is used as it is). spec["regen"] = make them again."""
    need = {}
    for c in pieces:
        if c["track"] in V.GEN_BGM:
            need[c["track"]] = max(need.get(c["track"], 0.0), c["pos"] + c["end"] - c["start"])
    if not need:
        return {}
    import bgm_gen
    gens = spec.get("gen") or {}
    missing = [w for w in need if not gens.get(w)]
    if missing:
        sys.exit(f"sound_mix: bgm {', '.join(missing)} has no words: the script needs as many 「BGM：作る（…）」 lines")
    return {w: bgm_gen.ensure(gens[w], sec, regen=bool(spec.get("regen"))) for w, sec in need.items()}


# ---------------------------------------------------------------- ffmpeg

def _delay(t):
    return f"adelay={int(round(t * 1000))}:all=1"


FORMAT = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"


def mix(video_in, video_out, spec):
    """Lay the spec's music and sounds under the video (picture copied). Returns the cues, also written to
    VIDEO_OUT's folder as sound.json. With nothing to play, video_out is the video without a sound track."""
    work = os.path.splitext(video_out)[0]
    length = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", video_in], capture_output=True, text=True, check=True).stdout.strip())
    cues = {"length": round(length, 3), "bgm": bgm_cues(spec.get("bgm") or [], length),
            "se": se_cues(spec.get("se") or [], length)}
    voices = []  # spoken lines (script2video.speak) that start inside the video, with their measured length
    for v in sorted(spec.get("voice") or [], key=lambda v: v["start"]):
        if 0 <= v["start"] < length and os.path.exists(v["file"]):
            voices.append({**v, "lv": measure(v["file"])})
    # ducking: while a line is spoken the music goes down by DUCK_DB, with DUCK_RAMP seconds to go down before the
    # line and to come back after it; lines closer than DUCK_JOIN stay ducked in between
    spans = []
    for v in voices:
        a, b = v["start"], v["start"] + float(v["lv"]["sec"] or 0.0)
        if spans and a - spans[-1][1] < V.DUCK_JOIN:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    duck = ""
    if spans and V.DUCK_DB < 0:
        r, low, expr = V.DUCK_RAMP, 10 ** (V.DUCK_DB / 20.0), "0"
        for a, b in spans:
            expr = f"max({expr}\\,clip((t-{a - r:.3f})/{r}\\,0\\,1)*clip(({b + r:.3f}-t)/{r}\\,0\\,1))"
        duck = f",volume='1-{1 - low:.4f}*{expr}':eval=frame"
    cues["duck"] = [[round(a, 3), round(b, 3)] for a, b in spans] if duck else []
    made = made_bgm(cues["bgm"], spec)
    inputs, chains, n = [], [], 0  # n: the ffmpeg input number of the cue (0 is the video)
    for c in cues["bgm"]:
        f, n = made.get(c["track"]) or path_of("bgm", c["track"]), n + 1
        c["file"], c["gain_db"] = os.path.basename(f), gain_db(f, V.BGM_LUFS, c["volume"])
        dur = c["end"] - c["start"]
        inputs += ["-stream_loop", "-1", "-i", f]
        chains.append(f"[{n}:a]{FORMAT},atrim=start={c['pos']:.3f}:end={c['pos'] + dur:.3f},asetpts=PTS-STARTPTS,"
                      f"afade=t=in:st=0:d={max(c['in'], 0.01):.3f},afade=t=out:st={max(0.0, dur - c['out']):.3f}:d={max(c['out'], 0.01):.3f},"
                      f"volume={c['gain_db']}dB,{_delay(c['start'])}{duck}[a{n}]")
    for c in cues["se"]:
        _, name, span, target = V.SE[c["kind"]]
        f, n = path_of("se", c["kind"]), n + 1
        c["file"], c["gain_db"] = name, gain_db(f, target, c["volume"])
        steps = [FORMAT]
        if c["end"] is None:
            inputs += ["-i", f]
        else:  # for a span: cut with a fade at the end; a footstep or a place's sound is repeated when the file is shorter
            dur = c["end"] - c["start"]
            inputs += (["-stream_loop", "-1"] if span != "once" else []) + ["-i", f]
            steps += [f"atrim=end={dur:.3f}", "asetpts=PTS-STARTPTS"]
            if span != "once":
                steps.append(f"afade=t=in:st=0:d={min(V.SE_FADE, dur / 2):.3f}")
            steps.append(f"afade=t=out:st={max(0.0, dur - V.SE_FADE):.3f}:d={min(V.SE_FADE, dur):.3f}")
        chains.append(f"[{n}:a]" + ",".join(steps + [f"volume={c['gain_db']}dB", _delay(c["start"])]) + f"[a{n}]")
    cues["voice"] = []
    for v in voices:  # the lines themselves, as they are
        lv, n = v["lv"], n + 1
        peak = lv["peak"] if lv["peak"] is not None else 0.0
        g = (V.VOICE_LUFS - lv["lufs"]) if lv["lufs"] is not None and lv["lufs"] > -60 else (V.PEAK_DB - peak)
        c = {"kind": "voice", "text": v.get("text", ""), "start": round(v["start"], 3), "end": None,
             "file": os.path.basename(v["file"]), "gain_db": round(min(g, V.PEAK_DB - peak), 2)}
        cues["voice"].append(c)
        inputs += ["-i", v["file"]]
        chains.append(f"[{n}:a]{FORMAT},volume={c['gain_db']}dB,{_delay(c['start'])}[a{n}]")
    json.dump(cues, open(os.path.join(os.path.dirname(video_out), "sound.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    if not chains:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video_in, "-map", "0:v", "-c", "copy", video_out], check=True)
        return cues
    n = len(chains)
    last = "".join(f"[a{i}]" for i in range(1, n + 1)) + (f"amix=inputs={n}:normalize=0:dropout_transition=0," if n > 1 else "anull,")
    chains.append(last + f"alimiter=limit=0.89:level=disabled,atrim=end={length:.3f},apad=whole_dur={length:.3f}[out]")
    fs = work + "_sound_filter.txt"
    open(fs, "w", encoding="utf-8").write(";\n".join(chains))
    tmp = work + "_mixing.mp4"  # video_out is replaced only by a finished mix
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video_in, *inputs, "-/filter_complex", fs, "-map", "0:v",
                    "-map", "[out]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{length:.3f}", "-movflags",
                    "+faststart", tmp], check=True)
    os.replace(tmp, video_out)
    return cues


def line(c):
    """One cue as a line of the run's printout."""
    name = c.get("track") or c["kind"]
    span = f"{c['start']:g}s" + (f"-{c['end']:g}s" if c.get("end") is not None else "")
    return f"{name} {span} ({c['file']}, {c['gain_db']:+g} dB" + (f", from {c['pos']:g}s" if c.get("pos") else "") + ")"


if __name__ == "__main__":
    if "--measure" in sys.argv:
        for layer, words in (("bgm", V.BGM), ("se", V.SE)):
            for w in words:
                p = path_of(layer, w)
                if p:
                    lv = level(p)
                    print(f"{layer} {w}: {os.path.basename(p)}  {lv['lufs']} LUFS, peak {lv['peak']} dB, {lv['sec']} s")
    else:
        print(__doc__)
