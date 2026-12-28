"""Measure BM25 alone vs hybrid (BM25 ∪ cosine, reciprocal rank fusion) on the logged questions (docs/design/2026-12-28-embeddings.md).

  FLOCK_MCP_EMBED_DIR=~/.cache/flock-mcp/models/bge-small-en-v1.5 \\
  python scripts/embed_eval.py <collection-path> [--index out.duckdb] [--log ~/.local/state/flock-mcp/log] \\
                               [--weight 0.5 --rrf-k 60 --pool 20] [--examples 15] [--json out.json]

Builds the index (with embeddings) into --index, runs every logged `search`/`search_memories` question through
BM25 alone and through the hybrid, and prints: build time, index size with and without embeddings, query
latency, how many questions change their top-1 (section and file), and N before/after examples.
Nothing is a relevance judgement: the examples are for a human to read.
"""
import argparse, glob, json, os, random, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp.indexer import query as Q, embed as E
from flock_mcp.indexer.build import build

def questions(log_dir: str) -> list[str]:
    rows = [json.loads(l) for f in sorted(glob.glob(f"{log_dir}/*/*.ndjson")) for l in open(f) if l.strip()]
    return sorted({r["question"] for r in rows if r.get("question") and r.get("tool") in ("search", "search_memories")})

def label(h):
    return h["title"] + (f" › {h['heading']}" if h["position"] else "")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("collection"); ap.add_argument("--index", default="/tmp/flock-embed-eval.duckdb")
    ap.add_argument("--log", default=os.path.expanduser("~/.local/state/flock-mcp/log"))
    ap.add_argument("--weight", type=float, default=0.7); ap.add_argument("--rrf-k", type=int, default=60); ap.add_argument("--pool", type=int, default=20); ap.add_argument("--method", default="sweep", choices=["sweep", "score", "rrf"])
    ap.add_argument("--examples", type=int, default=15); ap.add_argument("--json"); ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    emb = E.load_embedder(None)
    if emb is None:
        sys.exit("no embedder: set FLOCK_MCP_EMBED_DIR (onnx model dir)")
    fusion = E.Fusion(weight=a.weight, rrf_k=a.rrf_k, pool=a.pool, method=a.method)
    idx = Path(a.index)
    t = time.time(); r0 = build(a.collection, idx, strict=False); t0 = time.time() - t; size0 = idx.stat().st_size
    t = time.time(); r1 = build(a.collection, idx, strict=False, embedder=emb); t1 = time.time() - t; size1 = idx.stat().st_size
    print(f"model {emb.name}; {r1['files']} files, {r1['sections']} sections")
    print(f"build: BM25 only {t0:.1f}s, {size0/1024:.0f} KB; with embeddings {t1:.1f}s, {size1/1024:.0f} KB (+{(size1-size0)/1024:.0f} KB)")
    con = Q.connect(str(idx))
    qs = questions(a.log); print(f"{len(qs)} distinct logged questions")
    t = time.time(); before = {q: Q.search(con, q, limit=8) for q in qs}; tb = (time.time() - t) / len(qs)
    t = time.time(); after = {q: Q.search(con, q, limit=8, embedder=emb, fusion=fusion) for q in qs}; ta = (time.time() - t) / len(qs)
    t = time.time(); [emb.embed_query(q) for q in qs[:50]]; tq = (time.time() - t) / 50
    print(f"latency: BM25 {tb*1000:.1f} ms/query; hybrid {ta*1000:.1f} ms/query (of which query embedding {tq*1000:.1f} ms)")
    rows, f1, ff, f3 = [], 0, 0, 0
    for q in qs:
        b, h = before[q], after[q]
        if not b:
            continue
        c1 = b[0]["sid"] != h[0]["sid"]; cf = b[0]["file_id"] != h[0]["file_id"]
        f1 += c1; ff += cf; f3 += {x["sid"] for x in b[:3]} != {x["sid"] for x in h[:3]}
        rows.append({"question": q, "changed_top1": c1, "changed_file": cf,
                     "before": label(b[0]), "before_score": round(b[0]["score"], 2), "before_similarity": h[[x["sid"] for x in h].index(b[0]["sid"])]["similarity"] if b[0]["sid"] in {x["sid"] for x in h} else None,
                     "after": label(h[0]), "after_similarity": h[0]["similarity"],
                     "after_bm25_rank": next((i + 1 for i, x in enumerate(Q.search(con, q, limit=fusion.pool)) if x["sid"] == h[0]["sid"]), None)})
    n = len(rows)
    print(f"fusion method={fusion.method} weight={fusion.weight} k={fusion.rrf_k} pool={fusion.pool}: top-1 changed {f1}/{n} ({f1/n:.0%}), "
          f"top-1 file changed {ff}/{n}, top-3 set changed {f3}/{n}")
    random.seed(a.seed)
    flips = [r for r in rows if r["changed_top1"]]
    for r in random.sample(flips, min(a.examples, len(flips))):
        print(f"\nQ: {r['question'][:160]}\n  BM25  : {r['before'][:120]}  (bm25 {r['before_score']}, cos {r['before_similarity']})"
              f"\n  hybrid: {r['after'][:120]}  (bm25 rank {r['after_bm25_rank']}, cos {r['after_similarity']})")
    if a.json:
        json.dump({"model": emb.name, "fusion": vars(fusion), "n": n, "changed_top1": f1, "changed_file": ff, "changed_top3": f3,
                   "build_s": t1, "index_kb": size1 // 1024, "index_kb_bm25_only": size0 // 1024, "rows": rows}, open(a.json, "w"), indent=1)

if __name__ == "__main__":
    main()
