"""Collections: the units the server serves (docs/contracts/tools.md).

A collection is bound to an alias at startup (`--collection alias=source`, or the config file) or for
one session by `add`. `source` is a local path, `owner/repo` (cloned with `gh`, the user's login) or a
git URL. A clone that fails is a failure: no "unavailable" state. Direction comes from the profile:
`pull` (remote is truth, local cache), `push` (local is truth, remote sink), `both` (a knowledge base:
pull memories, push reports). The question log is a built-in push collection, alias `log`.
"""
import json, os, re, subprocess, sys, threading, time, tomllib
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

PENDING: dict = {}               # {"cfg": ...} once a background model fetch finished; applied on the next tool call

def _onnx_available() -> bool:
    try:
        import onnxruntime, tokenizers  # noqa: F401
        return True
    except ImportError:
        return False

def start_model_fetch(cfg: dict | None):
    """No model on this machine but the onnx extra is installed: fetch the default model in the background
    (sha256-verified, docs/design/2026-12-28-embeddings.md) so search is BM25 now and hybrid from the next tool
    call after it lands. Opt out with [embeddings] auto_fetch = false or FLOCK_MCP_NO_FETCH=1."""
    cfg = cfg or {}
    if EMBEDDER is not None or os.environ.get("FLOCK_MCP_NO_FETCH") == "1" or cfg.get("auto_fetch", True) is False \
            or cfg.get("backend", "").lower() == "none" or cfg.get("model_dir") or os.environ.get("FLOCK_MCP_EMBED_DIR") \
            or not _onnx_available():
        return
    from .. import models as M
    if M.installed(M.DEFAULT_MODEL):
        return
    def work():
        try:
            M.fetch(M.DEFAULT_MODEL, log=lambda s: print("flock-mcp: " + s, file=sys.stderr))
            PENDING["cfg"] = cfg
        except BaseException as e:            # SystemExit from fetch included: never take the server down
            print(f"flock-mcp: background model fetch failed ({type(e).__name__}: {str(e)[:200]}); search stays BM25", file=sys.stderr)
    threading.Thread(target=work, name="flock-mcp-model-fetch", daemon=True).start()

def apply_pending(cols: list) -> bool:
    """Called from the tool path (one thread): switch to the fetched model and re-point every collection at an
    index built with it (prebuilt from its repo when published, else built now). False when nothing was pending."""
    if "cfg" not in PENDING:
        return False
    cfg = PENDING.pop("cfg")
    set_embeddings(cfg)
    if EMBEDDER is None:
        return False
    for c in cols:
        try:
            c.con.close()
            c.index = ensure_index(c.path, c.index.parent.parent, repo=c.repo)
            c.con = Q.connect(str(c.index))
        except Exception as e:
            print(f"flock-mcp: {c.alias}: re-index with embeddings failed ({e}); reopening the old index", file=sys.stderr)
            c.con = Q.connect(str(c.index))
    print(f"flock-mcp: hybrid search on ({EMBEDDER.name})", file=sys.stderr)
    return True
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
        try:
            if SHORT_RE.match(src):
                subprocess.run(["gh", "repo", "clone", src, str(dst), "--", "--depth", "1", "-q"], check=True, capture_output=True, text=True)
            else:
                subprocess.run(["git", "clone", "-q", "--depth", "1", src, str(dst)], check=True, capture_output=True, text=True)
        except FileNotFoundError as e:
            # the MCP client's PATH is not the user's shell PATH: say what is missing instead of a traceback
            raise RuntimeError(f"{src}: cannot clone, `{e.filename}` is not on PATH ({os.environ.get('PATH', '')}); "
                               "install the GitHub CLI and git, run `gh auth login`, and make sure the MCP client sees them") from None
        stamp.touch()
    elif not stamp.exists() or time.time() - stamp.stat().st_mtime > refresh_minutes * 60:
        subprocess.run(["git", "-C", str(dst), "pull", "-q", "--ff-only"], check=False, capture_output=True)
        stamp.touch()
    return dst

def _owner_repo(url: str) -> str | None:
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None

