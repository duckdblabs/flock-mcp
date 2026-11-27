"""Resolve bases from --base args or ~/.config/flock-mcp/config.toml; ensure each has a fresh index.
A local checkout is indexed on the fly into cache_dir when its knowledge sha changed. A git URL is
cloned shallow into cache_dir and refreshed every `refresh_minutes`."""
import os, subprocess, time, tomllib
from dataclasses import dataclass, field
from pathlib import Path
from ..indexer.build import build, load_base_config, git_sha
from ..indexer import query as Q

DEFAULT_CONFIG = Path(os.environ.get("FLOCK_MCP_CONFIG", "~/.config/flock-mcp/config.toml")).expanduser()
DEFAULT_CACHE = Path("~/.cache/flock-mcp").expanduser()

@dataclass
class Base:
    name: str
    path: Path
    visibility: str
    profile: str
    index: Path
    config: dict = field(default_factory=dict)
    con: object = None

def _clone_or_pull(url: str, cache: Path, refresh_minutes: int) -> Path:
    name = url.rstrip("/").split("/")[-1].removesuffix(".git")
    dst = cache / "bases" / name
    stamp = dst / ".flock-mcp-synced"
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(dst)], check=True)
        stamp.touch()
    elif not stamp.exists() or time.time() - stamp.stat().st_mtime > refresh_minutes * 60:
        subprocess.run(["git", "-C", str(dst), "pull", "-q", "--ff-only"], check=False)
        stamp.touch()
    return dst

def _owner_repo(url: str) -> str | None:
    import re
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None

def ensure_index(path: Path, cache: Path) -> Path:
    cfg = load_base_config(path)
    out = cache / "index" / f"{cfg['base']['name']}.duckdb"
    sha = git_sha(path)
    stale = True
    if out.exists():
        try:
            con = Q.connect(str(out)); stale = Q.stats(con).get("knowledge_sha") != sha; con.close()
        except Exception:
            stale = True
    if stale:
        build(path, out, strict=False)
    return out

def load_bases(base_args: list[str] | None = None, config_path: Path = DEFAULT_CONFIG) -> list[Base]:
    cache, entries, refresh = DEFAULT_CACHE, [], 60
    if base_args:
        entries = [{"path": b} if not b.startswith(("http", "git@")) else {"url": b} for b in base_args]
    elif config_path.exists():
        cfg = tomllib.loads(config_path.read_text())
        cache = Path(cfg.get("cache_dir", str(DEFAULT_CACHE))).expanduser()
        refresh = int(cfg.get("refresh_minutes", 60))
        entries = [e for e in cfg.get("bases", []) if e.get("enabled", True)]
    else:
        raise SystemExit(f"no --base given and no config at {config_path}")
    bases = []
    for e in entries:
        path = Path(e["path"]).expanduser().resolve() if "path" in e else _clone_or_pull(e["url"], cache, refresh)
        bcfg = load_base_config(path)
        if "url" in e:
            derived = _owner_repo(e["url"])
            declared = bcfg["base"].get("repo")
            if declared and derived and derived.lower() != declared.lower():
                raise SystemExit(f"{e['url']}: config.toml says repo = {declared!r}; refusing to file issues to the wrong tracker")
        idx = ensure_index(path, cache)
        b = Base(name=bcfg["base"]["name"], path=path, visibility=bcfg["base"].get("visibility", "private"),
                 profile=bcfg["base"]["profile"], index=idx, config=bcfg)
        b.con = Q.connect(str(b.index))
        bases.append(b)
    return bases
