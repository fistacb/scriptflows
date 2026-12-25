"""summary.json of eval_structure.py -> summary.md (numbers only; the reading is in b1_intent_table.md)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths as P  # noqa: E402  where things are on this PC (tools\paths.py)

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(P.RUNS, "local_llm_eval", "B")


def frac(r):
    return f"{r['same']}/{r['of']}" if r else "—"


def claude_calls():
    """Claude's structuring calls by run name, from the call log llm.py writes (the last one made the story.json)."""
    rows = {}
    log = P.CALL_LOG
    if os.path.exists(log):
        for line in open(log, encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("label") == "structure" and r.get("ok"):
                rows[r.get("run")] = r
    return rows


def token_table(summary):
    """Tokens of the same job on both sides. The tokenizers differ, so the counts are not on one scale."""
    claude = claude_calls()
    md = ["## トークン量（同じ台本の構造化）", "",
          "ローカルは Ollama の prompt_eval_count / eval_count の合計。Claude は anim\\logs\\llm_calls.jsonl の構造化の呼び出し"
          "（入力はキャッシュの書き込み・読み出しを含む合計）。トークナイザが違うので、同じ尺度の数字ではない。"
          "費用は claude が返す見積もり（Maxプランの枠で、請求額ではない）。ローカルの費用は0（電気代は別）。", "",
          "| 台本 | B1 入力 | B1 出力 | B1 秒 | B2 入力 | B2 出力 | B2 秒 | Claude 入力 | Claude 出力 | Claude 秒 | Claude 見積もり |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for case, r in summary.items():
        row = [case]
        for t in ("b1", "b2"):
            calls = r[t]["calls"]
            row += [str(sum(x["prompt_tokens"] or 0 for x in calls)), str(sum(x["output_tokens"] or 0 for x in calls)),
                    f"{sum(x['wall_sec'] for x in calls):.0f}"]
        c = claude.get(os.path.basename(os.path.dirname(r["claude_story"])))
        if c:
            u = c.get("usage") or {}
            cin = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            row += [str(cin), str(u.get("output_tokens", "記録なし")), str(c.get("wall_sec")),
                    f"${c['cost_usd_estimate']:.3f}" if c.get("cost_usd_estimate") is not None else "記録なし"]
        else:
            row += ["記録なし"] * 4
        md.append("| " + " | ".join(row) + " |")
    return md + [""]


def main():
    summary = json.load(open(os.path.join(OUT, "summary.json"), encoding="utf-8"))
    md = ["# 試験B：構造化（qwen3:8b と Claude Sonnet の story.json の比較）", "",
          "数字は「ローカル / Claude」。一致率は Claude 版を基準にした割合で、Claude 版が正解という意味ではない。", ""]
    for t, title in (("b1", "B1：台本から丸ごと（ベースライン）"), ("b2", "B2：区切りと意図は固定、選ぶだけ")):
        md += [f"## {title}", "",
               "| 台本 | 呼び出し | 秒 | 入力/出力トークン | 失敗 | ビート | 文 | 辞書の文 | Claudeと同じ文 | checks一致 | "
               "スキーマ違反 | validate | 文の規則 |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for case, r in summary.items():
            calls, c = r[t]["calls"], r[t]["compare"]
            fail = [x["error"] or x["done_reason"] for x in calls if x["error"] or x["done_reason"] != "stop"]
            fail += r[t].get("failed_scenes", []) if t == "b2" else (r[t]["final_problems"] if not c else [])
            row = [case, str(len(calls)), f"{sum(x['wall_sec'] for x in calls):.0f}",
                   f"{sum(x['prompt_tokens'] or 0 for x in calls)}/{sum(x['output_tokens'] or 0 for x in calls)}",
                   str(len(fail)) if fail else "0"]
            if c:
                row += [f"{c['beats'][0]}/{c['beats'][1]}", f"{c['sentences'][0]}/{c['sentences'][1]}",
                        f"{c['dictionary_sentences'][0]}/{c['sentences'][0]}（Claude {c['dictionary_sentences'][1]}/{c['sentences'][1]}）",
                        f"{c['sentence_overlap_with_claude']:.0%}", f"{c['check_kind_overlap_with_claude']:.0%}",
                        str(len(c["schema_violations"])), str(len(c["validate_problems"])),
                        str(len(c["sentence_rule_problems"]))]
            else:
                row += ["—"] * 8
            md.append("| " + " | ".join(row) + " |")
        md += ["", "ビートごとの一致（区切りが Claude 版と同じ形のときだけ）", "",
               "| 台本 | 文が全部同じ | checksの種類が同じ | shot | angle | height | emotion | gaze | state | 情景の語 |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        for case, r in summary.items():
            c = r[t]["compare"] or {}
            p, sl = c.get("per_beat"), c.get("scene_layers") or {}
            if not p:
                md.append(f"| {case} | 区切りが違う、または出力なし |" + " |" * 8)
                continue
            md.append("| " + " | ".join([case] + [frac(p[k]) for k in (
                "sentences_identical", "check_kinds_identical", "shot", "angle", "height", "emotion", "gaze", "state")]
                + [frac(sl.get("scenery_words"))]) + " |")
        md += ["", "場面の層（場面ごとの [ローカルの数, Claudeの数, 種類の重なり]）", ""]
        for case, r in summary.items():
            sl = (r[t]["compare"] or {}).get("scene_layers")
            if sl:
                md.append(f"- {case}: 情景の途中変化 {sl['change_kinds_overlap']}、編集 {sl['edit_kinds_overlap']}、"
                          f"効果 {sl['effects_kinds_overlap']}、文字 {sl['text_kinds_overlap']}"
                          + (f"、文字の文面の重なり {sl['text_words_overlap']}" if sl.get("text_words_overlap") else ""))
        md.append("")
    md += token_table(summary)
    md += ["## 呼び出しごとの記録", "",
           "| 台本 | 試験 | 場面/回 | 秒 | 読み込み秒 | 入力 | 出力 | トークン/秒 | 終わり方 | VRAM最大MB | エラー |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for case, r in summary.items():
        for t in ("b1", "b2"):
            for x in r[t]["calls"]:
                md.append("| " + " | ".join(str(v) for v in (
                    case, x["test"], x.get("scene", x.get("attempt")), x["wall_sec"], x["load_sec"], x["prompt_tokens"],
                    x["output_tokens"], x["tokens_per_sec"], x["done_reason"], x["vram_peak_mb"],
                    (x["error"] or "")[:120].replace("|", "｜"))) + " |")
    md += ["", "## 違いの例（B2、ビートごと）", ""]
    for case, r in summary.items():
        for d in ((r["b2"]["compare"] or {}).get("differences") or [])[:6]:
            md += [f"- **{case} {d['id']}** 「{d['source']}」",
                   f"  - ローカル: {json.dumps(d['local'], ensure_ascii=False)}",
                   f"  - Claude: {json.dumps(d['claude'], ensure_ascii=False)}"]
    open(os.path.join(OUT, "summary.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
