"""`flock-mcp model fetch` without network: a tarball source is verified file by file, a tampered file is refused
and leaves nothing behind, a directory source works, and a fetched model is what the embedder picks up with no
config. Run: uv run python -I tests/test_model_fetch.py"""
import io, os, sys, tarfile, tempfile, hashlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import models as M

def main():
    root = Path(tempfile.mkdtemp(prefix="flock-model-"))
    name = "unit-test-model"
    files = {"a.json": b'{"a": 1}', "b.onnx": b"\x00" * 1000}
    M.MODELS[name] = {"backend": "onnx", "base": "t", "license": "MIT", "upstream": "x/y", "revision": "0" * 40,
                      "release_tag": "none", "asset": "none.tar.gz", "size_mb": 0,
                      "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    # a tarball with a directory prefix, as the release asset has
    tar = root / "m.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        for k, v in files.items():
            ti = tarfile.TarInfo(f"{name}/{k}"); ti.size = len(v); t.addfile(ti, io.BytesIO(v))
    d = M.fetch(name, root=root / "models", source=str(tar), log=lambda s: None)
    assert d == root / "models" / name and M.verify(d, name) == [] and M.installed(name, root / "models") == d
    assert M.fetch(name, root=root / "models", source=str(tar), log=lambda s: None) == d, "idempotent"
    # tampered: refused, nothing left in place
    bad = root / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        for k, v in files.items():
            v = v + b"x" if k == "b.onnx" else v
            ti = tarfile.TarInfo(k); ti.size = len(v); t.addfile(ti, io.BytesIO(v))
    try:
        M.fetch(name, root=root / "models2", source=str(bad), log=lambda s: None); raise AssertionError("tampered tarball accepted")
    except SystemExit as e:
        assert "sha256 mismatch b.onnx" in str(e), e
    assert not (root / "models2" / name).exists() and not any((root / "models2").glob(".*")), list((root / "models2").iterdir())
    # directory source + the embedder's zero-config pickup
    d2 = M.fetch(name, root=root / "models3", source=str(d), log=lambda s: None)
    assert M.verify(d2, name) == []
    (d / "b.onnx").write_bytes(b"\x00" * 999)
    assert M.installed(name, root / "models") is None, "a damaged install is not used"
    del M.MODELS[name]
    print("OK model fetch: tarball, idempotent, tampered refused, directory source, damaged install ignored")

if __name__ == "__main__":
    main()
