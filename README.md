# scriptflows

**Write a script in plain Japanese, get a 3D-acted video.**
scriptflows turns a text script (台本) into a video where a 3D character acts each line: motion from text (Kimodo),
retargeted onto a Blender character, with camera, lighting, scenery, effects, edits, captions, voice and sound
chosen by rules. It runs on one Windows PC with an NVIDIA GPU and is driven by agent skills
(Claude Code, OpenAI Codex, Antigravity).

[日本語の説明はこちら → README.ja.md](README.ja.md)

[![scriptflows](docs/intro.jpg)](https://youtu.be/AzimGKIU_m0)

Intro video (about 1 minute, on YouTube). Its script: `scripts/海底のできること紹介.txt`.

## What it does

- **Script → video**: one LLM call structures the script; everything after runs on your PC.
- **Cheap fixes**: change only the sound (seconds), only the text (~10 s), or only the render, without regenerating motion.
- **Direction by notes**: "0:35 closer here", "s6 thicker fog" → only the affected scenes are redone. A phone sticky-note app can send notes.
- **3DGS characters**: use a Gaussian Splatting character (for example made with [gs-modelflows](https://github.com/fistacb/gs-modelflows)) with lip-sync and gaze.
- **Finishing frame**: wrap finished clips, photos and GIFs into a showcase video (themes, BGM, portrait for short-video apps) with HyperFrames.

## Skills

| Skill | Use it to |
|---|---|
| `sf-script-to-video` | write a script, make the video, fix it |
| `sf-splat-character` | assemble and render a 3DGS character |
| `sf-frame` | make a showcase video from finished works |
| `sf-setup` | install and check everything |

## Quick start

```powershell
git clone https://github.com/fistacb/scriptflows
cd scriptflows
setx SCRIPTFLOWS_DIR "$PWD"
python check_env.py                     # what is found / missing
python install_skills.py --target claude   # or codex / antigravity / all
```

Then ask your agent, for example: "scripts/test_cave.txt を動画にして".
A sample character (a little diver) is in `characters/diver/`; the script of its intro video is `scripts/海底のできること紹介.txt`.
Full setup: `skills/sf-setup/SKILL.md`.

## Requirements

Windows 10/11, NVIDIA GPU, Python 3.10, Blender 5.3, FFmpeg (full build), Kimodo with its weights.
Optional: VOICEVOX (voice), Ollama (local LLM), Claude Code (structuring and direction), Node.js 20+ (sf-frame).

## Licenses

- scriptflows code: MIT ([LICENSE](LICENSE)).
- `assets/mochitoon_v033/` and `assets/shatter_it/`: GPL-3.0 (their own LICENSE files).
- `fonts/`: SIL Open Font License 1.1.
- Not bundled, each user gets them under their own terms: Kimodo / TMR weights (NVIDIA Open Model License), Llama 3 (Meta license, gated), stable-audio (Stability AI Community License), sound effects and BGM (`sounds/出典.md`; redistribution is not allowed).
- Videos using VOICEVOX voices must credit "VOICEVOX:<speaker>".
