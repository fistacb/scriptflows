"""Sync local Kimodo caches to your own private HF dataset (set KIMODO_CACHE_REPO, e.g. <you>/kimodo-cache).

--emb-only : upload embeddings (and the prompt log) only, skip motions.
"""
import argparse, glob, json, os, torch
from huggingface_hub import HfApi

REPO = os.environ.get("KIMODO_CACHE_REPO") or ""
if not REPO:
    raise SystemExit("sync_hf: set KIMODO_CACHE_REPO to your own HF dataset, e.g. <you>/kimodo-cache")
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402
EMB = P.EMB_CACHE_DIR
MOT = P.MOTIONS

ap = argparse.ArgumentParser()
ap.add_argument("--emb-only", action="store_true")
args = ap.parse_args()

rows = []
for p in sorted(glob.glob(os.path.join(EMB, "*.pt"))):
    d = torch.load(p)
    rows.append({"key": os.path.basename(p)[:-3], "tag": d["tag"], "text": d["text"], "dim": int(d["feat"].shape[-1])})
with open(os.path.join(EMB, "index.jsonl"), "w", encoding="utf-8") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")

api = HfApi()
api.upload_folder(repo_id=REPO, repo_type="dataset", folder_path=EMB, path_in_repo="embeddings/llm2vec-bf16",
                  commit_message=f"sync embeddings ({len(rows)})")
if not args.emb_only and os.path.isdir(MOT):
    api.upload_folder(repo_id=REPO, repo_type="dataset", folder_path=MOT, path_in_repo="motions",
                      commit_message="sync motions")
print("synced", len(rows), "embeddings")