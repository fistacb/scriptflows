# scriptflows Agent Instructions

scriptflows turns a Japanese plain-text script (台本) into a 3D-acted video on one Windows + NVIDIA PC:
LLM structuring → Kimodo text-to-motion → retarget onto a Blender Mini_rig character → camera, lighting,
scenery, effects, edits, captions, voice and sound by rules → Blender render → FFmpeg.
It works with **Claude Code**, **OpenAI Codex** and **Antigravity**.

## Available Skills (`skills/`)

1. **`sf-script-to-video`** — write a script, make the video, and fix it cheaply (sound only, text only, render only) or by notes (`direct.py`).
2. **`sf-splat-character`** — assemble a 3DGS `.ply` character (for example from [gs-modelflows](https://github.com/fistacb/gs-modelflows)) as a Mini_rig character and render it.
3. **`sf-frame`** — wrap finished videos, photos and GIFs into a showcase video with HyperFrames (themes, BGM, portrait with safe area).
4. **`sf-setup`** — install and check the tools, weights and per-PC settings.

## Repository Layout

- `tools/` — the pipeline (`script2video.py`, `structure.py`, `direct.py`, rules, retarget, render helpers). `tools/paths.py` holds every location.
- `docs/` — how to write scripts and what each rule layer does (Japanese).
- `characters/diver/` — the bundled sample character (`target/target.blend`, its design and how to rebuild it).
- `scripts/` — sample scripts. `inputs/` — small inputs for tests.
- `showcase/` — the `sf-frame` template. `hf/` — pinned HyperFrames / GSAP (`npm install`).
- `assets/` — Blender add-ons and presets (GPL-3.0 parts keep their own LICENSE). `fonts/` — OFL fonts.
- `setup/` — `gpu-run.ps1` (one GPU job at a time) and setup notes. `webapp/` — the phone sticky-note app.
- `skills/` — canonical skill definitions. `.claude/skills/`, `.agents/skills/`, `.agent/skills/` are copies made by `python install_skills.py --sync-repo`.

## Settings (No Hardcoded Paths)

Every location comes from `tools/paths.py`: environment variable > `anim.config.json` (gitignored; copy `anim.config.example.json`) > default.

- `SCRIPTFLOWS_DIR` — this folder (used by globally installed skills).
- `BLENDER_EXE` — Blender 5.3 (default `blender` on PATH).
- `ANIM_DEFAULT_TARGET` — the character `.blend` used when a script names none.
- `HF_HOME`, `KIMODO_VENV`, `MINGW_BIN` — Kimodo and its weights.
- `GPU_RUN`, `GPU_LOG_DIR` — the GPU queue. `NOTES_DIR`, `AUDIO_STUDIO_DIR` — optional features.

Run `python check_env.py` first.

## Working Rules

- Never hardcode user-specific absolute paths, user names or character-specific constants into tools.
- Keep generated `.blend`, `.mp4`, frames and logs inside the gitignored `runs/` and `logs/`.
- Do not add sound effect or BGM files: their sources forbid redistribution (`sounds/出典.md`).
- Run GPU work through `setup/ext/gpu-run.ps1`; never stop other people's processes.
- When editing any file under `skills/`, run `python install_skills.py --sync-repo`.
- Answer and report in Japanese unless the user writes in another language.
