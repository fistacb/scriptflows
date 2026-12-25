"""A sample of lyric_ass.py on a finished run with spoken lines: each line becomes a "lyric" whose letters appear
when VOICEVOX says them (runs\\NAME\\voice\\*.json), every line with another motion, look, font and place.

  python tools\\lyric_sample.py RUN OUT.mp4
Uses the run's picture without its captions (clip01_shot_*.mp4, or clip01_*.mp4) and its finished sound.
"""
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lyric_ass  # noqa: E402
import mouth_rules  # noqa: E402

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runs")
STYLES = [("pop", "candy", "mochiy", "bottom"), ("rise", "white", "zenmaru", "right"), ("wipe", "sunset", "rocknroll", "bottom"),
          ("zoom", "candy", "dela", "center"), ("drop", "neon", "yusei", "bottom"), ("wave", "ink", "dela", "top"),
          ("spin", "candy", "mochiy", "left"), ("type", "white", "zenmaru", "bottom")]


def letter_times(text, query, start):
    """When each letter of the text is said: the query's morae in order, a small kana with the letter before it,
    a pause mark on the pause. Letters the morae do not cover (kanji) share what is left evenly."""
    speed = float(query.get("speedScale") or 1.0)
    t = start + float(query.get("prePhonemeLength") or 0.0) / speed
    morae = []
    for ph in query.get("accent_phrases") or []:
        for m in ph.get("moras") or []:
            d = (float(m.get("consonant_length") or 0) + float(m.get("vowel_length") or 0)) / speed
            morae.append((t, t + d, False))
            t += d
        if ph.get("pause_mora"):
            d = float(ph["pause_mora"].get("vowel_length") or 0) / speed
            morae.append((t, t + d, True))
            t += d
    out, i = [], 0
    for c in text:
        if c.isspace():
            continue
        pause = c in mouth_rules.PAUSE_SEC
        if pause:
            while i < len(morae) and not morae[i][2]:
                i += 1
        elif out and mouth_rules.hiragana(c) in mouth_rules.SMALL:
            out.append(list(out[-1]))
            continue
        else:
            while i < len(morae) and morae[i][2]:
                i += 1
        if i < len(morae):
            out.append([morae[i][0], morae[i][1]])
            i += 1
        else:
            out.append(list(out[-1]) if out else [start, start])
    return out, t


def main(run, out):
    folder = os.path.join(RUNS, run)
    cues = json.load(open(os.path.join(folder, "sound.json"), encoding="utf-8"))
    pic = sorted(glob.glob(os.path.join(folder, "clip01_shot_*.mp4")) or glob.glob(os.path.join(folder, "clip01_0*.mp4")))[-1]
    w, h = (int(x) for x in subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                            "stream=width,height", "-of", "csv=p=0", pic], capture_output=True, text=True).stdout.strip().split(",")[:2])
    lines = []
    for k, v in enumerate(cues["voice"]):
        q = json.load(open(os.path.join(folder, "voice", os.path.splitext(v["file"])[0] + ".json"), encoding="utf-8"))
        chars, end = letter_times(v["text"], q, v["start"])
        motion, look, font, pos = STYLES[k % len(STYLES)]
        lines.append({"text": v["text"], "start": v["start"], "end": end + 0.9, "chars": chars, "motion": motion, "look": look,
                      "font": font, "pos": pos})
        print(f"{v['start']:6.2f}-{end + 0.9:6.2f}  {motion}/{look}/{font}/{pos}  {v['text']}")
    ass = os.path.splitext(out)[0] + ".ass"
    print("events", lyric_ass.write(lines, ass, w, h))
    tmp = os.path.splitext(out)[0] + "_pic.mp4"
    lyric_ass.burn(pic, ass, tmp)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-i", os.path.join(folder, run + ".mp4"), "-map", "0:v",
                    "-map", "1:a", "-c", "copy", "-shortest", out], check=True)
    os.remove(tmp)
    print("DONE", out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
