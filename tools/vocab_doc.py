"""台本の書き方.md: every word a script can call for, written out from the vocabulary files (system Python).

  python tools\\vocab_doc.py [OUT.md]        default: docs\\演出の層\\台本の書き方.md
The tables come straight from shot_vocab / stage_vocab / scenery_vocab / cast_vocab / fx_vocab / edit_vocab /
text_vocab / sound_vocab / style_vocab / bgm_vocab.json (and the element words of spell_rules), so a new word shows up here by running this again. The notes around them are written here.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bgm_gen  # noqa: E402
import cast_vocab  # noqa: E402
import edit_vocab  # noqa: E402
import fx_vocab  # noqa: E402
import mouth_rules  # noqa: E402
import scenery_vocab  # noqa: E402
import shot_vocab  # noqa: E402
import sound_vocab  # noqa: E402
import spell_rules  # noqa: E402
import stage_vocab  # noqa: E402
import style_vocab  # noqa: E402
import text_vocab  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "演出の層", "台本の書き方.md")


def table(words, extra=None):
    rows = ["| 語 | 意味 |" + (f" {extra[0]} |" if extra else ""), "|---|---|" + ("---|" if extra else "")]
    for k, v in words.items():
        rows.append(f"| `{k}` | {v} |" + (f" {extra[1](k)} |" if extra else ""))
    return "\n".join(rows)


_gen_vocab = bgm_gen.vocab()  # BGM作成: Japanese word -> the English the model gets
_SPAN = {"once": "1回", "sentence": "その動きのあいだ", "scene": "場面の終わりまで"}
_AUTO_FROM = {"effects": "効果", "props": "置く物を使う", "text": "文字", "edit": "編集", "sets": "場所"}


def _auto_rows():
    """自動で付く対応: one row per moment of another layer and the sound it gets."""
    names = {**fx_vocab.EFFECTS, **stage_vocab.PROPS, **stage_vocab.SETS, **text_vocab.TEXTS, **edit_vocab.EDITS}
    rows = ["| きっかけ | 付く音 |", "|---|---|"]
    for layer, pairs in sound_vocab.AUTO.items():
        for k, se in pairs.items():
            rows.append(f"| {_AUTO_FROM[layer]} `{k}`（{names[k].split('。')[0]}） | `{se}` |")
    for k, se in sound_vocab.AUTO_SPELL.items():
        rows.append(f"| 効果 `spell_cast` の属性が `{k}` | `{se}` |")
    rows.append("| 動きの文が「歩く」 | `walk` |")
    rows.append("| 動きの文が「走る」 | `run` |")
    return "\n".join(rows)


def build():
    return f"""# 台本の書き方（早見表）

`tools\\vocab_doc.py` が語彙のファイルから作る。手で直さない（語を足したら作り直す）。
仕組みと注意は `README.md`、動きの文の書き方は `prompts\\knowhow.md`。

## 基本
- 場面は `【シーン1：名前】` で区切る。場面ごとに、場所・照明・色味・空気を書く（**前の場面から引き継がない**。同じなら「夜のまま」のようにもう一度書く）
- 1行に、動き1つと、そのときの演出を書く。動きは「歩く、立ち止まる、うなずく、首を横に振る、手を振る、お辞儀、走る、高く跳んで着地、振り向く、座る、立ち上がる」が、エンコード済みで速い
- 演出は、下の表の「意味」にある言葉で書けば選ばれる。書かなければ既定のまま
- 「いつ」は、動きの文に添えて書く（「手を上げたところで」「うなずきはじめに」「立っているあいだに3秒かけて」）
- 画面に出す文字は「」に入れて、「字幕」「タイトル」「左上に表示」と書く。セリフを書いただけでは字幕にならない
- 見本：`scripts\\機能紹介.txt`（全部の語を使った台本）

