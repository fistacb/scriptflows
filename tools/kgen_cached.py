"""Kimodo generation with a disk cache for text embeddings.

Usage: same arguments as kimodo_gen. Embeddings are cached per sentence in
EMB_CACHE_DIR (a setting in tools\paths.py; default anim\emb_cache). On a cache miss the LLM2Vec
encoder is loaded once, used for all missing sentences, then released before
diffusion starts. Every requested sentence is appended to _prompt_log.jsonl,
and new embeddings are pushed to the HF dataset via sync_hf.py
(set EMB_AUTO_SYNC=0 to skip).
"""
import gc, hashlib, json, os, subprocess, sys, time
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402
CACHE_DIR = P.EMB_CACHE_DIR
LOG_PATH = os.path.join(CACHE_DIR, "_prompt_log.jsonl")
SYNC_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_hf.py")
ENC_PRESET = dict(
    base_model_name_or_path="McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp",
    peft_model_name_or_path="McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised",
    dtype="bfloat16", llm_dim=4096, device="auto",
)
TAG = os.environ.get("EMB_CACHE_TAG", "llm2vec-bf16")
FEAT_DIM = 4096


def split_prompt(prompt):
    """Same rule as kimodo.scripts.generate: split on '.', strip, re-append '.'."""
    texts = [t.strip() for t in prompt.split(".")]
    return [t + "." for t in texts if t]


def _key(text):
    return hashlib.sha256(f"{TAG}\n{text}".encode("utf-8")).hexdigest()[:32]


def cache_path(text):
    return os.path.join(CACHE_DIR, _key(text) + ".pt")


def log_texts(texts, source, missing):
    os.makedirs(CACHE_DIR, exist_ok=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        for t in texts:
            f.write(json.dumps({"time": now, "source": source, "text": t, "hit": t not in missing},
                               ensure_ascii=False) + "\n")


def encode_missing(texts, stats=None):
    """Encode texts that are not cached yet. Returns the list of newly encoded texts."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    missing = [t for t in dict.fromkeys(texts) if t.strip() and not os.path.exists(cache_path(t))]
    if not missing:
        return []
    from kimodo.model.llm2vec.llm2vec_wrapper import LLM2VecEncoder
    t0 = time.time()
    enc = LLM2VecEncoder(**ENC_PRESET)
    load_s = time.time() - t0
    print(f"ENCODER_LOADED {load_s:.1f}s, encoding {len(missing)} text(s)", flush=True)
    t0 = time.time()
    for i, t in enumerate(missing, 1):
        t1 = time.time()
        feat, _ = enc(t)  # feat: [1, 4096]
        torch.save({"text": t, "tag": TAG, "feat": feat.detach().cpu()}, cache_path(t))
        print(f"ENCODED {i}/{len(missing)} {time.time() - t1:.1f}s {t}", flush=True)
    if stats is not None:
        stats["encode_load_s"] += load_s
        stats["encode_s"] += time.time() - t0
    enc = None  # release the 8B encoder before diffusion
    gc.collect()
    return missing


def auto_sync(n_new):
    if n_new == 0 or os.environ.get("EMB_AUTO_SYNC", "1") == "0":
        return
    print(f"SYNC start ({n_new} new embedding(s))", flush=True)
    r = subprocess.run([sys.executable, SYNC_SCRIPT, "--emb-only"])
    print("SYNC ok" if r.returncode == 0 else f"SYNC failed (exit {r.returncode}); run sync_hf.py later", flush=True)


class CachedTextEncoder:
    def __init__(self):
        os.makedirs(CACHE_DIR, exist_ok=True)
        self.device = "cpu"
        self.stats = {"hit": 0, "miss": 0, "encode_load_s": 0.0, "encode_s": 0.0}
        self.new_texts = []

    def to(self, device=None, dtype=None):
        if device is not None:
            self.device = device
        return self

    def eval(self):
        return self

    def __call__(self, texts):
        single = isinstance(texts, str)
        if single:
            texts = [texts]
        missing = encode_missing(texts, self.stats)
        self.new_texts += missing
        log_texts([t for t in texts if t.strip()], "kgen", set(missing))
        feats = [torch.load(cache_path(t))["feat"] if t.strip() else torch.zeros(1, FEAT_DIM) for t in texts]
        self.stats["miss"] += len(missing)
        self.stats["hit"] += len(texts) - len(missing)
        out = torch.stack(feats, 0).to(self.device)  # [N, 1, 4096]
        lengths = [1] * len(texts)
        print("EMB_CACHE", json.dumps({**self.stats, "texts": texts}, ensure_ascii=False), flush=True)
        if single:
            return out[0], lengths[0]
        return out, lengths


def main():
    import kimodo.scripts.generate as g
    orig = g.load_model
    holder = {}

    def patched(*a, **kw):
        kw["text_encoder"] = holder["enc"] = CachedTextEncoder()
        return orig(*a, **kw)

    g.load_model = patched
    t0 = time.time()
    # Kimodo encodes each sentence in a separate call; encode every missing
    # sentence of the prompt up front so the 8B encoder is loaded only once.
    pos = [a for a in sys.argv[1:] if not a.startswith("--")]
    pre_new = encode_missing(split_prompt(pos[0])) if pos else []
    g.main()
    print(f"TOTAL_S {time.time() - t0:.1f}", flush=True)
    # automatic generation record for the prompt know-how (never fails the run)
    try:
        import gen_record
        opt = lambda k, dflt: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else dflt
        out = opt("--output", None)
        if out and pos:
            gen_record.add(out + ".npz", pos[0], opt("--duration", "10"), opt("--seed", "0"), opt("--model", "?"))
    except Exception as e:
        print("GEN_RECORD failed:", e, flush=True)
    if "enc" in holder:
        auto_sync(len(holder["enc"].new_texts) + len(pre_new))


if __name__ == "__main__":
    main()