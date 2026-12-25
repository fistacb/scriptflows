"""TMR-SOMA-RP embeddings for text-to-motion search, reusing the LLM2Vec cache.

  python tmr_embed.py motions <file.npz> ...   -> anim\tmr_db\motions\<name>.npy (256-d, unit)
  python tmr_embed.py texts "<prompt>" ...     -> anim\tmr_db\texts\<key>.npy
  python tmr_embed.py search "<prompt>" [-k 5] -> ranks stored motions by cosine similarity

Text features come from kgen_cached's cache (same key rule). TMR sanitizes the
whole prompt (no sentence split), so the cache key is the sanitized prompt.
A cache miss loads the LLM2Vec encoder once (slow, ~16GB RAM).
"""
import json, os, sys, time
import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kgen_cached as kc  # noqa: E402
from kimodo.sanitize import sanitize_text  # noqa: E402

import paths as P  # noqa: E402
DB = P.TMR_DB_DIR  # setting TMR_DB_DIR (env var, anim.config.json, or anim\tmr_db)
MODEL = os.environ.get("TMR_MODEL", "TMR-SOMA-RP-v1")


def load_tmr(device):
    # Not load_model(text_encoder=...): it assigns model.text_encoder, which on TMR is its own
    # top text encoder, so the trained weights would be replaced. Build the model the same way
    # load_model does, but with no raw text encoder (text features come from the cache).
    from omegaconf import OmegaConf
    from kimodo.model.load_model import _resolve_hf_model_path
    from kimodo.model.loading import instantiate_from_dict
    from kimodo.model.registry import resolve_model_name
    t0 = time.time()
    path = _resolve_hf_model_path(resolve_model_name(MODEL, "TMR"))
    cfg = OmegaConf.to_container(OmegaConf.merge(OmegaConf.load(path / "config.yaml"),
                                                 OmegaConf.create({"checkpoint_dir": str(path)})), resolve=True)
    cfg.pop("checkpoint_dir", None)
    cfg["text_encoder"] = None
    m = instantiate_from_dict(cfg, overrides={"device": device}).eval()
    print(f"TMR_LOADED {time.time() - t0:.1f}s on {device}", flush=True)
    return m


def text_vecs(m, prompts, device):
    texts = [sanitize_text(p) for p in prompts]
    new = kc.encode_missing(texts)
    kc.log_texts(texts, "tmr", set(new))
    kc.auto_sync(len(new))
    feats = torch.stack([torch.load(kc.cache_path(t))["feat"] for t in texts], 0).to(device)  # [N,1,4096]
    mask = torch.ones(feats.shape[:2], dtype=torch.bool, device=device)
    v = m.encode_text({"x": feats.float(), "mask": mask}, unit_vector=True)
    return texts, v.detach().cpu().numpy()


def motion_vec(m, path, device):
    d = np.load(path)
    pj = torch.from_numpy(d["posed_joints"]).float().to(device)  # [T,J,3]
    v = m.encode_motion(pj, unit_vector=True)
    return v.detach().cpu().numpy().reshape(-1)


def main():
    cmd, args = sys.argv[1], sys.argv[2:]
    k = 5
    if "-k" in args:
        i = args.index("-k")
        k = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    m = load_tmr(device)
    os.makedirs(os.path.join(DB, "motions"), exist_ok=True)
    os.makedirs(os.path.join(DB, "texts"), exist_ok=True)
    if cmd == "motions":
        for p in args:
            name = os.path.splitext(os.path.basename(p))[0]
            np.save(os.path.join(DB, "motions", name + ".npy"), motion_vec(m, p, device))
            print("MOTION", name, flush=True)
    elif cmd in ("texts", "search"):
        texts, vs = text_vecs(m, args, device)
        for t, v in zip(texts, vs):
            np.save(os.path.join(DB, "texts", kc._key(t) + ".npy"), v)
        if cmd == "search":
            names = sorted(f[:-4] for f in os.listdir(os.path.join(DB, "motions")) if f.endswith(".npy"))
            M = np.stack([np.load(os.path.join(DB, "motions", n + ".npy")) for n in names])
            for t, v in zip(texts, vs):
                s = M @ v
                top = np.argsort(-s)[:k]
                print("SEARCH", json.dumps({"text": t, "top": [[names[i], round(float(s[i]), 4)] for i in top]}, ensure_ascii=False), flush=True)
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
