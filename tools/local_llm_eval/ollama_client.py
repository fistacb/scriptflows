"""Ollama /api/chat wrapper for the local-LLM comparison (no claude -p, no Kimodo).

Fixed for every call: num_ctx 16384, temperature 0, keep_alive 0, structured output through "format".
Each call returns the parsed JSON (or None) and a meta row: seconds, token counts, done_reason and the
highest VRAM use nvidia-smi showed while the call ran.
"""
import json
import subprocess
import threading
import time
import urllib.request

HOST = "http://127.0.0.1:11434"
OPTIONS = {"num_ctx": 16384, "temperature": 0}


def _vram_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return None


def _ps():
    try:
        with urllib.request.urlopen(HOST + "/api/ps", timeout=10) as r:
            return json.loads(r.read().decode("utf-8")).get("models", [])
    except Exception:
        return []


class _Watch(threading.Thread):
    """Samples VRAM and the loaded model's GPU share while a call runs."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop, self.peak, self.loaded = threading.Event(), _vram_mb(), None

    def run(self):
        while not self.stop.wait(3):
            v = _vram_mb()
            if v is not None and (self.peak is None or v > self.peak):
                self.peak = v
            if self.loaded is None:
                m = _ps()
                if m:
                    self.loaded = {"size_mb": round(m[0].get("size", 0) / 2**20),
                                   "size_vram_mb": round(m[0].get("size_vram", 0) / 2**20)}


def chat(model, prompt, schema, images=None, think=False, timeout=7200, num_predict=None):
    msg = {"role": "user", "content": prompt}
    if images:
        msg["images"] = images  # base64 strings
    body = {"model": model, "messages": [msg], "format": schema, "stream": False, "think": think,
            "keep_alive": 0, "options": OPTIONS}
    if num_predict:  # the JSON grammar lets a model write blank space without end (seen 11 Oct: one call ran 58 min)
        body["options"] = {**OPTIONS, "num_predict": num_predict}
    req = urllib.request.Request(HOST + "/api/chat", data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    watch = _Watch()
    before = watch.peak
    watch.start()
    started = time.time()
    res, error = {}, None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # HTTP 400 for a schema Ollama cannot turn into a grammar, timeouts, ...
        error = f"{type(e).__name__}: {e}"
        if hasattr(e, "read"):
            try:
                error += " " + e.read().decode("utf-8", "replace")[:500]
            except Exception:
                pass
    wall = time.time() - started
    watch.stop.set()
    text = (res.get("message") or {}).get("content", "")
    parsed = None
    if text:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as e:
            error = f"output is not JSON ({e}); done_reason={res.get('done_reason')}"
    ev, ev_ns = res.get("eval_count"), res.get("eval_duration")
    meta = {"model": model, "think": think, "options": body["options"], "wall_sec": round(wall, 1), "error": error,
            "done_reason": res.get("done_reason"), "prompt_chars": len(prompt),
            "prompt_tokens": res.get("prompt_eval_count"), "output_tokens": ev,
            "load_sec": round(res.get("load_duration", 0) / 1e9, 1),
            "prompt_eval_sec": round(res.get("prompt_eval_duration", 0) / 1e9, 1),
            "eval_sec": round((ev_ns or 0) / 1e9, 1),
            "tokens_per_sec": round(ev / (ev_ns / 1e9), 1) if ev and ev_ns else None,
            "vram_before_mb": before, "vram_peak_mb": watch.peak, "loaded": watch.loaded,
            "thinking_chars": len((res.get("message") or {}).get("thinking") or "")}
    return parsed, meta, text
