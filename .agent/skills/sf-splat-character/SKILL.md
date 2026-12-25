---
name: sf-splat-character
description: >-
  Assemble a 3D Gaussian Splatting character (.ply, Blender 5.3 GAUSSIAN_SPLAT point cloud) as a Mini_rig
  character for scriptflows: an invisible proxy mesh with automatic weights drives the splats through Geometry
  Nodes, the mouth is driven by GN values (vowel table) and the gaze by eye_L / eye_R bones. Then make a clip
  from a scriptflows run (BVH + shots.json), render it through gpu-run, add sound and captions, and compare
  with an earlier version. Use for "put a splat / 3DGS character in the video", splat lip-sync or gaze,
  or rebuilding a splat character. Characters can come from gs-modelflows.
---

# `sf-splat-character` — スプラットのキャラを組み立てて撮る

3DGS の `.ply`（たとえば [gs-modelflows](https://github.com/fistacb/gs-modelflows) で作ったキャラ）を、scriptflows の Mini_rig キャラとして動かす。
以下、Blender は `$BL`（設定 `BLENDER_EXE`、PATH にあれば `blender`）、このスキルの `scripts\` は `$SK`、scriptflows のフォルダは `$env:SCRIPTFLOWS_DIR`。
設定の雛形：`examples\template_splat.json`。回答と報告は日本語で書く。

## 考え方

- スプラットは骨で直接動かせない（点群にアーマチュアは効かない）。点群から**見えない代理メッシュ** `splat_proxy` を作って自動ウェイトで骨に付け、GN `splat_bind` で各点を代理メッシュの最寄りの面に追従させる（位置は面の移動、向きは点の法線の回転）。
- 代理メッシュはカメラに映らず、影だけ落とす。
- 口はシェイプキーではなく GN の Value ノード `mouth_sx`（横の倍率）/ `mouth_sz`（縦の開き）。`key_mouth.py` が shots.json の `face.mouth` からキーを打つ。
- 目は点を本体から切り離して `splat_eye_L` / `splat_eye_R` にし、骨 `eye_L` / `eye_R`（head の子）に親子付けする。目線は `eye_L` を回す（`eye_R` は写すだけ）。
- scriptflows の `tools\` は**書き換えない**。足りないところはこのスキルの包み（`shoot_wrap.py` など）で足す。
- 骨の名前と骨組みは土台の Mini_rig キャラ（`src_blend`）から借りる。リターゲットと撮影の道具がその名前を前提にしているため。

## 用意するもの

| もの | 置き場の例 | メモ |
|---|---|---|
| スプラット `master.ply` | `<作業>\src\master.ply` | 正面 -Y、キャラの左 +X、Z 上、単位 m（身長 約 1） |
| 骨の位置 `rig_skeleton.json` | `<作業>\src\rig_skeleton.json` | 腕（upper_arm/forearm/hand の _L/_R）と目（eye_L/eye_R の head = 眼球の中心、limits_deg）。gs-modelflows の `gs-character-rig` が出す |
| Mini_rig の土台 .blend | 設定の `src_blend` | 骨の名前・シーン。手持ちがなければ `make_base.py` で一から作る（下の 0.） |
| 動画の run | `runs\<名前>\` | `sf-script-to-video` の出力：`clip01.bvh`、`clip01_nod.json`、`clip01_bow.json`、`clip01_shots.json`、音入りの `<名前>.mp4`、文字の `.ass` |

- 素材はコピーして使う（元は書き換えない）。他の人が作った素材は、そのライセンスを先に確かめる。
- 作業フォルダ（例 `runs\<名前>_splat`）の下に `src\ target\ clip\ shots\ out\` を置く。

## 手順

### 0. gs-modelflows のキャラから始めるとき（土台も設定も自動）
gs-mascot-modeling（安定版 stable-2026-12-20.1 以降）でビルドした `model/`（`static.ply`、`skeleton.json`）があれば、土台と設定を作れる。
```powershell
& $BL -b --factory-startup --python $SK\make_base.py -- <作業>\base --name <キャラの名前>
python $SK\cfg_from_mascot.py <ビルド>\model <作業> --name <キャラの名前>
```
- `make_base.py`：Mini_rig の骨（名前と親子、足の IK 用の骨）、追従カメラ、明かり、地面だけの `base.blend` と `character.json`。外の .blend は要らない。`character.json` には `"arm_fix": {"off": true}` が入る（たいまつ探検家用の腕の補正を新しいキャラに掛けない）。
- `cfg_from_mascot.py`：mascot の骨（pelvis・chest・head、`upper_arm_L` など）から `cfg.json` と `src\rig_skeleton.json` を書き、`static.ply` を `src\master.ply` に写す。口と目の骨は書かない（ないキャラは手順 3 で `-Mouth none`）。
- **固い付け方（rigid）**：model に `weights.bin` と `rig.ply` があれば、点ごとに部品の骨を `src\point_bone.npy` に書き、`cfg.json` に `"rigid"` を入れる。`build_target.py` は点をその骨にそのまま付ける（曲がらない）。ヘルメットや金属の体、ロボット、マスコットはこちら。骨のない部品（旗など）は親の骨に乗る。柔らかい服や髪で曲げたいときは `--soft`（見えない網に追従する前の方式）。
- そのあと手順 2 へ。見本は `characters/diver/`。


### 1. 設定を書く
`examples\template_splat.json` を作業フォルダに `cfg.json` として写して直す。キャラごとに決める値：
- `scale`（ply → rig の倍率）と `z_offset`（足の裏の Z）。変換は `T(p) = (-x·S, -y·S, z·S + z_offset)`（Z 軸まわり 180°）。
- `bones`：体・脚・髪・スカートの骨の head / tail（スプラットの座標）。左だけ書けば右は x を反転して `mirror_x_shift` を足す（点群の中心が x=0 から少しずれているとき）。腕は `arms_from_skeleton` で rig_skeleton.json から取る。
- `mouth`：口の中心、口の中の点（赤みが強く暗い点）と唇の範囲。ply の点の色と位置を見て決める。
- `eyes`：眼球の点の番号の範囲と半径。眼球が別の点として入っていない素材なら `"eyes"` を消す（目の骨は作らない）。
- `keep`：土台から残す小物。`character`：名前、輪郭線を付けないもの、顔の大きさ（カメラの顔の寄り用）。

### 2. 組み立て（build_target）
```powershell
& $BL -b --python $SK\build_target.py -- <作業>\cfg.json > <作業>\target\build.log 2>&1
```
20 秒ほどで `target\target.blend` と `target\character.json` ができる。ログで見るところ：
- `REMOVE`：消した土台のメッシュ。`KEEP`：残した小物（手の骨の子のままか）。
- `MOUTH inner N lip pts M`：口の点の数。0 なら `mouth` の範囲がずれている。
- `PROXY ... unweighted verts`：ウェイトのない頂点。多いと置いていかれる点が出る。
- `V2 bind: fixed`、`EYES {...}`：目の点の数と、目のまわりで髪のウェイトを外した頂点の数。

### 3. クリップを作る（make_clip、CPU だけ）
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File $SK\make_clip.ps1 -Work <作業> -Mv runs\<名前> -Clip clip01 -Mouth vowel
```
中で順に：
1. `set_gn.py off`：`target_nogn.blend`（リターゲットはメッシュの外形を読むので、点群の GN を切っておく）。
2. `tools\retarget_kimodo.py`：BVH をリターゲット → `clip\clip01_raw.blend`。
3. `tools\sway_bake.py`：髪とスカートの揺れ → `clip01_sway.blend`。
4. `key_mouth.py`：run の `clip01_shots.json` の `face.mouth` から口のキー → `clip01_vowel.blend`。GN はここで入れ直す。
- `-Mouth openclose` にすると母音を区別せず開け閉めだけ。`-Mouth none` は口のないキャラ（GN を入れ直すだけ）。
- 母音の表（mouth_sx, mouth_sz）：a (1, 1)、i (1.3, 0.45)、u (0.65, 0.6)、e (1.15, 0.6)、o (0.75, 0.85)、閉じ (1, 0.15)。

### 4. 撮影用の shots.json
```powershell
python $SK\make_shots.py runs\<名前>\clip01_shots.json <作業>\target\character.json <作業>\shots\normal.json normal
```
`normal`：トゥーンなし（スプラットそのままの見た目）。`anime`：トゥーンと輪郭線。どちらも character を新しいキャラだけにする（土台のシェイプキー指定が残ると失敗するため）。

### 5. 撮る前の確認（静止画）
```powershell
& $BL -b <作業>\clip\clip01_vowel.blend --python $SK\face_stills.py -- <作業>\out\check 120,200,300
```
- `rest_gaze_*.png`：目線（正面・左右 20°・上 12°・下 15°・左 40°）。左 40° は制限で 20° で止まるのが正しい。`log.json` の L と R が同じ角度か。
- `f120.png` など：撮影カメラで 1920×1080。顔の破れ、ぼけ、置いていかれた点を見る。
- 直すなら設定を直して手順 2 から。

### 6. 撮る（gpu-run 経由）
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File $SK\run_shoot.ps1 -Work <作業> -Name normal_vowel -Clip clip\clip01_vowel.blend -Shots shots\normal.json -MaxF 480 -Res 1920x1080
```
- `setup\ext\gpu-run.ps1` を通して、GPU の空きを待ってから描く。他のプロセスは止めない。
- 既定のしきい値は VRAM 5000 MB / RAM 4000 MB。足りないときは `-MinFree` / `-MinRam` で下げる。
- 目安：1080p・480 フレーム（16 秒）・EEVEE 32 サンプルで描画 4 分ほど（RTX クラスの GPU、VRAM +3 GB 前後）。
- `-MaxF 0` で全編。長いので、全編を撮るのは頼まれたときだけ。
- 出力：`out\<Name>\shot_0001-0480.mp4`（音なし）、`result.json`、`vram.csv`、`blender.log`。

### 7. 音と文字を重ねる
```powershell
cd <作業>\out\<Name>
ffmpeg -i shot_0001-0480.mp4 -i <run>\<名前>.mp4 -filter_complex "[0:v]ass='<run の .ass>':fontsdir='<scriptflows>/fonts'[v]" -map "[v]" -map 1:a -t 16 -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k <Name>.mp4
```
`-t` は撮った長さ（秒）。フィルタの中のドライブ名は `D\:/…` のように `:` の前に `\` を付ける。

### 8. 比べて確かめる
```powershell
python $SK\compare_frames.py <前>.mp4 "前の版" <今>\shot_0001-0480.mp4 "今の版" <今>\compare.png 120:x0,y0,x1,y1 200:x0,y0,x1,y1
```
- 枠は 1920×1080 での顔の位置。手順 5 の `f<N>.png` で枠に顔が入っているか先に確かめる。
- 見るところ：顔の破れ・ぼけ、口の形が母音どおりか、目線が左右でそろっているか、手を上げたところ、床の影。

## つまずきやすいところ

- **面の法線で回すと破れる**：代理メッシュの面の法線を取ると、休みの姿勢でも面ごとに余計な回転が入り、顔が裂けてにじむ。休みの位置に戻した直後に**点の法線 `rest_n`** を保存して使う（`splat_lib.fix_bind`）。古いクリップは `patch_clip_v2.py` で直せる：`& $BL -b clip\X.blend --python $SK\patch_clip_v2.py -- cfg.json clip\X_v2.blend`。
- **目線がそろわない**：眼球の点が髪の骨のウェイトを拾うと左右で別々に動く。目の点を切り離して骨に付け、目のまわりの代理メッシュから髪のウェイトを外す（`add_eyes`）。
- **目の骨の軸**：ロールをワールドの Z 上にそろえてあるので、`eye_L` のローカル X = 上下（+ が上）、Z = 左右（+ がキャラの左）。制限は X −15..12、Z ±20、Y 固定。`eye_R` は LOCAL 同士の COPY_ROTATION。
- **REST では回転が効かない**：目線の試しはアクションを外してポーズを 0 にしてから回す（`face_stills.py` はそうしている）。
- **リターゲットは GN を切って**：`target_nogn.blend` を使う（make_clip がやる）。撮るクリップは GN を入れ直したもの（key_mouth がやる）。
- **PowerShell 5.1 の Set-Content / Get-Content は UTF-8 の日本語が化けることがある**：日本語を含むファイルは Python（`encoding="utf-8"`）で書く。
- **素材の限界**：手を大きく上げたところのぼけや、髪の裏・靴の下の色むらは ply に入っているもので、組み立てでは直らない。

## スクリプト一覧（`scripts\`）

| ファイル | 使い方 | すること |
|---|---|---|
| `build_target.py` | `$BL -b --python build_target.py -- cfg.json` | 組み立て一式 → `target.blend`、`character.json` |
| `splat_lib.py` | build_target / patch から import | `fix_bind`（点の法線）、`add_eyes`（目の骨と目の点） |
| `make_base.py` | `$BL -b --factory-startup --python make_base.py -- OUT_DIR [--name 名前]` | 一から Mini_rig の土台（骨・カメラ・明かり・地面）|
| `cfg_from_mascot.py` | `MODEL_DIR WORK [--name 名前] [--soft]` | gs-mascot-modeling の model から cfg.json と rig_skeleton.json（既定は固い付け方の point_bone.npy も）|
| `set_gn.py` | `-- on|off OUT.blend` | splat_bind の GN の入り切り |
| `make_clip.ps1` | `-Work -Mv -Clip [-Mouth]` | GN 切り → リターゲット → 揺れ → 口のキー |
| `key_mouth.py` | `-- SHOTS.json vowel|openclose|none OUT.blend` | 口のキー、GN 入り |
| `make_shots.py` | `RUN_SHOTS CHARACTER OUT [normal|anime]` | 撮影用 shots.json |
| `face_stills.py` | `-- OUT_DIR [フレーム] [CAMS.json]` | 目線と姿勢の静止画、`log.json` |
| `shoot_wrap.py` | run_shoot が使う | apply_shots.py を走らせ、解像度・フレーム数・サンプル数を環境変数で渡す |
| `run_shoot.ps1` | `-Work -Name -Clip -Shots [-MaxF -Res -MinFree -MinRam]` | gpu-run で撮影、VRAM の記録、`result.json` |
| `patch_clip_v2.py` | `-- cfg.json OUT.blend` | 古いクリップに法線の直しと目の骨を足す |
| `compare_frames.py` | `OLD "名" NEW "名" OUT.png f:x0,y0,x1,y1 ...` | 2本の動画を全体と顔の切り抜きで並べる |
