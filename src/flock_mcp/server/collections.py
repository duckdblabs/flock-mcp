"""Collections: the units the server serves (docs/contracts/tools.md).

A collection is bound to an alias at startup (`--collection alias=source`, or the config file) or for
one session by `add`. `source` is a local path, `owner/repo` (cloned with `gh`, the user's login) or a
git URL. A clone that fails is a failure: no "unavailable" state. Direction comes from the profile:
`pull` (remote is truth, local cache), `push` (local is truth, remote sink), `both` (a knowledge base:
pull memories, push reports). The question log is a built-in push collection, alias `log`.
"""
import json, os, re, subprocess, time, tomllib
from dataclasses import dataclass, field
from pathlib import Path
from ..indexer.build import build, load_base_config, load_profile, git_sha
from ..indexer import query as Q, embed as E
from .. import log as L, ids as idmod

DEFAULT_CONFIG = Path(os.environ.get("FLOCK_MCP_CONFIG", "~/.config/flock-mcp/config.toml")).expanduser()
DEFAULT_CACHE = Path("~/.cache/flock-mcp").expanduser()
EMBEDDER = None                 # one per server, from [embeddings] in the config or FLOCK_MCP_EMBED_DIR; None = BM25 only
FUSION = E.Fusion()

def set_embeddings(cfg: dict | None):
    global EMBEDDER, FUSION
    EMBEDDER = E.load_embedder(cfg)
    FUSION = E.fusion_from_config(cfg)
PENDING_DIR = L.LOCAL_DIR.parent / "pending"       # spool of reports that could not reach the tracker yet
ALIAS_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
SHORT_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
LOG_ALIAS = "log"


@dataclass
class Collection:
    alias: str
    path: Path
    source: str
    source_kind: str                 # path | repo | url
    visibility: str
    profile: str
    direction: str                   # pull | push | both
    index: Path | None
    config: dict = field(default_factory=dict)
    con: object = None
    description: str | None = None          # what the collection says about itself (its config.toml)
    local_description: str | None = None    # what this server's config or `add` said about it

    @property
    def name(self) -> str:
        return self.config["base"]["name"]

    @property
    def repo(self) -> str | None:
        return self.config.get("base", {}).get("repo")

    @property
    def gaps_mode(self) -> str:
        return self.config.get("gaps", {}).get("mode") or ("queue" if self.source_kind == "path" else "live")

    def sha(self) -> str:
        return Q.stats(self.con).get("knowledge_sha", "unknown") if self.con else "none"

    def pending(self) -> int:
        """Reports not yet at the tracker: the spool plus, in queue mode, the unfiled queue."""
        n = len(spool_items(self.alias))
        if self.gaps_mode == "queue":
            from .. import gaps as G
            n += len(G.queue(self.alias))
        return n

    def record(self) -> dict:
        st = Q.stats(self.con) if self.con else {}
        return {"alias": self.alias, "source": self.source, "source_kind": self.source_kind,
                "description": self.description, "local_description": self.local_description,
                "visibility": self.visibility, "profile": self.profile, "direction": self.direction,
                "index": st.get("knowledge_sha"), "built_at": st.get("built_at"), "files": int(st.get("n_files", 0) or 0),
                "pending": self.pending(), "gaps_mode": self.gaps_mode, "tracker": self.repo,
                "embed_model": st.get("embed_model") if EMBEDDER is not None else None,
                "fusion": {"method": FUSION.method, "weight": FUSION.weight, "rrf_k": FUSION.rrf_k, "pool": FUSION.pool} if EMBEDDER is not None else None}


class LogCollection:
    """This machine's question log as a collection: direction push, searchable, pushed only if `source` set."""
    alias = LOG_ALIAS
    direction = "push"
    visibility = "private"
    profile = "log"
    con = None
    description = "this machine's question log: every search, explore and report, redacted"

    def __init__(self, source: str | None = None, local_description: str | None = None):
        self.source, self.local_description = source, local_description

    def pending(self) -> int:
        return L.count_rows() if self.source else 0

    def record(self) -> dict:
        return {"alias": self.alias, "source": self.source, "source_kind": "none" if not self.source else "url",
                "description": self.description, "local_description": self.local_description,
                "visibility": self.visibility, "profile": self.profile, "direction": self.direction,
                "index": None, "built_at": None, "files": L.count_rows(), "pending": self.pending(),
                "gaps_mode": None, "tracker": None}


# ---- specs and config -------------------------------------------------------------------------

def classify(arg: str) -> tuple[str, str]:
    """-> ('path'|'repo'|'url', value). `owner/repo` is a GitHub repo unless such a directory exists."""
    if arg.startswith(("http://", "https://", "git@", "ssh://")):
        return "url", arg
    if SHORT_RE.match(arg) and not Path(arg).expanduser().is_dir():
        return "repo", arg
    return "path", arg

