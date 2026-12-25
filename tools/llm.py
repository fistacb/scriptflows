"""claude -p wrapper (Max plan login, no API key, no --bare).

Flags checked against https://code.claude.com/docs/en/cli-reference and /headless (2026-10-10):
  -p, --output-format json, --json-schema '<schema>' -> result JSON has "structured_output";
  --model sonnet|opus|haiku; --tools "" (no tools) or "Read"; --allowedTools Read;
  --no-session-persistence; --max-turns. --bare is NOT used: it needs ANTHROPIC_API_KEY.
Runs in an empty work folder so no CLAUDE.md or hooks of the project get loaded.
--strict-mcp-config (with no --mcp-config) keeps the user's MCP servers out of the call: their tool lists were
103k tokens of every call's context (measured 2026-10-10 with the call log: a one-word answer cost $0.207 the
first time and the image judge showed $1.12 now and then; with the flag the same call is 8k tokens, $0.017).
"""
import json
import os
import shutil
import subprocess
import time

import paths as P  # where things are on this PC (tools\paths.py)

WORK = P.LLM_WORK
# Every call is written here, one line each: what it was for, the model, the cost estimate claude reports
# (Max plan quota, not a bill) and the tokens behind it. loop.py sums the lines of its run into runs\NAME\cost.json.
# Before 2026-10-10 only the image judge's cost reached a file (judge_N.json); structuring and rewrites were dropped.
CALL_LOG = P.CALL_LOG


def available():
    return shutil.which("claude") is not None


def _log(label, model, res, attempts, started):
    row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)), "run": os.environ.get("ANIM_RUN", ""),
           "label": label, "model": model, "attempts": attempts, "ok": not res.get("is_error") and "structured_output" in res,
           "cost_usd_estimate": res.get("total_cost_usd"), "duration_ms": res.get("duration_ms"),
           "wall_sec": round(time.time() - started, 1), "num_turns": res.get("num_turns"), "usage": res.get("usage")}
    try:
        os.makedirs(os.path.dirname(CALL_LOG), exist_ok=True)
        with open(CALL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass  # the log must never stop a run


def run_costs(run):
    """Calls logged for one run (ANIM_RUN) -> {"total_usd_estimate", "by_label": {label: {"calls", "usd_estimate"}}, "calls"}."""
    rows = []
    if os.path.exists(CALL_LOG):
        for line in open(CALL_LOG, encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("run") == run:
                rows.append(r)
    by = {}
    for r in rows:
        b = by.setdefault(r["label"], {"calls": 0, "usd_estimate": 0.0})
        b["calls"] += 1
        b["usd_estimate"] = round(b["usd_estimate"] + (r.get("cost_usd_estimate") or 0.0), 4)
    return {"total_usd_estimate": round(sum(b["usd_estimate"] for b in by.values()), 4), "by_label": by,
            "calls": [{k: r.get(k) for k in ("time", "label", "model", "cost_usd_estimate", "wall_sec", "attempts", "ok")}
                      for r in rows]}


def ask(prompt, schema, model="sonnet", tools="", cwd=None, timeout=900, max_turns=None, label="other"):
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude (Claude Code) not found on PATH")
    if os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is set: this would bill the API instead of the Max plan")
    cwd = cwd or WORK
    os.makedirs(cwd, exist_ok=True)
    cmd = [exe, "-p", "--output-format", "json", "--json-schema", json.dumps(schema, ensure_ascii=False),
           "--model", model, "--no-session-persistence", "--tools", tools, "--strict-mcp-config"]
    if tools:
        cmd += ["--allowedTools", tools]
    if max_turns:
        cmd += ["--max-turns", str(max_turns)]
    started = time.time()
    for attempt in range(3):  # a passing API error (loop test 2026-10-10) should not end the whole loop
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=cwd,
                           timeout=timeout)
        try:
            res = json.loads(r.stdout)
        except json.JSONDecodeError:
            res = {"is_error": True, "raw": (r.stdout[-800:] + " " + r.stderr[-800:])}
        if not res.get("is_error") and "structured_output" in res:
            break
        time.sleep(20 * (attempt + 1))
    else:
        _log(label, model, res, 3, started)
        raise RuntimeError(f"claude -p failed 3 times: {str(res)[:800]}")
    _log(label, model, res, attempt + 1, started)
    return res["structured_output"], {"cost_usd_estimate": res.get("total_cost_usd"), "model": model,
                                      "duration_ms": res.get("duration_ms")}
