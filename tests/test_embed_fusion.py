"""Hybrid search without a model: a fake embedder proves the fusion is a pure function of ranks, that cosine-only
sections can enter with score None, the order stays total, pages compose, and a model mismatch or a missing
model falls back to plain BM25.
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
    fused = Q.search(con, q, limit=50, embedder=emb, fusion=E.Fusion())
    rrf = Q.search(con, q, limit=50, embedder=emb, fusion=E.Fusion(weight=0.5, rrf_k=60, pool=20, method="rrf"))
    assert {h["sid"] for h in fused} <= {h["sid"] for h in rrf}, "score fusion drops non-positive cosine extras; rrf keeps every candidate"
    assert all(h["fused"] > 0 for h in rrf if "fused" in h)
    lex, hyb = {h["sid"] for h in plain}, {h["sid"] for h in fused}
    assert lex <= hyb, "every lexical hit is still there"
    extras = [h for h in fused if h["sid"] not in lex]
    assert all(h["score"] is None and "fused" in h for h in extras), "cosine-only hits: no BM25 score, fused from the cosine rank alone"
    assert all("similarity" in h for h in fused) and all("fused" in h for h in fused if h["sid"] in {x["sid"] for x in plain[:20]})
    n_pool = 20
    tail = [h for h in fused if "fused" not in h]
    assert [h["sid"] for h in tail] == [h["sid"] for h in plain[n_pool:] if h["sid"] not in {x["sid"] for x in fused if "fused" in x}], "past the pool, BM25 order"
    assert fused == Q.search(con, q, limit=50, embedder=emb), "deterministic"
    # sweep shape: picks at 0.7 / 1.0 / 0.0 (each at most once), then the tail in total fused order; pages compose
    picks = [h["picked_at"] for h in fused if "picked_at" in h]
    assert picks and picks == [w for w in (0.7, 1.0, 0.0) if w in picks] and fused[0]["picked_at"] == 0.7, picks
    tail = [h for h in fused if "fused" in h and "picked_at" not in h]
    keys = [(-h["fused"], h["path"], h["position"]) for h in tail]
    assert keys == sorted(keys), keys
    # the score method alone is a total order
    sc = Q.search(con, q, limit=50, embedder=emb, fusion=E.Fusion(method="score"))
    keys = [(-h["fused"], h["path"], h["position"]) for h in sc if "fused" in h]
    assert keys == sorted(keys), keys
    p1 = Q.search(con, q, limit=3, embedder=emb); p2 = Q.search(con, q, limit=3, offset=3, embedder=emb)
    assert [h["sid"] for h in p1 + p2] == [h["sid"] for h in fused[:6]]
    # score method: weight 1 = pure BM25 on the lexical hits (cosine-only sections get fused 0 and are dropped)
    big = Q.search(con, q, limit=50, embedder=emb, fusion=E.Fusion(weight=1.0))
    assert {h["sid"] for h in big} == {h["sid"] for h in plain} and all(abs(h["fused"] - h["lexical"]) < 1e-3 for h in big if "fused" in h)
    assert all(0.0 <= h["lexical"] <= 1.0 and 0.0 <= h["fused"] <= 1.0 for h in fused if "fused" in h), "score fusion lives in 0..1"
    # weight 0 = pure cosine over the union: fused == similarity
    pure = Q.search(con, q, limit=50, embedder=emb, fusion=E.Fusion(weight=0.0))
    assert all(abs(h["fused"] - h["similarity"]) < 1e-3 for h in pure if "fused" in h)
    # rrf with cosine weight 0 = BM25 order
    assert [h["sid"] for h in Q.search(con, q, limit=20, embedder=emb, fusion=E.Fusion(weight=0.0, method="rrf"))] == [h["sid"] for h in plain[:20]]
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
