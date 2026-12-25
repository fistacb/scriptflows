"""VOICEVOX engine wrapper (声): text -> a wav and its mora timing (system Python, no extra packages).

  python tools\\voicevox.py --list                                  speakers and their style ids
  python tools\\voicevox.py --sample "こんにちは" --speakers 雨晴はう,冥鳴ひまり --out sounds\\voice_test
The engine is the CPU build installed with winget (HiroshibaKazuyuki.VOICEVOX.CPU): no VRAM, so it does not need
gpu-run. It is started when it is not running and left running (stop it with --stop).
Rules of use per speaker: sounds\\声の候補.md. Every use needs the credit 「VOICEVOX:話者名」.
"""
import glob
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

URL = "http://127.0.0.1:50021"
ENGINE_GLOB = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\HiroshibaKazuyuki.VOICEVOX*\VOICEVOX\vv-engine\run.exe")


def _call(path, data=None, timeout=120, method=None):
    req = urllib.request.Request(URL + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def running():
    try:
        return json.loads(_call("/version", timeout=3))
    except Exception:
        return None


def start(wait=120):
    """The engine's version; starts it first when it is not running."""
    v = running()
    if v:
        return v
    exe = sorted(glob.glob(ENGINE_GLOB))
    if not exe:
        sys.exit("VOICEVOX engine not found: winget install HiroshibaKazuyuki.VOICEVOX.CPU")
    subprocess.Popen([exe[-1], "--host", "127.0.0.1", "--port", "50021"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    t = time.time()
    while time.time() - t < wait:
        v = running()
        if v:
            return v
        time.sleep(1)
    sys.exit("VOICEVOX engine did not start")


def speakers():
    """{speaker name: {style name: id}}"""
    return {s["name"]: {st["name"]: st["id"] for st in s["styles"] if st.get("type", "talk") == "talk"}
            for s in json.loads(_call("/speakers"))}


def synth(text, style_id, wav, **scales):
    """Speak the text into WAV. Returns the audio query: its "accent_phrases" hold every mora with its vowel and
    lengths in seconds (what mouth_rules.py needs to follow the voice).
    scales: the query's own knobs, e.g. speedScale=1.1, pitchScale=0.03, intonationScale=1.2 (left alone when None)."""
    q = json.loads(_call(f"/audio_query?speaker={style_id}&text={urllib.parse.quote(text)}", data=b""))
    q.update({k: v for k, v in scales.items() if v is not None})
    open(wav, "wb").write(_call(f"/synthesis?speaker={style_id}", data=json.dumps(q).encode("utf-8"), timeout=600))
    return q


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--stop" in a:
        subprocess.call(["taskkill", "/F", "/IM", "run.exe"])
        sys.exit(0)
    print("engine", start())
    table = speakers()
    if "--list" in a:
        for name, styles in table.items():
            print(name, styles)
    if "--sample" in a:
        text, out = a[a.index("--sample") + 1], a[a.index("--out") + 1] if "--out" in a else "."
        names = a[a.index("--speakers") + 1].split(",") if "--speakers" in a else list(table)
        os.makedirs(out, exist_ok=True)
        for name in names:
            for style, sid in table.get(name, {}).items():
                wav = os.path.join(out, f"{name.replace('/', '')}_{style}.wav")
                t = time.time()
                synth(text, sid, wav)
                print(f"{name} / {style} (id {sid}) -> {wav}  {time.time() - t:.1f}s")