## コマンド
```powershell
# 1. 構造化（Claude を1回呼ぶ。台本を直したときだけ）
python tools\\structure.py scripts\\台本.txt --out runs\\NAME_struct
# 2. 生成から動画まで（PCの中だけ。setup\\ext\\gpu-run.ps1 経由で）
python tools\\script2video.py scripts\\台本.txt --name NAME --beats runs\\NAME_struct\\beats.json --story runs\\NAME_struct\\story.json
# 直す：runs\\NAME\\beats.json を書き換えて
python tools\\script2video.py scripts\\台本.txt --name NAME --beats runs\\NAME\\beats.json --resound   # 音だけ（数秒。絵はそのまま）
python tools\\script2video.py scripts\\台本.txt --name NAME --beats runs\\NAME\\beats.json --retext    # 文字だけ（約10秒）
python tools\\script2video.py scripts\\台本.txt --name NAME --beats runs\\NAME\\beats.json --reshoot   # カメラ・舞台・情景・キャスト・効果・編集（描画だけ）
```
## できた動画を直す（ディレクション）
```powershell
# メモで直す（Claude を1回。メモが指す場面とビートだけを渡す）。--apply なしなら変更点の一覧だけ出す
python tools\\direct.py NAME --note "0:35 ここは寄りで" --note "s6 霧をもっと濃く" --apply
python tools\\direct.py NAME --notes notes.json --apply          # スマホの付箋（時刻＋本文の一覧）
# 語が決まっている直しは Claude を呼ばない（トークン0）
python tools\\direct.py NAME --set s2b1.shot=wide --set s5.scenery.air=fog --set s8.text.0.font=mincho --apply
python tools\\direct.py NAME --set s1.sound.bgm=cave_mystery --set s1.sound.volume=soft --apply   # 音だけ付け直す
```
スマホから：付箋アプリで notes.json を Google ドライブの「動画の付箋」に保存する（PC では 設定 NOTES_DIR のフォルダ）。PC で `python tools\\notes_watch.py` を動かしておくと、新しい付箋を見つけて上のコマンドを実行し、結果（`…json.result.txt`）と直した動画（`NAME.mp4`）を同じフォルダに置く。付箋のファイルは `{{"run": "NAME", "notes": [{{"t": 秒, "text": "本文"}}]}}`。最初の動画を置くのは `python tools\\notes_watch.py --once --publish NAME`。
メモの頭に、ビート（`s7b4`）、場面（`s6`）、動画の時刻（`0:35`、`35s`）のどれかを書く。やり直しは自動で一番安いものになる（音だけ → 音の付け直し、文字だけ → 焼き込み、演出やカメラ → 描画だけ、動きの文や秒数 → 生成から）。変更前の story は run フォルダに `story_before_日時.json` で残る。
`--quality final` で 1920×1080。`--judge N` で判定ループ（クリップ1本の台本向け）。1本のクリップは240秒まで。

## 画風（動画全体。書いたときだけ変わる）
台本のどこかに `画風：アニメ` と1行書く（場面ごとには変えられない）。書かなければ `{style_vocab.DEFAULT}`。Claude は呼ばない。
{table(style_vocab.STYLES)}

- 行に書ける言葉：{"、".join(f"`{k}` ← " + "・".join(ws) for k, ws in style_vocab.WORDS.items())}
- コマンドで：`script2video.py … --style anime`（台本の行より優先。`--reshoot` でも効く＝描画だけ）。できた動画は `python tools\\direct.py NAME --set style=anime --apply`（描画だけ）
- 輪郭線を付けない部品と線の太さは、キャラの `character.json` の `"toon": {{"no_outline": ["face", "face_parts", "hair_shell"], "outline_ratio": 0.004}}`（無ければ全部に線、身長の 0.4%）
- 石像・模型などのキャスト材質は、アニメ調の上にかかる

## カメラ（文ごと）
{table(shot_vocab.SHOTS)}

向き：{"、".join(f"`{k}` {v}" for k, v in shot_vocab.ANGLES.items())}
高さ：{"、".join(f"`{k}` {v}" for k, v in shot_vocab.HEIGHTS.items())}

