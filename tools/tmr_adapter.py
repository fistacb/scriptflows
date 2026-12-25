"""TMR similarity of a time range of a run's motion to texts. PC only (kimodo venv: torch + kimodo).

    similarity(run_dir, t0, t1, texts) -> {text: cosine similarity, or None when the text is not cached}

Uses tools\\tmr_embed.py (load_tmr, encode_motion on posed_joints, text features from the LLM2Vec cache).
A text without a cached embedding would load the 8B encoder (~16 GB RAM, minutes), so it is skipped
here (None) unless TMR_ALLOW_ENCODE=1. Keep check texts to cached ones ("A person nods." ...).
"""
import os
import sys

import numpy as np

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)

_model = {}


def _tmr():
    if "m" not in _model:
        import torch
        import tmr_embed
        _model["dev"] = "cuda" if torch.cuda.is_available() else "cpu"
        _model["m"] = tmr_embed.load_tmr(_model["dev"])
    return _model["m"], _model["dev"]


def similarity(run_dir, t0, t1, texts, fps=30):
    import torch
    import kgen_cached as kc
    import tmr_embed
    from kimodo.sanitize import sanitize_text
    m, dev = _tmr()
    allow = os.environ.get("TMR_ALLOW_ENCODE") == "1"
    usable = [t for t in texts if allow or os.path.exists(kc.cache_path(sanitize_text(t)))]
    out = {t: None for t in texts}
    if not usable:
        return out
    pj = np.load(os.path.join(run_dir, "clip01.npz"))["posed_joints"][int(round(t0 * fps)):int(round(t1 * fps))]
    mv = m.encode_motion(torch.from_numpy(pj).float().to(dev), unit_vector=True).detach().cpu().numpy().reshape(-1)
    _, tv = tmr_embed.text_vecs(m, usable, dev)
    for t, v in zip(usable, tv):
        out[t] = float(v @ mv)
    return out
