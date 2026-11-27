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
    source: str = "path"          # path | repo | url

    @property
    def gaps_mode(self) -> str:
        return self.config.get("gaps", {}).get("mode") or ("queue" if self.source == "path" else "live")

SHORT_RE = __import__("re").compile(r"^[\w.-]+/[\w.-]+$")

def classify(arg: str) -> tuple[str, str]:
    """-> ('path'|'repo'|'url', value). `owner/repo` is a GitHub repo unless such a directory exists."""
    if arg.startswith(("http://", "https://", "git@", "ssh://")):
        return "url", arg
    if SHORT_RE.match(arg) and not Path(arg).expanduser().is_dir():
        return "repo", arg
    return "path", arg

def _clone_or_pull(src: str, cache: Path, refresh_minutes: int) -> Path:
    """src is 'owner/repo' (cloned via `gh repo clone`, user's auth) or a git URL."""
    name = src.rstrip("/").split("/")[-1].removesuffix(".git")
    dst = cache / "bases" / name
    stamp = dst / ".flock-mcp-synced"
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if SHORT_RE.match(src):
            subprocess.run(["gh", "repo", "clone", src, str(dst), "--", "--depth", "1", "-q"], check=True)
        else:
            subprocess.run(["git", "clone", "-q", "--depth", "1", src, str(dst)], check=True)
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
        entries = [{classify(b)[0]: classify(b)[1]} for b in base_args]
    elif config_path.exists():
        cfg = tomllib.loads(config_path.read_text())
        cache = Path(cfg.get("cache_dir", str(DEFAULT_CACHE))).expanduser()
        refresh = int(cfg.get("refresh_minutes", 60))
        entries = [e for e in cfg.get("bases", []) if e.get("enabled", True)]   # keys: path | repo | url
    else:
        raise SystemExit(f"no --base given and no config at {config_path}")
    bases = []
    for e in entries:
        if "path" in e:
            path = Path(e["path"]).expanduser().resolve()
        else:
            path = _clone_or_pull(e.get("repo") or e["url"], cache, refresh)
        bcfg = load_base_config(path)
        if "path" not in e:
            derived = e.get("repo") or _owner_repo(e["url"])
            declared = bcfg["base"].get("repo")
            if declared and derived and derived.lower() != declared.lower():
                raise SystemExit(f"{e['url']}: config.toml says repo = {declared!r}; refusing to file issues to the wrong tracker")
        idx = ensure_index(path, cache)
        b = Base(name=bcfg["base"]["name"], path=path, visibility=bcfg["base"].get("visibility", "private"),
                 profile=bcfg["base"]["profile"], index=idx, config=bcfg,
                 source="path" if "path" in e else ("repo" if "repo" in e else "url"))
        b.con = Q.connect(str(b.index))
        bases.append(b)
    return bases


def refresh(b: Base, refresh_minutes: int = 60):
    """Pull (if the base came from a remote) and rebuild/reconnect when the knowledge sha moved."""
    stamp = b.path / ".flock-mcp-synced"
    if stamp.exists() and time.time() - stamp.stat().st_mtime > refresh_minutes * 60:
        subprocess.run(["git", "-C", str(b.path), "pull", "-q", "--ff-only"], check=False)
        stamp.touch()
    sha = git_sha(b.path)
    if Q.stats(b.con).get("knowledge_sha") != sha:
        b.con.close()
        b.index = ensure_index(b.path, b.index.parent.parent)
        b.con = Q.connect(str(b.index))
