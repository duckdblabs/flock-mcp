"""The embedding models flock-mcp knows how to fetch, pinned by content hash (docs/design/2026-12-28-embeddings.md).

`flock-mcp model fetch` is the ONLY code path that downloads anything; the server never does. A fetched model
lives in ~/.cache/flock-mcp/models/<name>/ and, once complete, is used by `serve` without any configuration
(no `[embeddings]` table, no FLOCK_MCP_EMBED_DIR): model present = hybrid search on, model absent = BM25.

Sources, in order: the tarball published as a release asset on this repository (boxes reach GitHub), then the
upstream Hugging Face files at the pinned revision. Every file is checked against its sha256 before the
directory is moved into place, whichever source it came from, so a mismatched or truncated download never
becomes the model.
"""
from __future__ import annotations
import hashlib, io, os, shutil, sys, tarfile, tempfile, urllib.request
from pathlib import Path

RELEASES = "https://github.com/duckdblabs/flock-mcp/releases/download"
MODELS_DIR = Path(os.environ.get("FLOCK_MCP_MODELS_DIR", "~/.cache/flock-mcp/models")).expanduser()
DEFAULT_MODEL = "bge-small-en-v1.5"

MODELS = {
    "bge-small-en-v1.5": {
        "backend": "onnx",
        "base": "BAAI/bge-small-en-v1.5",                      # MIT, 33M params, 384-d
        "license": "MIT",
        "upstream": "Qdrant/bge-small-en-v1.5-onnx-Q",         # the ONNX export, as published
        "revision": "aa8f8b060edb00e03bfdd08813a2949946c8ba55",
        "release_tag": "model-bge-small-en-v1.5-51f1bd0a",      # tag of the release asset on duckdblabs/flock-mcp
        "asset": "bge-small-en-v1.5-onnx-51f1bd0a.tar.gz",
        "files": {                                               # name -> sha256; the model is exactly these
            "config.json": "13582bcf2effc85b7bf3d3f5532e686bc1c9ce86bb009d10f0ec33cbe92299dd",
            "special_tokens_map.json": "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a",
            "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
            "tokenizer_config.json": "0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53",
            "model_optimized.onnx": "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
        },
        "size_mb": 64,
    },
}


def model_dir(name: str = DEFAULT_MODEL, root: Path | None = None) -> Path:
    return (root or MODELS_DIR) / name


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(d: Path, name: str = DEFAULT_MODEL) -> list[str]:
    """Problems with the model directory, [] when it is exactly the pinned files."""
    spec = MODELS[name]
    out = []
    for fname, want in spec["files"].items():
        p = d / fname
        if not p.is_file():
            out.append(f"missing {fname}")
        elif sha256_of(p) != want:
            out.append(f"sha256 mismatch {fname}")
    return out


def installed(name: str = DEFAULT_MODEL, root: Path | None = None) -> Path | None:
    """The model directory when it is present and complete, else None. Cheap enough to run at server start
    (five files, one 64 MB hash)."""
    d = model_dir(name, root)
    return d if d.is_dir() and not verify(d, name) else None


