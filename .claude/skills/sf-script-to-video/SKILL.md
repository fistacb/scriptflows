---
name: sf-script-to-video
description: >-
  Turn a Japanese plain-text script (台本) into a 3D-acted video: the script is structured once by an LLM,
  each sentence becomes motion (Kimodo text-to-motion, retargeted onto a Blender Mini_rig character),
  then camera, lighting, scenery, effects, edits, captions, voice (VOICEVOX) and sound are applied by rules
  and rendered in Blender. Cheap re-runs fix only sound, text, or staging. Use when asked to make a video
  from a script, fix a scene of a finished video, or write a script for scriptflows.
---

# `sf-script-to-video` — 台本から 3D 演技の動画を作る

台本（日本語のテキスト）を書くと、キャラが演技する動画になる。
scriptflows を置いたフォルダを環境変数 `SCRIPTFLOWS_DIR` に入れ、以下のコマンドはそのフォルダで実行する。
回答と報告は日本語で書く。

## 最初に

- `python check_env.py` で Blender・FFmpeg・Kimodo・VOICEVOX・Ollama などがそろっているかを見る。足りなければ `sf-setup` の手順で入れる。
- 場所の設定は `python tools\paths.py` で確かめる（環境変数 > `anim.config.json` > 既定値）。
- キャラ（Mini_rig の .blend と、同じフォルダの `character.json`）が要る。`--target` で指すか、設定 `ANIM_DEFAULT_TARGET` に書く。
  3DGS のキャラを使うときは `sf-splat-character` で組み立てた `target.blend` を指す。

## 台本の書き方

早見表は `docs/演出の層/台本の書き方.md`。書いたものだけが効く（書かなければ既定のまま）。
見本の台本は `scripts/`。最初の1本は `test_cave.txt`、機能を一通り使うのは `機能紹介.txt`。

## コマンド

```powershell
# 1. 構造化（LLM を1回呼ぶ。台本を直したときだけ）
python tools\structure.py scripts\台本.txt --out runs\NAME_struct
# 2. 生成から動画まで（GPU を使う所は setup\ext\gpu-run.ps1 経由で1つずつ流れる）
python tools\script2video.py scripts\台本.txt --name NAME --beats runs\NAME_struct\beats.json --story runs\NAME_struct\story.json
# 直す：runs\NAME\beats.json を書き換えて
python tools\script2video.py scripts\台本.txt --name NAME --beats runs\NAME\beats.json --resound   # 音だけ（数秒）
python tools\script2video.py scripts\台本.txt --name NAME --beats runs\NAME\beats.json --retext    # 文字だけ（約10秒）
python tools\script2video.py scripts\台本.txt --name NAME --beats runs\NAME\beats.json --reshoot   # カメラ・舞台・情景・効果・編集（描画だけ）
```

- `--quality final` で 1920×1080（既定は preview）。`--style anime` でトゥーンと輪郭線。
- `--text-engine hyperframes` で文字を HTML（HyperFrames）で描く（字幕は白文字に紺の縁取り、`place` は紙の札）。`place` の文字を「台本：右手を振る」のように「：」で区切ると、前半が赤いタグになる。既定の ffmpeg のほうが速い。
- `--plan-only` で動きを作らずに計画だけ確かめる。そのほかの引数は `python tools\script2video.py --help`。
- 出力は `runs\NAME\NAME.mp4`。

## できた動画を直す（ディレクション）

```powershell
# メモで直す（LLM を1回）。--apply なしなら変更点の一覧だけ出す
python tools\direct.py NAME --note "0:35 ここは寄りで" --note "s6 霧をもっと濃く" --apply
# 語が決まっている直しは LLM を呼ばない
python tools\direct.py NAME --set s2b1.shot=wide --set s5.scenery.air=fog --apply
```

やり直しは自動でいちばん安いものになる（音だけ → 付け直し、文字だけ → 焼き込み、演出やカメラ → 描画だけ、動きの文 → 生成から）。
スマホから直すときは `webapp/fusen/index.html`（付箋アプリ）と `python tools\notes_watch.py`。手順は `docs/演出の層/スマホ付箋_導入手順.md`。

## 仕上げ

できた動画をつないで、タイトル・作品カード・BGM・縦長などで包むときは `sf-frame` を使う。

## 注意

- 効果音と BGM のファイルは同梱していない（配布元の規約で再配布できない）。`sounds/出典.md` のとおり各自で取る。ないファイルの語は鳴らないだけ。
- VOICEVOX の声を使った動画には「VOICEVOX:話者名」の表記が要る。
- 1本のクリップは240秒まで。