## 舞台（場面ごと）
場所
{table(stage_vocab.SETS)}

置く物（「立ち止まった場所の正面に宝箱」のように、人物から見た向きで書く。変わる物は「うなずきはじめに火がつく」のように、変わる瞬間も書く）
{table(stage_vocab.PROPS)}

向き：{"、".join(f"`{k}` {v}" for k, v in stage_vocab.WHERE.items())}
変わる瞬間のカメラ：{"、".join(f"`{k}` {v}" for k, v in stage_vocab.SHOW.items())}

## 情景（場面ごと。途中で変えるなら「3秒かけて夜になる」「カットで切り替え」）
照明
{table(scenery_vocab.LIGHTS)}

色味
{table(scenery_vocab.GRADES)}

空気
{table(scenery_vocab.AIRS)}

## キャストの材質（ビートごと）
{table(cast_vocab.STATES)}

## 持ち方（ビートごと。キャラの `character.json` の items に `two_hands` があるときだけ）
{table(cast_vocab.GRIPS)}

- 台本に「両手で槍を構える」「両手で持った槍を突き出す」のように、両手で と書いたビートが `two_hands` になる
- 両手のあいだ、持ち物は持っている手を中心に回って、もう片方の手のほうへ向く。もう片方の腕は IK に切り替わり、手が持ち物の握りの位置（`two_hands.grip` の空のオブジェクト）に付く。前後 `blend_sec` 秒かけて切り替わる
- 片手のあいだ、持ち物（`items[].object`）はまっすぐ立てて持つ（`tip_axis` が上、腰の向きにだけ回る。`follow` 1 で手の向きのまま）

## 動き方（ビートごと。どのキャラでも）
{table(cast_vocab.MOVES)}

- 台本に「泳ぐ」「泳いでくる」「泳いで離れていく」と書いたビートが `swim` になる。動きは生成ではなく計算で作るので、動きの文は "A person stands still." のまま
- 止まる・手を振るなど、泳いだあとの動きは次のビートに書く。泳いで着いた所から続く

## 声・口・まばたき（キャラの `character.json` に書いてあるときだけ）
`voice`（VOICEVOX の話者）があるキャラはセリフをしゃべり、`shape_keys`（口 あ・い・う・え・お・閉じ、まばたき）があるキャラは口とまぶたが動く。無いキャラでは何も起きない。
- セリフ：台本に「いちごが「こんにちは」としゃべる」のように、しゃべる・言う・話す と書いた「」だけ。「」を書いただけ、字幕にしただけでは しゃべらない（字幕も出すなら、別に「字幕「…」」と書く）
- 声のあるキャラ：声は音の層と一緒に動画に入り、口は声の1音ごとの母音と長さに合わせて動く。動画の最後の4秒、右下に声のクレジット（「VOICEVOX:話者名」）が自動で出る
- 声のないキャラ：口の時刻は読みがなから決まる（1文字 {mouth_rules.MORA_SEC:g}秒、「、」で {mouth_rules.PAUSE_SEC["、"]:g}秒・「。」で {mouth_rules.PAUSE_SEC["。"]:g}秒 閉じる。「ん」「っ」は閉じる。ま・ば・ぱ行は一度くちびるを閉じる）
- まばたき：{mouth_rules.BLINK_EVERY[0]:g}〜{mouth_rules.BLINK_EVERY[1]:g}秒おきに自動で入る（同じ台本なら毎回同じ。石像や模型のあいだはしない）
- 手書きの plan では `"speech": [{{"text": "こんにちは", "kana": "こんにちは", "sentence": 2, "at": "start"}}]`

## 効果（その瞬間）
{table(fx_vocab.EFFECTS, ("既定の長さ", lambda k: f"{fx_vocab.SEC[k]:g}秒"))}

