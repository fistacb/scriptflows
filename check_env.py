#!/usr/bin/env python3
"""Show what scriptflows can find on this PC, and what is missing.

  python check_env.py

Nothing is installed or changed. Required items decide the exit code (1 if any is missing);
optional items only matter for the features named next to them.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import paths as P  # noqa: E402

rows: list[tuple[str, bool, bool, str]] = []  # (name, ok, required, note)


def add(name: str, ok: bool, required: bool, note: str = "") -> None:
    rows.append((name, ok, required, note))


def run(cmd: list[str]) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                           encoding="utf-8", errors="replace")
        return (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return None


def http_json(url: str):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def main() -> int:
    add("Python 3.10+", sys.version_info >= (3, 10), True, sys.version.split()[0])

    exe = P.BLENDER_EXE
    found = shutil.which(exe) or (exe if os.path.isfile(exe) else None)
    ver = run([found, "--version"]) if found else None
    add("Blender 5.3", bool(ver and "Blender 5." in ver), True,
        (ver.splitlines()[0] if ver else f"not found: {exe} (setting BLENDER_EXE)"))

    ff = run(["ffmpeg", "-hide_banner", "-filters"]) if shutil.which("ffmpeg") else None
    add("FFmpeg", ff is not None, True, "" if ff else "not on PATH")
    add("FFmpeg libass (captions)", bool(ff and " ass " in ff), True,
        "" if ff and " ass " in ff else "use a full build (e.g. winget install Gyan.FFmpeg)")

    add("Kimodo venv", os.path.isfile(P.VENV_PY), True,
        P.KIMODO_VENV if os.path.isfile(P.VENV_PY) else f"run install_kimodo.ps1 ({P.KIMODO_VENV})")
    add("Hugging Face cache", os.path.isdir(P.HF_HOME), True,
        P.HF_HOME if os.path.isdir(P.HF_HOME) else "run hf auth login, then dl_weights.ps1 / dl_llama.ps1")

    target = P.DEFAULT_TARGET
    add("Character (.blend)", bool(target) and os.path.isfile(target), False,
        target if target and os.path.isfile(target) else "set ANIM_DEFAULT_TARGET or pass --target")

    add("Claude Code CLI (structure / direct)", shutil.which("claude") is not None, False)

    vv = http_json("http://127.0.0.1:50021/version")
    add("VOICEVOX engine (voice)", vv is not None, False, f"version {vv}" if vv else "start VOICEVOX")

    ol = http_json("http://127.0.0.1:11434/api/tags")
    add("Ollama (--llm)", ol is not None, False,
        ", ".join(m.get("name", "") for m in (ol or {}).get("models", [])[:4]) if ol else "start Ollama")

    node = run(["node", "--version"]) if shutil.which("node") else None
    add("Node.js 20+ (sf-frame)", bool(node and node.strip().lstrip("v").split(".")[0].isdigit()
                                       and int(node.strip().lstrip("v").split(".")[0]) >= 20), False,
        node.strip() if node else "not on PATH")
    hf_bin = os.path.join(ROOT, "hf", "node_modules", ".bin")
    add("HyperFrames (sf-frame)", os.path.isdir(hf_bin), False,
        "" if os.path.isdir(hf_bin) else "cd hf; npm install")

    se = os.path.join(ROOT, "sounds", "se")
    n_se = len(os.listdir(se)) if os.path.isdir(se) else 0
    add("Sound effects / BGM files", n_se > 0, False,
        f"{n_se} files in sounds\\se" if n_se else "not bundled; see sounds\\出典.md")

    for k in ("NOTES_DIR", "AUDIO_STUDIO_DIR"):
        v = P.get(k)
        add(f"{k} (optional)", bool(v) and os.path.isdir(v), False, v or "not set")

    width = max(len(r[0]) for r in rows)
    missing = 0
    for name, ok, req, note in rows:
        mark = "OK " if ok else ("NG " if req else "-- ")
        if not ok and req:
            missing += 1
        print(f"[{mark}] {name.ljust(width)}  {note}")
    print()
    print("required items missing: %d" % missing if missing else "all required items found")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
