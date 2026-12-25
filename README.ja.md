# scriptflows

**ふつうの日本語で台本を書くと、3D のキャラが演技する動画になる。**
台本の1文ごとに、文から動きを作り（Kimodo）、Blender のキャラに乗せ、カメラ・照明・情景・効果・編集・字幕・声・音をルールで決めて描きます。
Windows ＋ NVIDIA の GPU の PC 1台で動き、エージェントのスキル（Claude Code、OpenAI Codex、Antigravity）から使います。

[English → README.md](README.md)

[![scriptflows](docs/intro.jpg)](https://youtu.be/AzimGKIU_m0)

紹介動画（約1分）。画像を押すと YouTube で開きます。台本は `scripts/海底のできること紹介.txt`。

## できること

- **台本から動画**：台本の構造化に LLM を1回呼ぶだけで、あとは PC の中で動画まで作る。
- **安く直す**：音だけ（数秒）、文字だけ（約10秒）、描画だけ、を動きを作り直さずにやり直せる。
- **メモで直す**：「0:35 ここは寄りで」「s6 霧をもっと濃く」と書くと、その場面だけ作り直す。スマホの付箋アプリからも送れる。
- **スプラットのキャラ**：ガウススプラットのキャラ（[gs-modelflows](https://github.com/fistacb/gs-modelflows) で作ったものなど）に、口パクと目線を付けて出せる。
- **仕上げフレーム**：できた動画・写真・GIF を、タイトルや作品カード、BGM 付きの紹介動画にまとめる（テーマ3種、ショート動画向けの縦長）。HyperFrames を使う。

## スキル

| スキル | 使いどころ |
|---|---|
| `sf-script-to-video` | 台本を書く、動画にする、直す |
| `sf-splat-character` | スプラットのキャラを組み立てて撮る |
| `sf-frame` | できた作品から紹介動画を作る |
| `sf-setup` | 必要なものを入れて確かめる |

## はじめかた

```powershell
git clone https://github.com/fistacb/scriptflows
cd scriptflows
setx SCRIPTFLOWS_DIR "$PWD"
python check_env.py                        # そろっているもの／足りないもの
python install_skills.py --target claude   # codex / antigravity / all も可
```

あとはエージェントに「scripts/test_cave.txt を動画にして」のように頼みます。
見本のキャラ（潜水服の子）が `characters/diver/` に入っています。紹介動画の台本は `scripts/海底のできること紹介.txt` です。
くわしい準備は `skills/sf-setup/SKILL.md`。

## 必要なもの

Windows 10/11、NVIDIA の GPU、Python 3.10、Blender 5.3、FFmpeg（full build）、Kimodo と重み。
任意：VOICEVOX（声）、Ollama（ローカルの LLM）、Claude Code（構造化とディレクション）、Node.js 20 以上（sf-frame）。

## ライセンス

- scriptflows のコード：MIT（[LICENSE](LICENSE)）。
- `assets/mochitoon_v033/` と `assets/shatter_it/`：GPL-3.0（それぞれの LICENSE）。
- `fonts/`：SIL Open Font License 1.1。
- 同梱していないもの（各自がそれぞれの規約で入手）：Kimodo・TMR の重み（NVIDIA Open Model License）、Llama 3（Meta のライセンス、承認制）、stable-audio（Stability AI Community License）、効果音と BGM（`sounds/出典.md`、再配布不可）。
- VOICEVOX の声を使った動画には「VOICEVOX:話者名」の表記が要る。
