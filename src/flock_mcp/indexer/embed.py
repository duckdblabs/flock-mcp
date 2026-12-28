"""Optional hybrid search: a local sentence-embedding model embeds every section at build time and the
question at query time; query.py fuses the BM25 top-`pool` and the cosine top-`pool` over ALL sections by
reciprocal rank (a section outside one list scores 0 from that list). Design: docs/design/2026-12-28-embeddings.md.

Nothing here downloads anything. `flock-mcp model fetch` (models.py) puts the pinned model under
~/.cache/flock-mcp/models/<name>; when it is there and complete it is used with no configuration at all.
When it is missing, or the optional dependency is not installed, the embedder is None and search is plain
BM25, exactly as before. `[embeddings]` / FLOCK_MCP_EMBED_DIR only matter for another model or other knobs.

Server config:
  [embeddings]
  backend   = "onnx"            # onnx | model2vec | bedrock | none   (default: none)
  model_dir = "~/.cache/flock-mcp/models/bge-small-en-v1.5"   # onnx / model2vec: local files only
  model     = "amazon.titan-embed-text-v2:0"                  # bedrock only
  method = "sweep"  # sweep: best at w, best BM25, best cosine, then score order | score: w * lexical + (1-w) * cosine | rrf
  weight = 0.7    # score: BM25 share, 0..1 (1 = pure BM25, 0 = pure cosine); rrf: cosine term weight
  rrf_k  = 60     # reciprocal-rank-fusion constant (method rrf)
  pool   = 20     # candidates taken from EACH list (BM25 top-pool, cosine top-pool); outside a list = 0 from it
Environment override for the common case: FLOCK_MCP_EMBED_DIR=<model_dir> (backend onnx).
"""
import json, os, sys
from dataclasses import dataclass
from pathlib import Path

DOC_CHARS = 2000          # characters of a section body that go into its embedding (≈ the 512-token window)
BATCH = 32

# pooling and query prefix per model family, keyed by `_name_or_path` in the model's config.json
MODEL_INFO = {
    "BAAI/bge-small-en-v1.5": ("cls", "Represent this sentence for searching relevant passages: "),
    "BAAI/bge-base-en-v1.5": ("cls", "Represent this sentence for searching relevant passages: "),
    "sentence-transformers/all-MiniLM-L6-v2": ("mean", ""),
}

@dataclass
class Fusion:
    weight: float = 0.7       # score: BM25 share in 0..1 (1 = pure BM25, 0 = pure cosine);  rrf: cosine term weight
    rrf_k: int = 60           # rank fusion only
    pool: int = 20            # candidates taken from EACH list (BM25 top-pool, cosine top-pool over all sections)
    method: str = "sweep"     # "score": weight * lexical (0 outside the BM25 top-pool) + (1-weight) * cosine (0..1, every section)
                              # "sweep": best at `weight`, then best pure BM25 not yet taken, then best pure cosine not yet
                              #          taken, then the rest in `score` order at `weight`   (the default, what agents get)
                              # "rrf":   1/(k + bm25_rank) + weight/(k + cosine_rank), 0 from a list the section is not in

def doc_text(title: str, heading: str, body: str, position: int) -> str:
    head = title if position == 0 else f"{title} — {heading}"
    return f"{head}\n{(body or '')[:DOC_CHARS]}"

def _note(msg):
    print(f"flock-mcp embeddings: {msg}", file=sys.stderr)


class OnnxEmbedder:
    """onnxruntime + tokenizers over a directory holding tokenizer.json, config.json and one *.onnx."""
    backend = "onnx"

    def __init__(self, model_dir: Path):
        import numpy as np, onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        onnx = sorted(model_dir.glob("*.onnx"))
        if not onnx:
            raise FileNotFoundError(f"{model_dir}: no .onnx file")
        cfg = json.loads((model_dir / "config.json").read_text()) if (model_dir / "config.json").exists() else {}
        self.model_name = cfg.get("_name_or_path") or model_dir.name
        self.pooling, self.query_prefix = MODEL_INFO.get(self.model_name, ("cls", ""))
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(512); self.tok.enable_padding()
        so = ort.SessionOptions(); so.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
        self.sess = ort.InferenceSession(str(onnx[0]), so, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.dim = int(self.sess.get_outputs()[0].shape[-1])
        self.name = f"onnx:{self.model_name}:{self.dim}"

    def _run(self, texts):
        np = self.np
        enc = self.tok.encode_batch(texts)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        out = self.sess.run(None, feed)[0]                      # (batch, tokens, dim)
        if self.pooling == "mean":
            m = mask[:, :, None].astype(out.dtype)
            vec = (out * m).sum(1) / np.maximum(m.sum(1), 1e-9)
        else:
            vec = out[:, 0]
        vec = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-12)
        return vec.astype(np.float32).tolist()

    def embed_docs(self, texts: list[str]) -> list[list[float]]:
        out = []
        for i in range(0, len(texts), BATCH):
            out += self._run(texts[i:i + BATCH])
        return out

    def embed_query(self, text: str) -> list[float]:
        return self._run([self.query_prefix + text])[0]


class Model2VecEmbedder:
    """model2vec static embeddings (potion-*): numpy-only, ~1 ms for a thousand sections."""
    backend = "model2vec"

    def __init__(self, model_dir: Path):
        from model2vec import StaticModel
        self.m = StaticModel.from_pretrained(str(model_dir))
        self.dim = int(self.m.dim)
        self.name = f"model2vec:{model_dir.name}:{self.dim}"

    def _enc(self, texts):
        import numpy as np
        v = np.asarray(self.m.encode(texts), dtype=np.float32)
        v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        return v.tolist()

    def embed_docs(self, texts): return self._enc(texts)
    def embed_query(self, text): return self._enc([text])[0]