INDEX_RELEASE = "index"          # rolling release on a collection's repo that carries its prebuilt indexes
SCHEMA = "1"                     # must match ("schema", ...) in indexer/build.py

def model_tag(embedder) -> str:
    """The embedding model as a file-name token: 'bm25' without one, else e.g. 'onnx-bge-small-en-v1.5-384'."""
    return "bm25" if embedder is None else re.sub(r"[^a-z0-9.]+", "-", embedder.name.lower().replace("baai/", "")).strip("-")

def index_asset_name(sha: str, embedder) -> str:
    """Name of a prebuilt index for one commit, schema and model: what `index publish` uploads and `serve` looks for."""
    return f"knowledge-{sha}-s{SCHEMA}-{model_tag(embedder)}.duckdb"

def fetch_prebuilt_index(repo: str, sha: str, out: Path, embedder) -> bool:
    """Download the collection's prebuilt index for this commit and model from its `index` release into `out`.
    True when it landed and its meta agrees (commit, schema, model); False, with nothing written, otherwise.
    Needs `gh` logged in with read access to the repo, as reading the collection already does."""
    name = index_asset_name(sha, embedder)
    tmp = out.with_suffix(".download")
    try:
        tmp.unlink(missing_ok=True)
        subprocess.run(["gh", "release", "download", INDEX_RELEASE, "-R", repo, "-p", name, "-O", str(tmp), "--clobber"],
                       check=True, capture_output=True, text=True, timeout=120)
        con = Q.connect(str(tmp)); st = Q.stats(con); con.close()
        ok = st.get("knowledge_sha") == sha and st.get("schema") == SCHEMA and \
             (st.get("embed_model") or None) == (embedder.name if embedder else None)
        if ok:
            tmp.replace(out); return True
        print(f"flock-mcp: prebuilt index {name} does not match (meta {st}); building locally", file=sys.stderr)
    except subprocess.TimeoutExpired:
        print(f"flock-mcp: prebuilt index {name}: download timed out; building locally", file=sys.stderr)
    except subprocess.CalledProcessError:
        pass                                   # no such asset or no gh: the normal case for a fresh commit
    except Exception as e:
        print(f"flock-mcp: prebuilt index {name}: {type(e).__name__}: {e}; building locally", file=sys.stderr)
    tmp.unlink(missing_ok=True)
    return False

def ensure_index(path: Path, cache: Path, repo: str | None = None) -> Path:
    """The index for this checkout at this commit with this server's model: the cached one when it still matches,
    else the collection repo's prebuilt one (its CI publishes one per commit on main: `flock-mcp index publish`),
    else built here (45 s+ with embeddings, under a second without)."""
    cfg = load_base_config(path)
    out = cache / "index" / f"{cfg['base']['name']}.duckdb"
    sha = git_sha(path)
    stale = True
    if out.exists():
        try:
            con = Q.connect(str(out)); st = Q.stats(con); con.close()
            # stale when the commit moved, or when the index's embeddings are not from this server's model
            stale = st.get("knowledge_sha") != sha or (st.get("embed_model") or None) != (EMBEDDER.name if EMBEDDER else None)
        except Exception:
            stale = True
    if stale:
        out.parent.mkdir(parents=True, exist_ok=True)
        if repo and fetch_prebuilt_index(repo, sha, out, EMBEDDER):
            return out
        # A clone this server manages may sit behind main for up to refresh_minutes; before paying for a local
        # build (minutes with embeddings), pull once and look for the tip's published index (seconds).
        if repo and (path / ".flock-mcp-synced").exists():
            subprocess.run(["git", "-C", str(path), "pull", "-q", "--ff-only"], check=False, capture_output=True)
            (path / ".flock-mcp-synced").touch()
            new_sha = git_sha(path)
            if new_sha != sha and fetch_prebuilt_index(repo, new_sha, out, EMBEDDER):
                return out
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
    idx = ensure_index(path, cache, repo=(source if kind == "repo" else _owner_repo(source)) if kind != "path" else bcfg["base"].get("repo"))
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
    start_model_fetch(emb)       # no model yet but the extra is here: fetch in the background, hybrid from the next call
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
        c.index = ensure_index(c.path, c.index.parent.parent, repo=c.repo)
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
