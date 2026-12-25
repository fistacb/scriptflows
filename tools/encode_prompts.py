"""Pre-encode prompt sentences into the embedding cache (no motion generation).

Usage: python encode_prompts.py LIST.txt [LIST2.txt ...] [--dry-run] [--no-sync]
Each non-empty line not starting with '#' is a prompt; it is split into
sentences with the same rule as kimodo_gen, so cached keys match generation.
"""
import argparse, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kgen_cached as kc


def read_list(path):
    texts = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                texts += kc.split_prompt(line)
    return texts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--dry-run", action="store_true", help="only report cached / missing")
    ap.add_argument("--no-sync", action="store_true")
    a = ap.parse_args()
    texts = list(dict.fromkeys(t for p in a.files for t in read_list(p)))
    missing = [t for t in texts if not os.path.exists(kc.cache_path(t))]
    print(f"PROMPTS total={len(texts)} cached={len(texts) - len(missing)} missing={len(missing)}", flush=True)
    for t in missing:
        print("  MISSING", t)
    if a.dry_run or not missing:
        return
    t0 = time.time()
    new = kc.encode_missing(missing)
    kc.log_texts(new, "pre-encode", set(new))
    print(f"DONE {len(new)} encoded in {time.time() - t0:.1f}s", flush=True)
    if not a.no_sync:
        kc.auto_sync(len(new))


if __name__ == "__main__":
    main()