変身（`transform`。スプラットのキャラだけ）
- 台本の例：「いちごが光って水色のドレスに変身する」「ウェアウルフの姿に溶けて変わる」「ぬるっと着替える」
- 変身後の姿は `assets\\transform\\<名前>\\` に置いたもの（中身の決まりは `assets\\transform\\README.md`）。名前は台本の配役やメモの名前
- 変身のあとは、次の場面以降もその姿のまま
- 入れ替わり方（`theme`。書かなければ `{fx_vocab.DEFAULT_THEME}`）

{table(fx_vocab.THEMES)}

## 呪文（オプション。付けたときだけ働く）
`script2video.py` に `--spells` を付けるか、台本に `呪文エフェクト：あり` と1行書く。呪文の文に、溜め（`spell_charge`：魔法陣と集まる光の粒）と発動（`spell_cast`：色付きフラッシュと光の玉）と着弾（`impact`：玉が落ちた所で爆発）が自動で付く。呪文の場面か次の場面の台本に「地面が割れる」「大地が砕ける」「床にひびが入る」などとあれば、着弾と同時に地面が砕ける（`shatter`）。Claude は呼ばない。
- 呪文になるもの：《》の中、「」の中（字幕やタイトルなど画面に出す文字は除く）、「呪文」「唱える」「詠唱」と書いた行
- 溜めは その呪文の動きのあいだ、発動は その終わり。動きは別に書く（「左手を高く上げて唱える。「…」」）
- 属性は呪文の言葉で決まる（表にない造語は、`structure.py --spells` が構造化の1回の中で選ぶ。それも無ければ `arcane`）
- 規模は「大・極・メガ・ギガ・究極・超」で大、「小・プチ・ミニ」で小。ほかは文字数と「！」の数で決まる
- 手書きの plan では、文に `"spell": "呪文の言葉"` を付ける

属性と色
| 属性 | 色 | 呪文の中のことば |
|---|---|---|
{chr(10).join(f"| `{k}` | {v} | {'、'.join(spell_rules.ELEMENT_WORDS.get(k, ['（どれにも当たらないとき）']))} |" for k, v in fx_vocab.OPTIONS["color"].items())}

規模：{"、".join(f"`{k}` {v}" for k, v in fx_vocab.SIZES.items())}（魔法陣の広さ、粒の数、玉の大きさ、フラッシュの強さが変わる）。雷は発動に稲妻 `lightning`、土は土煙 `dust` が重なる

## 編集
{table(edit_vocab.EDITS)}

## 文字
{table(text_vocab.TEXTS)}

指定したときだけ変わるもの
- 書体：{"、".join(f"`{k}` {v}" for k, v in text_vocab.FONTS.items())}
- 出方：{"、".join(f"`{k}` {v}" for k, v in text_vocab.EFFECTS.items())}
- 位置：{"、".join(f"`{k}` {v}" for k, v in text_vocab.POSITIONS.items())}

1文字ずつ動く文字（歌詞、飾り文字）
`lyric`（歌詞）にするか、字幕やタイトルに下の「動き」か「見た目」を書くと、1文字ずつ動いて出る。書かなければ今までどおり。
- 台本の書き方：「歌詞「…」を、ポンと出して、ピンクに光らせる」「字幕「…」を、縦書きで右に、浮かぶように出す」「タイトル「…」を、極太の書体でドンと出す」
- しゃべるセリフと同じ文字なら、声がその音を言う瞬間に1文字ずつ出る（声のないときは、行の前7割に均等に配る）
- 長い行は、横書きなら小さくなり、縦書き（`right`、`left`）なら次の列へ送られる

動き
{table(text_vocab.MOTIONS)}

見た目
{table(text_vocab.LOOKS)}

- 飾りの書体（`dela`、`mochiy`、`zenmaru`、`yusei`、`rocknroll`）は、ふつうの字幕やタイトルにも使える。出どころは `fonts\\出典.md`
- 直す：`python tools\\direct.py NAME --set s1.text.0.motion=drop --set s1.text.0.look=neon --apply`（文字だけの焼き直し）

