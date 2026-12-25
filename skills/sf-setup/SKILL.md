---
name: sf-setup
description: >-
  Install and check everything scriptflows needs on a Windows + NVIDIA GPU PC: Python 3.10, uv, Blender 5.3,
  FFmpeg (full build), Kimodo and its weights (Hugging Face, license gates), VOICEVOX, Ollama, Node.js for
  HyperFrames, and the per-PC settings file. Use when setting up scriptflows, when check_env.py reports
  something missing, or when moving it to another PC.
---

# `sf-setup` — scriptflows を動かす準備

前提：**Windows ＋ NVIDIA の GPU**（Kimodo と Blender の描画に使う）。重み・キャッシュ・一時ファイルは空きの多いドライブに置く。

## 1. まず確かめる

```powershell
setx SCRIPTFLOWS_DIR "<scriptflows を置いたフォルダ>"
cd <scriptflows を置いたフォルダ>
python check_env.py      # そろっているもの／足りないものの一覧
python tools\paths.py    # 場所の設定（環境変数 > anim.config.json > 既定値）
```

場所を変えたいときは `anim.config.example.json` を `anim.config.json` に写して、変えたい行だけ残す（`anim.config.json` は git に入らない）。

## 2. 入れるもの

| もの | 入れ方 | メモ |
|---|---|---|
| Python 3.10 | python.org か `uv python install 3.10` | |
| uv | `winget install astral-sh.uv` | Kimodo の環境を作る |
| Blender 5.3 | blender.org（zip 版でよい） | PATH にないなら設定 `BLENDER_EXE` |
| FFmpeg（full build） | `winget install Gyan.FFmpeg` | 字幕に libass を使う |
| Kimodo | `powershell -File install_kimodo.ps1` | `kimodo-venv` を作る。必要なら設定 `MINGW_BIN` |
| 学習済みの重み | `dl_weights.ps1`、`dl_llama.ps1` | 先に `hf auth login`。Llama 3 は Hugging Face のページで規約に同意し、承認されてから取れる。Kimodo・TMR は NVIDIA Open Model License |
| VOICEVOX（CPU 版） | `winget install HiroshibaKazuyuki.VOICEVOX.CPU` | 声を使うとき。動画に「VOICEVOX:話者名」を書く |
| Ollama | `winget install Ollama.Ollama`、`ollama pull qwen3:8b` | ローカルの LLM（`--llm`）を使うとき |
| Claude Code | code.claude.com | 構造化とディレクションで `claude -p` を呼ぶ |
| Node.js 20 以上 | nodejs.org | `sf-frame` を使うとき。`cd hf; npm install` |

BGM の自動生成（`tools\bgm_gen.py`、stable-audio）は任意。使うなら audio-studio-mcp を入れて設定 `AUDIO_STUDIO_DIR` を書く（Stability AI Community License への同意が要る）。

## 3. 効果音と BGM

同梱していない（配布元の規約で再配布できない）。`sounds/出典.md` の表のとおり各自で取り、`sounds\se\`・`sounds\bgm\` に置く。BGM の配布元は自動取得が禁止なので、ブラウザで手で取る。なくても動画は作れる（その語が鳴らないだけ）。

## 4. 動くか試す

```powershell
python tools\structure.py scripts\test_cave.txt --out runs\cave_struct
python tools\script2video.py scripts\test_cave.txt --name cave --beats runs\cave_struct\beats.json --story runs\cave_struct\story.json
```
