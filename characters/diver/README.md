# diver（潜水服の子）

scriptflows に同梱する見本のキャラ。潜水ヘルメットをかぶった小さな子で、頭にランプと旗、胸に封筒と錨のメダルを付けている。

![8方向から見たところ](turn.png)

| ファイル | 中身 |
|---|---|
| `target/target.blend` | 動画に使うキャラ（3DGS、約18万点。Mini_rig の骨に部品ごとに固く付けてある） |
| `target/character.json` | このキャラ用の動きの設定（腕の開き方など）。`target.blend` と同じフォルダに置く |
| `design/` | 元の絵 `source.png`（正面1枚）と、gs-mascot-modeling の設計 `design.json` |

## 使う

すぐ使える。紹介動画の台本で試すとき（scriptflows のフォルダで）：

```powershell
python tools\script2video.py scripts\海底のできること紹介.txt --name diver_intro --target characters\diver\target\target.blend `
  --story scripts\海底のできること紹介_story.json --beats scripts\海底のできること紹介_beats.json --seed 2 --text-engine hyperframes
```

- `--story` と `--beats` は、台本を LLM で構造化した結果。付けると LLM を呼ばずに同じ構成で作れる。自分の台本では付けない。
- 仕上げの画質は `--quality final`。
- BGM は同梱していない（`sounds/出典.md`）。
- いつもこのキャラを使うなら、設定 `ANIM_DEFAULT_TARGET` に `target.blend` の場所を書く。

口がないので、口パクは付かない。

## 出どころとライセンス

- 元の絵は作者が ChatGPT の画像生成で作ったもの。作者の確認のうえで、このリポジトリのライセンス（MIT）で同梱している。
- モデルは [gs-modelflows](https://github.com/fistacb/gs-modelflows) の安定版 `stable-2026-12-20.1` の gs-mascot-modeling で作った。正面1枚からなので、横と後ろの形と色は推定。

## 作り直す

途中のファイルは `runs/` に置く（git に入らない）。

```powershell
# 1. モデル（gs-modelflows の安定版、gs-mascot-modeling のフォルダで）
python -B scripts\mascot.py build <scriptflows>\characters\diver\design\design.json <scriptflows>\runs\diver_build
# 2. 動画用に組み立てる（scriptflows のフォルダで。$BL は Blender、$SK は skills\sf-splat-character\scripts）
& $BL -b --factory-startup --python $SK\make_base.py -- runs\diver_work\base --name 潜水服の子
python $SK\cfg_from_mascot.py runs\diver_build\model runs\diver_work --name 潜水服の子
& $BL -b --python $SK\build_target.py -- runs\diver_work\cfg.json
```

できた `runs\diver_work\target\target.blend` を `target/` に写す。`character.json` はここにあるものを使い続ける。
