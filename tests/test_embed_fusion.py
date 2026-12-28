"""Embedding rerank without a model: a fake embedder proves the fusion is a pure function of ranks, the order
stays total, pages compose, and a model mismatch or a missing model falls back to plain BM25.
Run: uv run python -I tests/test_embed_fusion.py"""
import hashlib, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp.indexer import query as Q, embed as E
from flock_mcp.indexer.build import build

class FakeEmbedder:
    """Deterministic 8-d vectors from a hash of the text; different `salt` = different "model"."""
    dim = 8
    def __init__(self, salt="a"):
        self.salt = salt; self.name = f"fake:{salt}:8"
    def _v(self, t):
        h = hashlib.sha256((self.salt + t).encode()).digest()
        v = [b / 255 - 0.5 for b in h[:8]]; n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]
    def embed_docs(self, texts): return [self._v(t) for t in texts]
    def embed_query(self, text): return self._v(text)

def main():
    base = Path(__file__).resolve().parents[1] / "example"
    out = Path(tempfile.mkdtemp(prefix="flock-emb-")) / "idx.duckdb"
    emb = FakeEmbedder("a")
    r = build(base, out, strict=False, embedder=emb)
    assert r["embedded"] == r["sections"] > 0, r
    con = Q.connect(str(out))
    assert Q.stats(con)["embed_model"] == emb.name
    q = "reporting a gap"
    plain = Q.search(con, q, limit=50)
    fused = Q.search(con, q, limit=50, embedder=emb, fusion=E.Fusion(weight=0.5, rrf_k=60, pool=20))
    assert {h["sid"] for h in plain} == {h["sid"] for h in fused}, "the lexical candidate set is the source of truth"
    assert all("similarity" in h for h in fused) and all("fused" in h for h in fused[:20])
    assert [h["sid"] for h in plain[20:]] == [h["sid"] for h in fused[20:]], "past the pool, BM25 order"
    assert fused == Q.search(con, q, limit=50, embedder=emb), "deterministic"
    # the fused order is total and pages compose
    keys = [(-h.get("fused", -1), h["path"], h["position"]) for h in fused[:20]]
    assert keys == sorted(keys), keys
    p1 = Q.search(con, q, limit=3, embedder=emb); p2 = Q.search(con, q, limit=3, offset=3, embedder=emb)
    assert [h["sid"] for h in p1 + p2] == [h["sid"] for h in fused[:6]]
    # weight 0 = BM25 order; the rank of the BM25 top-1 under a different fake "model" differs only inside the pool
    assert [h["sid"] for h in Q.search(con, q, limit=20, embedder=emb, fusion=E.Fusion(weight=0.0))] == [h["sid"] for h in plain[:20]]
    # another model: index says fake:a, server has fake:b -> plain BM25, no error
    other = FakeEmbedder("b")
    assert not Q.embeddings_match(con, other)
    assert Q.search(con, q, limit=5, embedder=other) == plain[:5]
    # no model dir -> no embedder, never raises
    os.environ["FLOCK_MCP_EMBED_DIR"] = "/nonexistent/model"
    assert E.load_embedder(None) is None
    assert E.load_embedder({"backend": "none"}) is None
    assert E.load_embedder({"backend": "onnx", "model_dir": "/nonexistent"}) is None
    print(f"OK embed fusion: {r['sections']} sections, {len(plain)} candidates, pool 20")

if __name__ == "__main__":
    main()