def parse_spec(spec: str) -> dict:
    """'alias=source' or 'source' -> entry dict {alias?, path|repo|url}."""
    alias, source = (spec.split("=", 1) if "=" in spec and not spec.startswith(("http", "git@", "ssh")) else (None, spec))
    kind, val = classify(source)
    e = {kind: val}
    if alias:
        e["alias"] = alias
    return e

def entries_from_config(config_path: Path = DEFAULT_CONFIG) -> tuple[list[dict], dict]:
    cfg = tomllib.loads(config_path.read_text())
    entries = [e for e in cfg.get("collections", []) + cfg.get("bases", []) if e.get("enabled", True)]
    return entries, cfg


# ---- loading ----------------------------------------------------------------------------------

def _clone_or_pull(src: str, cache: Path, refresh_minutes: int) -> Path:
    """src is 'owner/repo' (cloned via `gh repo clone`, user's auth) or a git URL. Raises on failure."""
    name = src.rstrip("/").split("/")[-1].removesuffix(".git")
    dst = cache / "bases" / name
    stamp = dst / ".flock-mcp-synced"
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if SHORT_RE.match(src):
            subprocess.run(["gh", "repo", "clone", src, str(dst), "--", "--depth", "1", "-q"], check=True, capture_output=True, text=True)
        else:
            subprocess.run(["git", "clone", "-q", "--depth", "1", src, str(dst)], check=True, capture_output=True, text=True)
        stamp.touch()
    elif not stamp.exists() or time.time() - stamp.stat().st_mtime > refresh_minutes * 60:
        subprocess.run(["git", "-C", str(dst), "pull", "-q", "--ff-only"], check=False, capture_output=True)
        stamp.touch()
    return dst

def _owner_repo(url: str) -> str | None:
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None

def ensure_index(path: Path, cache: Path) -> Path:
    cfg = load_base_config(path)
    out = cache / "index" / f"{cfg['base']['name']}.duckdb"
    sha = git_sha(path)
    stale = True
    if out.exists():
        try:
            con = Q.connect(str(out)); st = Q.stats(con); con.close()
            # stale when the commit moved, or when the index's embeddings are not from this server's model
            stale = st.get("knowledge_sha") != sha or (EMBEDDER is not None and st.get("embed_model") != EMBEDDER.name)
        except Exception:
            stale = True
    if stale:
        build(path, out, strict=False, embedder=EMBEDDER)
    return out

def load_one(entry: dict, cache: Path = DEFAULT_CACHE, refresh: int = 60) -> Collection:
    """Load one collection from an entry {alias?, description?, path|repo|url}. Raises on any failure."""
    if "path" in entry:
        path = Path(entry["path"]).expanduser().resolve()
        if not (path / "config.toml").exists():
            raise FileNotFoundError(f"{path}: no config.toml; not a collection")
        kind, source = "path", str(path)
    else:
        source = entry.get("repo") or entry["url"]
        kind = "repo" if "repo" in entry else "url"
        try:
            path = _clone_or_pull(source, cache, refresh)
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"{source}: clone failed: {(e.stderr or '').strip()[:300] or e}") from None
    bcfg = load_base_config(path)
    if kind != "path":
        derived = source if kind == "repo" else _owner_repo(source)
        declared = bcfg["base"].get("repo")
        if declared and derived and derived.lower() != declared.lower():
            raise RuntimeError(f"{source}: config.toml says repo = {declared!r}; refusing to file issues to the wrong tracker")
    profile = load_profile(bcfg["base"]["profile"])
    alias = entry.get("alias") or bcfg["base"]["name"]
    if not ALIAS_RE.match(alias):
        raise ValueError(f"alias {alias!r}: use [a-z][a-z0-9_-]*, at most 32 chars")
    if alias == LOG_ALIAS:
        raise ValueError(f"alias {LOG_ALIAS!r} is reserved for the question log")
    idx = ensure_index(path, cache)
    c = Collection(alias=alias, path=path, source=source, source_kind=kind,
                   visibility=bcfg["base"].get("visibility", "private"), profile=bcfg["base"]["profile"],
                   direction=profile.get("direction", "both"), index=idx, config=bcfg,
                   description=bcfg["base"].get("description"), local_description=entry.get("description"))
    c.con = Q.connect(str(c.index))
    return c

