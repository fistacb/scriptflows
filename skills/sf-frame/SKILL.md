---
name: sf-frame
description: >-
  Wrap finished videos, photos and GIFs into one showcase / portfolio-style video with HyperFrames (HTML + GSAP):
  title, one card per work (media, title, text, tags), a gallery, an ending, three themes (night / pop / note),
  one BGM track that ducks under the works' own audio, and landscape 1920x1080 or portrait 1080x1920 kept inside
  the short-video safe area. Use when asked to join scriptflows videos, make a showcase or reel of works,
  or put a template frame around finished clips.
---

# `sf-frame` — 出来た動画を仕上げフレームで包む

`sf-script-to-video` で作った動画や、写真・GIF を並べて、作品紹介の動画を1本書き出す。
描画は HyperFrames（HTML を headless Chrome で撮る）。以下は `SCRIPTFLOWS_DIR` のフォルダで実行する。

## 最初に

```powershell
cd hf
npm install          # hyperframes と gsap（版は package.json で固定）
cd ..
```

テレメトリは `showcase.py` が切ってから動かす（`HYPERFRAMES_NO_TELEMETRY=1`、`DO_NOT_TRACK=1`）。

## works.json を書く

見本は `showcase/works_sample.json`。パスは scriptflows のフォルダからの相対か絶対。

```json
{
  "title": "台本から3D演技", "subtitle": "作品紹介",
  "theme": "night",
  "size": "landscape",
  "bgm": {"file": "<使ってよい曲>.mp3", "volume": 0.35, "duck": 0.25},
  "works": [
    {"title": "走って、跳んで、踊る", "text": "ひとこと説明", "tags": ["Kimodo", "Blender"],
     "media": "runs/NAME/NAME.mp4", "from": 0, "sec": 7, "audio": false}
  ],
  "gallery": {"title": "見本のコマ", "images": ["a.png", "b.png"]},
  "ending": {"text": "ありがとうございました"}
}
```

- `media` は拡張子で切り替わる：動画（`from` 秒から `sec` 秒）、写真（ゆっくりズーム）、GIF（そのまま動く）。
- `audio: true` の作品だけ元の音を鳴らす。その間 BGM は `duck` 倍に下がる。曲が短ければくり返す。
- `theme`：`night`（紺地）、`pop`（明るいクリーム地）、`note`（紙の地・白縁の写真風）。
- 見出しは長さに合わせて字が縮む。`"\n"` で改行位置を指定できる。

## 書き出す

```powershell
python showcase\showcase.py works.json [--name NAME] [--theme pop] [--portrait] [--safe-guide] [--preview]
```

- 出力：`runs\showcase_NAME\NAME.mp4`、`render.log`、`timing.json`。
- `--portrait`：1080×1920。ショート動画アプリのボタンに隠れないよう、上300・下520・左右130px の内側に収める（`showcase.py` の `SAFE`）。
- `--safe-guide`：その範囲を赤い点線で重ねて書き出す（確かめ用）。
- `--preview`：書き出さずにブラウザで見る。
- 40秒ほどの動画で書き出しは1分前後（GPU は使わない）。

## 確かめ方

- `runs\showcase_NAME\page` で `hyperframes lint` が 0 件か。
- 数コマ切り出して、切り替わりで文字が重なっていないか、縦長なら点線の内側か。

## 注意

- 書体は `fonts/`（SIL OFL）。BGM は同梱していないので、使ってよい曲を各自で用意する。
- 字幕の差し替えだけなら `sf-script-to-video` の ffmpeg のほうが速い（約10秒）。HyperFrames は新しい見た目を足したいときに使う。
