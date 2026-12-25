# カメラと照明のルール（フェーズ5）

2026-10-10 作成。PCの `<scriptflows>\tools\` に反映済み（このフォルダは控え）。元の `retarget_kimodo.py` と `script2video.py` は `<scriptflows>\tools\_old\20261010_cam\` に残してある。

## 仕組み
- カメラと照明は Kimodo もテキストエンコードも通さない。固定の語彙を Blender の Python ルールで実装し、LLM は beats.json でスキーマの選択肢から選ぶだけ。
- カメラ位置は、生成したモーションの骨（腰 `hips`、頭 `head`、左右の太もも）とメッシュの大きさから毎フレーム自動で決める。追う動きは0.6秒の移動平均でなめらかにする。
- 手前の物で体が隠れるときは、ショットごとにカメラを少し上げるか正面寄りに回して、隠れない向きを選ぶ（下の「仕上げ」）。それでも体の中心との間に壁があるときは、カメラをその手前に寄せる。床より下には行かない。

## 語彙（`shot_vocab.py`）
| 項目 | 選択肢 |
|---|---|
| shot（文ごと） | follow 追従（既定）／wide 引き／medium 腰から上／closeup 寄り（顔と肩）／pan パン／dolly_in 寄っていく |
| angle（文ごと） | front 正面（既定）／front_left 左前40度／front_right 右前40度／back 後ろ |
| height（文ごと） | eye 目線（既定）／low あおり／high 俯瞰 |
| light（場面ごと） | keep 変えない（既定）／day 昼／dusk 夕方／night 夜／dramatic 劇的。**2026-10-11 に情景の層へ移した**（`演出の層/README.md`。語とルールは `scenery_vocab.py` / `scenery_rules.py`、中身は同じ） |

同じショットが続く文はつなげて1ショットにする（カットしない）。

## ファイル
- `shot_vocab.py`：語彙と日本語の意味。スキーマとLLMへの指示はここから作る
- `camera_rules.py`：ルール本体（Blender内で動く）
- `apply_shots.py`：保存済みのクリップ（clipNN.blend）にショットを当てて描き直す
- `render_quality.py`：描画の画質（preview / final）
- `retarget_kimodo.py`：`--shots` を追加（`patch_retarget.py` で変更）
- `script2video.py`：スキーマに shot/angle/height/light を追加。カメラは指定がなくても camera_rules.py が撮る（既定は follow / front / eye）。`--reshoot` で生成し直さずにカメラと照明だけ描き直す

## 使い方
- 普通に実行：台本に「寄り」「引き」「パン」などがあれば、LLMが選んでそのまま反映される
- カメラだけ直す：`runs\NAME\beats.json` の shot などを書き換えて
  `python tools\script2video.py 台本.txt --name NAME --beats runs\NAME\beats.json --reshoot`
  （生成なし。375フレームで約1分）

## 語彙の足し方
1. `shot_vocab.py` に1行足す
2. `camera_rules.py` に関数を1つ書き、`SHOTS` に登録する（2つがずれていると起動時に止まる）。照明の語は `scenery_vocab.py` と `scenery_rules.py` に足す

## 試験結果
- クラウド（Blender 5.1.2 の bpy）で代用キャラを使い、6ショット、角度、高さ、照明5種、壁の回避を確認
- PCで洞窟v2の動きに wide → medium（左前）→ closeup → dolly_in（右前、あおり）を当てて描き直し：`洞窟v2_ショット試験.mp4`、`洞窟v2_ショット試験_frames.png`
- 最初は腰の骨として動かない `root` を拾ってしまい、腰上とパンが人物を外した。`hips` を優先するよう直した
- その後、腰上で帽子が切れたので、腰上の範囲を広げた（0.2H〜1.05H）

## 未確認・残り
- 照明プリセット（2026-10-10 PCで確認、`<scriptflows>\runs\cam_test\sheet_dusk.png` / `sheet_night.png` / `sheet_dramatic.png`）：3種とも人物は暗すぎず、たいまつの暖色の光も残る。ただし近いショット（腰上、寄り、寄っていく）では、たいまつの炎と顔の左側・胸元が白く飛ぶ。照明の種類を変えても同じなので、原因はたいまつの光の強さか、炎が顔に近いこと（照明ルールの外の問題）
- 洞窟のような狭い場所で wide を使うと、壁の手前に寄るぶん画角が狭くなる

## 仕上げ（2026-10-10 夜、PC反映済み。変更前は `tools\_old\20261010_phase5\`）

### 手前の物に隠れない向きを選ぶ（`camera_rules.py` の `clear_view`）
- 原因：これまでの確認は「体の中心からカメラへの直線」だけを見ていた。腰の高さの岩はその線の下を通るので、front_left で腰から下が9秒間隠れた（s2v_judge4）
- 規則：ショットごとに、見せるべき点（全身のショットは足・ひざ・腰・顔、medium は腰と顔、closeup は顔）がカメラから見えるかを0.17秒おきに調べる。隠れていれば、カメラを上げる（6°刻み、最大+24°）か、正面寄りに回す（10°刻み）。動かす量が一番小さい向きを選ぶ。全部は見えない場合は、隠れる点が一番少ない向きにする
- 結果：同じ動きを描き直すと、front_left は「6°上げる」だけで全身が入った。ログの `camera_rules:` の行に `moved +0 deg round, +6 deg up` と出る
- 床の扱い：たいまつ探検家は靴底が床より5ほど下にあるので、足の点は床の少し上に取る

### 照明をかけ直しても重ならない（`_reset_lights`）
- 保存した clip01.blend にはプリセットの光が入ったままなので、撮り直しで別の照明を選ぶと太陽が2つになり、keep に戻しても空の色が戻らなかった
- プリセットをかける前に、前回足した光（名前が `Rule_` で始まる物）を消し、空を元の値（world の `rule_orig` に控える）に戻すようにした（2026-10-11 から `scenery_rules.reset`。色味と霧も同じ場所で外す）
- 確認：night → day → day → dramatic → keep と続けてかけ、光の数と空の値が毎回そのプリセットだけになること、keep で元に戻ることを見た

### 描画の画質を選べる（`render_quality.py`、`--quality`）
- 描画の設定は `render_quality.py` の1か所にまとめた（`retarget_kimodo.py` と `apply_shots.py` が同じものを使う）
- `preview`（既定）：960×540、16サンプル。判定ループが見る画
- `final`：1920×1080、64サンプル、高画質の圧縮。18秒（540コマ）で約5〜6分（実測 307秒と 345秒）
- `script2video.py ... --quality final`。`--judge` と一緒に使うと、ループは preview で回し、一番良い回だけを final で描き直す（動きは作り直さない）。preview は `NAME_preview.mp4` に残る
- 既定のショットだけの台本は、撮り直しでもキャラのファイルにある元のカメラを使う（判定で見た画と同じ構図になる）

### 寄りの白飛び
- 寄り（medium、closeup）で顔と胸が白く飛ぶ件は、たいまつを顔から離す補正（リターゲット側）のあとは出ていない。たいまつの光を −1、−2 段に下げた絵とも比べたが顔の明るさはほぼ同じで、地面の暖色が消えるだけだった。寄りのときだけ光を弱める規則は入れていない
- 炎そのものが白いのは、炎の材質の発光が強い（25 と 40）ため。キャラのファイル側の見た目

### 6種のショットの再確認
- `runs\phase5_test`：wide → pan（右前）→ medium（左前）→ closeup（あおり）→ dolly_in（右前・俯瞰）、照明 dusk。撮り直し74秒

## 実運用での微調整（2026-10-10 作者：構造はこれでよく、あとは使いながら直す）
白飛びを直すときの順番の案：
1. たいまつの光源と炎の発光を半分くらいに下げ、遠いショットでも明かりが分かるか見る
2. まだ寄りで白飛びするなら、closeup / medium のときだけ光を弱める（またはたいまつを持つ手を下げる）
3. night / dramatic で人物の輪郭が背景に溶けないか、動画で確かめる