def _download(url: str, dest: Path, timeout: int = 120) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "flock-mcp model fetch"})
    with urllib.request.urlopen(req, timeout=timeout) as r, dest.open("wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def _extract_tar(src: Path, into: Path, spec: dict) -> None:
    """Pull the model's files out of the tarball, whatever directory prefix they carry; nothing else is written."""
    want = set(spec["files"])
    with tarfile.open(src) as t:
        for m in t.getmembers():
            base = Path(m.name).name
            if m.isfile() and base in want and ".." not in m.name:
                with t.extractfile(m) as fsrc, (into / base).open("wb") as fdst:
                    shutil.copyfileobj(fsrc, fdst, 1 << 20)


def fetch(name: str = DEFAULT_MODEL, root: Path | None = None, source: str | None = None, force: bool = False,
          log=lambda s: print(s, file=sys.stderr)) -> Path:
    """Fetch `name` into <root>/<name>; returns the directory. `source` overrides the sources: a tarball URL or
    path, or a directory holding the files. Verified before it is moved into place; an existing complete
    directory is kept unless `force`."""
    if name not in MODELS:
        raise SystemExit(f"unknown model {name!r}; known: {', '.join(MODELS)}")
    spec, dest = MODELS[name], model_dir(name, root)
    if not force and dest.is_dir() and not verify(dest, name):
        log(f"model {name}: already at {dest}"); return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=dest.parent))
    try:
        sources = [source] if source else [f"{RELEASES}/{spec['release_tag']}/{spec['asset']}", "huggingface"]
        errors = []
        for src in sources:
            for p in tmp.iterdir():
                p.unlink()
            try:
                if src == "huggingface":
                    for fname in spec["files"]:
                        _download(f"https://huggingface.co/{spec['upstream']}/resolve/{spec['revision']}/{fname}", tmp / fname)
                elif Path(src).expanduser().is_dir():
                    for fname in spec["files"]:
                        shutil.copyfile(Path(src).expanduser() / fname, tmp / fname)
                else:
                    tarball = tmp / "model.tar.gz"
                    if "://" in src:
                        _download(src, tarball)
                    else:
                        shutil.copyfile(Path(src).expanduser(), tarball)
                    _extract_tar(tarball, tmp, spec); tarball.unlink()
                problems = verify(tmp, name)
                if problems:
                    raise ValueError("; ".join(problems))
                if dest.exists():
                    shutil.rmtree(dest)
                tmp.rename(dest)
                log(f"model {name}: fetched from {src} into {dest} ({spec['size_mb']} MB, {spec['license']}, {spec['base']})")
                return dest
            except Exception as e:   # try the next source; report all at the end
                errors.append(f"{src}: {type(e).__name__}: {e}")
                log(f"model {name}: {src} failed ({type(e).__name__}: {str(e)[:120]})")
        raise SystemExit(f"model {name}: no source worked:\n  " + "\n  ".join(errors))
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def cli(argv: list[str]) -> int:
    """flock-mcp model fetch [NAME] [--dir ROOT] [--from SRC] [--force] | model verify [NAME] [--dir ROOT] | model list"""
    if not argv or argv[0] not in ("fetch", "verify", "list", "path"):
        print(cli.__doc__, file=sys.stderr); return 2
    cmd, a = argv[0], argv[1:]
    root, source, force = None, None, False
    if "--dir" in a:
        i = a.index("--dir"); root = Path(a[i + 1]).expanduser(); del a[i:i + 2]
    if "--from" in a:
        i = a.index("--from"); source = a[i + 1]; del a[i:i + 2]
    if "--force" in a:
        a.remove("--force"); force = True
    name = a[0] if a else DEFAULT_MODEL
    if cmd == "list":
        for n, s in MODELS.items():
            d = installed(n, root)
            print(f"{n:22} {s['backend']:6} {s['size_mb']:>3} MB  {s['license']:4} {s['base']:28} {'installed at ' + str(d) if d else 'not installed'}")
        return 0
    if cmd == "path":
        print(model_dir(name, root)); return 0
    if cmd == "verify":
        d = model_dir(name, root); problems = verify(d, name) if d.is_dir() else [f"no directory {d}"]
        print(f"model {name}: {'ok at ' + str(d) if not problems else 'problems: ' + '; '.join(problems)}")
        return 0 if not problems else 1
    d = fetch(name, root, source, force)
    try:
        import onnxruntime, tokenizers  # noqa: F401
    except ImportError:
        print("note: the onnx extra is not installed in this environment; install flock-mcp[onnx] (uv tool install "
              "\"flock-mcp[onnx] @ git+https://github.com/duckdblabs/flock-mcp\") or the server stays BM25-only", file=sys.stderr)
    print(d)
    return 0