## 音（BGM と効果音。書いたときだけ鳴る）
台本に書かなければ、動画は無音のまま。声と口パクはまだない。素材は `sounds\\`（出どころと規約は `sounds\\出典.md`）。

BGM（場面ごと。「BGMは『謎の洞窟』」「音楽は明るい曲」のように書く）
{table({k: v[0] for k, v in sound_vocab.BGM.items()})}

- 次の場面でも同じ曲を続けるなら「BGMはそのまま」と書く（曲は頭に戻らず、流れ続ける）。書かなければ、その場面で止まる
- 別の曲を書くと、{sound_vocab.BGM_FADE:g}秒かけて入れ替わる。場面の途中で変えるなら「うなずいたところでBGMを『…』に」
- 音量：{"、".join(f"`{k}` {v[0]}" for k, v in sound_vocab.VOLUMES.items())}（「BGMは小さめ」）
- 動画の終わりの{sound_vocab.END_FADE:g}秒で、曲は自動で小さくなって消える

BGM作成（台本の言葉から曲を作る。`tools\\bgm_gen.py`、Stable Audio 3 をこのPCで動かす。Claude は呼ばない）
`BGM：作る（曲調=ローファイ、雰囲気=明るい・ゆったり、楽器=ピアノ・ギター、テンポ=85）` と1行書く。その行のある場面から流れる。
- 1つめの「BGM：作る」の行が `gen1`、2つめが `gen2`、3つめが `gen3`（4つめ以降は使わない）。続ける・止める・音量・切り替えは、ほかの曲と同じ書き方（「BGMはそのまま」「BGMは小さめ」）
- 項目：`曲調`・`雰囲気`・`楽器`（下の表の語。いくつも書くなら `・` でつなぐ。楽器は最初の語が主役）、`テンポ`（BPMの数）、`シード`（なくてよい。既定 0。別の数にすると同じ言葉で別の曲）
- 表にない語は警告して捨てる。英字だけの語はそのまま英語で渡す。歌（ボーカル・合唱・歌声）は作れない
- 一度作った曲は `sounds\\bgm_gen\\` に残り、同じ言葉とシードならもう作らない（`--resound` でも同じ曲）。作り直すなら `--no-cache`、別の曲ならシードを変える
- 英語の指示文だけ見る：`python tools\\bgm_gen.py "曲調=ローファイ、雰囲気=明るい" --prompt-only`

曲調
{table(_gen_vocab["曲調"])}

雰囲気
{table(_gen_vocab["雰囲気"])}

楽器
{table(_gen_vocab["楽器"])}

効果音（その瞬間。「着地でドスンと音」「歩くあいだ足音」のように、いつ鳴るかを動きに添えて書く）
{table({k: v[0] for k, v in sound_vocab.SE.items()}, ("長さ", lambda k: _SPAN[sound_vocab.SE[k][2]]))}

効果音の自動（オプション。付けたときだけ働く）
`script2video.py` に `--auto-se` を付けるか、台本に `効果音：自動` と1行書く（その場面だけなら、場面の中に「この場面の効果音は自動」）。ほかの層の出来事に、下の音が自動で付く。Claude は呼ばない。同じ瞬間に同じ音を台本でも書いていたら、重ねない。
{_auto_rows()}

- ジャンプの踏み切りと着地は、動きの中のいつ起きるかが台本からは分からないので、自動では付かない（`land` は土煙 `dust` を書けば付く）
- 手書きの plan では `"sound": {{"bgm": [{{"sentence": 0, "at": "start", "track": "cave_glass", "volume": "normal", "sec": 1.5}}], "se": [{{"kind": "thunder", "sentence": 3, "at": 1.0}}], "auto": true}}`
"""


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    open(out, "w", encoding="utf-8", newline="\n").write(build())
    print("WROTE", os.path.abspath(out))
