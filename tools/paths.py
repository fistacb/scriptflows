"""Where things are on this PC, in one place.

Each setting is looked up in this order:
  1. an environment variable of the same name
  2. anim.config.json next to tools\\ (one per PC, not in git; copy anim.config.example.json)
     another file can be named with the environment variable ANIM_CONFIG
  3. the default below (portable: next to the repository, on PATH, or empty = feature off)

The anim folder itself is not a setting: it is the folder above this file.
Usage:  import paths as P;  P.ANIM, P.BLENDER_EXE, P.get("HF_HOME")
"""
import json
import os

TOOLS = os.path.dirname(os.path.abspath(__file__))
ANIM = os.path.dirname(TOOLS)

# Folders inside anim (follow the anim folder, not settings)
RUNS = os.path.join(ANIM, "runs")
LOGS = os.path.join(ANIM, "logs")
MOTIONS = os.path.join(ANIM, "motions")
PROMPTS = os.path.join(ANIM, "prompts")
LLM_WORK = os.path.join(ANIM, "llm_work")
CALL_LOG = os.path.join(LOGS, "llm_calls.jsonl")

CONFIG_FILE = os.environ.get("ANIM_CONFIG") or os.path.join(ANIM, "anim.config.json")

DEFAULTS = {
    "BLENDER_EXE": "blender",  # on PATH; or the full path of blender.exe
    "ANIM_DEFAULT_TARGET": "",  # the character .blend to use when a script names none
    "HF_HOME": os.path.join(os.path.expanduser("~"), ".cache", "huggingface"),
    "KIMODO_VENV": os.path.join(ANIM, "kimodo-venv"),
    "MINGW_BIN": "",  # folder of gcc (winlibs) if Kimodo needs it on PATH
    "GPU_RUN": os.path.join(ANIM, "setup", "ext", "gpu-run.ps1"),
    "GPU_LOG_DIR": os.path.join(ANIM, "logs", "gpu-run"),
    "AUDIO_STUDIO_DIR": "",  # audio-studio-mcp folder, only for BGM generation
    "NOTES_DIR": "",  # synced folder of the phone sticky-note app (optional)
    "EMB_CACHE_DIR": os.path.join(ANIM, "emb_cache"),
    "TMR_DB_DIR": os.path.join(ANIM, "tmr_db"),
    # used only by install_kimodo.ps1 (read there through tools\\paths.ps1)
    "UV_CACHE_DIR": "",
    "MINGIT_CMD": "",
    "PYTHON310": os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python310\python.exe"),
}


def _load_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    try:
        cfg = json.load(open(CONFIG_FILE, encoding="utf-8-sig"))
    except ValueError as e:
        raise SystemExit(f"paths: {CONFIG_FILE} is not valid JSON ({e})")
    unknown = sorted(k for k in cfg if k not in DEFAULTS and not k.startswith("_"))
    if unknown:
        raise SystemExit(f"paths: unknown setting(s) in {CONFIG_FILE}: {', '.join(unknown)}")
    return cfg


_CONFIG = _load_config()


def get(key):
    """The value of one setting: environment variable > anim.config.json > default."""
    if key not in DEFAULTS:
        raise KeyError(f"paths: no setting named {key}")
    return os.environ.get(key) or _CONFIG.get(key) or DEFAULTS[key]


BLENDER_EXE = get("BLENDER_EXE")
DEFAULT_TARGET = get("ANIM_DEFAULT_TARGET")
HF_HOME = get("HF_HOME")
KIMODO_VENV = get("KIMODO_VENV")
VENV_PY = os.path.join(KIMODO_VENV, "Scripts", "python.exe")
MINGW_BIN = get("MINGW_BIN")
GPU_RUN = get("GPU_RUN")
GPU_LOG_DIR = get("GPU_LOG_DIR")
AUDIO_STUDIO_DIR = get("AUDIO_STUDIO_DIR")
NOTES_DIR = get("NOTES_DIR")
EMB_CACHE_DIR = get("EMB_CACHE_DIR")
TMR_DB_DIR = get("TMR_DB_DIR")


if __name__ == "__main__":  # python tools\paths.py  -> what this PC uses, and where each value came from
    print(f"config file: {CONFIG_FILE} ({'found' if _CONFIG else 'none'})")
    print(f"ANIM = {ANIM}")
    for k in DEFAULTS:
        src = "env" if os.environ.get(k) else "config" if _CONFIG.get(k) else "default"
        print(f"{k} = {get(k)}  [{src}]")