def load_collections(specs: list[str] | None = None, config_path: Path = DEFAULT_CONFIG) -> tuple[list[Collection], LogCollection]:
    """From --collection specs, else the config file. Any failure raises: a collection that cannot be
    loaded is a failure, not a degraded state."""
    cache, refresh, log_src, log_desc, emb = DEFAULT_CACHE, 60, None, None, None
    if specs:
        entries = [parse_spec(s) for s in specs]
    elif config_path.exists():
        entries, cfg = entries_from_config(config_path)
        cache = Path(cfg.get("cache_dir", str(DEFAULT_CACHE))).expanduser()
        refresh = int(cfg.get("refresh_minutes", 60))
        log_src = cfg.get("log", {}).get("push") or cfg.get("log", {}).get("source")
        log_desc = cfg.get("log", {}).get("description")
        emb = cfg.get("embeddings")
    else:
        raise SystemExit(f"no --collection given and no config at {config_path}")
    set_embeddings(emb)          # also honours FLOCK_MCP_EMBED_DIR with --collection specs
    cols: list[Collection] = []
    for e in entries:
        c = load_one(e, cache, refresh)
        if any(x.alias == c.alias for x in cols):
            raise SystemExit(f"alias {c.alias!r} bound twice")
        cols.append(c)
    return cols, LogCollection(log_src, log_desc)


# ---- sync -------------------------------------------------------------------------------------

def _changed_paths(path: Path, before: str, after: str) -> list[str]:
    if before in ("unknown", "none") or before == after:
        return []
    r = subprocess.run(["git", "-C", str(path), "diff", "--name-only", before, after, "--", idmod.ITEMS_DIR],
                       capture_output=True, text=True)
    return [p.removeprefix(idmod.ITEMS_DIR + "/") for p in r.stdout.split() if p.endswith(".md")]

def pull(c: Collection, force: bool = False, refresh_minutes: int = 60) -> dict:
    """Pull (remote sources) and rebuild when the commit moved. Returns before/after and changed refs."""
    before = c.sha()
    if c.source_kind != "path":
        stamp = c.path / ".flock-mcp-synced"
        if force or not stamp.exists() or time.time() - stamp.stat().st_mtime > refresh_minutes * 60:
            subprocess.run(["git", "-C", str(c.path), "pull", "-q", "--ff-only"], check=False, capture_output=True)
            stamp.touch()
    after = git_sha(c.path)
    rebuilt = False
    if before != after:
        c.con.close()
        c.index = ensure_index(c.path, c.index.parent.parent)
        c.con = Q.connect(str(c.index))
        rebuilt = True
    changed = Q.ids_for_paths(c.con, _changed_paths(c.path, before, after)) if rebuilt else []
    return {"alias": c.alias, "index_before": before, "index_after": after, "rebuilt": rebuilt,
            "changed": [f"{c.alias}/{i}" for i in changed]}


# ---- pending spool (reports that could not reach the tracker) ---------------------------------

def _spool(alias: str) -> Path:
    return PENDING_DIR / f"{alias}.ndjson"

def spool_add(alias: str, item: dict):
    PENDING_DIR.mkdir(parents=True, exist_ok=True)
    with _spool(alias).open("a") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")

def spool_items(alias: str) -> list[dict]:
    p = _spool(alias)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

def spool_replace(alias: str, items: list[dict]):
    p = _spool(alias)
    if not items:
        p.unlink(missing_ok=True); return
    PENDING_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items))


# ---- discovery --------------------------------------------------------------------------------

def discover(org: str, limit: int = 200) -> list[dict]:
    """Repos in `org` the current gh login can read that are collection-shaped (root config.toml with
    [base]). Returns entries ready for the config file: alias, repo, description, visibility."""
    out = subprocess.run(["gh", "repo", "list", org, "--limit", str(limit), "--json", "nameWithOwner,visibility,isArchived"],
                         capture_output=True, text=True, check=True).stdout
    found = []
    for r in json.loads(out or "[]"):
        if r.get("isArchived"):
            continue
        full = r["nameWithOwner"]
        raw = subprocess.run(["gh", "api", f"repos/{full}/contents/config.toml", "-H", "Accept: application/vnd.github.raw"],
                             capture_output=True, text=True)
        if raw.returncode != 0:
            continue
        try:
            cfg = tomllib.loads(raw.stdout)
        except tomllib.TOMLDecodeError:
            continue
        base = cfg.get("base")
        if not base or "profile" not in base:
            continue
        found.append({"alias": base.get("name", full.split("/")[1]), "repo": full,
                      "description": base.get("description"), "visibility": base.get("visibility", r.get("visibility", "").lower())})
    return found

def to_toml(entries: list[dict]) -> str:
    lines = []
    for e in entries:
        lines.append("[[collections]]")
        for k in ("alias", "repo", "path", "url", "description"):
            if e.get(k):
                lines.append(f'{k} = {json.dumps(e[k])}')
        lines.append("")
    return "\n".join(lines)