class BedrockEmbedder:
    """Amazon Titan Text Embeddings v2 via boto3; network on every build AND every query."""
    backend = "bedrock"

    def __init__(self, model: str, region: str | None = None, dim: int = 256):
        import boto3
        self.rt = boto3.client("bedrock-runtime", region_name=region or os.environ.get("AWS_REGION", "us-west-2"))
        self.model, self.dim = model, dim
        self.name = f"bedrock:{model}:{dim}"

    def _one(self, text):
        r = self.rt.invoke_model(modelId=self.model, body=json.dumps({"inputText": text[:8000], "dimensions": self.dim, "normalize": True}))
        return json.loads(r["body"].read())["embedding"]

    def embed_docs(self, texts):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(8) as ex:
            return list(ex.map(self._one, texts))

    def embed_query(self, text): return self._one(text)


def fusion_from_config(cfg: dict | None) -> Fusion:
    """[embeddings] weight/rrf_k/pool, each overridable by FLOCK_MCP_EMBED_WEIGHT / _RRF_K / _POOL so a
    box or an eval run can retune without editing the server config. These are the knobs to iterate on."""
    cfg = cfg or {}
    def pick(key, env, cast, default):
        v = os.environ.get(env)
        return cast(v if v not in (None, "") else cfg.get(key, default))
    method = pick("method", "FLOCK_MCP_EMBED_METHOD", str, "sweep").lower()
    if method not in ("score", "rrf", "sweep"):
        print(f"flock-mcp embeddings: unknown fusion method {method!r}, using 'sweep'", file=sys.stderr); method = "sweep"
    w = pick("weight", "FLOCK_MCP_EMBED_WEIGHT", float, 0.7)
    if method == "score" and not 0.0 <= w <= 1.0:
        print(f"flock-mcp embeddings: score weight {w} outside 0..1, clamped", file=sys.stderr); w = min(1.0, max(0.0, w))
    return Fusion(weight=w,
                  rrf_k=pick("rrf_k", "FLOCK_MCP_EMBED_RRF_K", int, 60),
                  pool=pick("pool", "FLOCK_MCP_EMBED_POOL", int, 20), method=method)

def load_embedder(cfg: dict | None):
    """[embeddings] table of the server config (or FLOCK_MCP_EMBED_DIR) -> embedder or None. Never raises:
    a missing model or dependency means plain BM25, noted once on stderr."""
    cfg = dict(cfg or {})
    env_dir = os.environ.get("FLOCK_MCP_EMBED_DIR")
    if env_dir:
        cfg["backend"] = os.environ.get("FLOCK_MCP_EMBED_BACKEND", cfg.get("backend") or "onnx"); cfg["model_dir"] = env_dir
    backend = (cfg.get("backend") or "").lower()
    if not backend and not cfg.get("model_dir"):
        # no configuration at all: a model `flock-mcp model fetch` put in place is used, nothing else is looked for
        from ..models import installed, DEFAULT_MODEL
        d = installed(DEFAULT_MODEL)
        if d is None:
            return None
        cfg["backend"], cfg["model_dir"] = "onnx", str(d); backend = "onnx"
    if backend == "none":
        return None
    try:
        if backend in ("onnx", "model2vec"):
            from ..models import model_dir as _mdir, DEFAULT_MODEL
            d = Path(cfg.get("model_dir") or _mdir(DEFAULT_MODEL)).expanduser()
            if not d.is_dir():
                _note(f"model_dir {d} not found; search is BM25 only (flock-mcp model fetch)"); return None
            return OnnxEmbedder(d) if backend == "onnx" else Model2VecEmbedder(d)
        if backend == "bedrock":
            return BedrockEmbedder(cfg.get("model", "amazon.titan-embed-text-v2:0"), cfg.get("region"), int(cfg.get("dim", 256)))
        _note(f"unknown backend {backend!r}; search is BM25 only")
    except ImportError as e:
        _note(f"{backend} backend needs an optional dependency ({e.name}); install flock-mcp[{backend}]. Search is BM25 only")
    except Exception as e:
        _note(f"{backend} backend failed to load ({e}); search is BM25 only")
    return None

def embed_sections(con, embedder) -> int:
    """Embed every section into embeddings(sid, v FLOAT[dim]) and record the model in meta. Returns rows embedded.
    A fixed-size ARRAY in its own table stores at ~1.1x the raw float size; filling the FLOAT[] list column on
    sections by UPDATE measured ~4x (docs/design/2026-12-28-embeddings.md)."""
    rows = con.execute("""SELECT s.sid, f.title, s.heading, s.body, s.position FROM sections s
                          JOIN files f ON f.id = s.file_id ORDER BY f.path, s.position""").fetchall()
    vecs = embedder.embed_docs([doc_text(t, h, b, p) for _, t, h, b, p in rows])
    con.execute("DROP TABLE IF EXISTS embeddings")
    con.execute(f"CREATE TABLE embeddings(sid VARCHAR PRIMARY KEY, v FLOAT[{embedder.dim}])")
    con.executemany("INSERT INTO embeddings VALUES (?, ?)", [(r[0], v) for v, r in zip(vecs, rows)])
    con.execute("DELETE FROM meta WHERE key IN ('embed_model', 'embed_dim')")
    con.executemany("INSERT INTO meta VALUES (?, ?)", [("embed_model", embedder.name), ("embed_dim", str(embedder.dim))])
    return len(rows)
