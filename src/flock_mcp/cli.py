"""flock-mcp — one binary: the MCP server and the collection-side commands.

    flock-mcp [serve] [--collection ALIAS=SOURCE ...]       the MCP server over stdio (default when the first arg is a flag)
    flock-mcp index build <collection-path> [--out F] [--no-strict]   build the search index (what serve does on the fly)
    flock-mcp index publish <collection-path> [--repo O/R]    build + upload the prebuilt index to the repo's `index` release (CI)
    flock-mcp search [--collection SPEC] [--limit N] [--offset N] <question>   the server's search, from the shell
    flock-mcp gaps [--collection ALIAS] | gaps file N.. --path P | gaps drop N..   the queued reports
    flock-mcp sweep <collection-path> [--digest]              print the report clusters; the weekly digest reads this
    flock-mcp discover <org> [--write]                        collections the current gh login can read, as config entries
    flock-mcp init <path> [--name N] [--profile P] [--repo O/R] [--description D] [--lead @x] [--public]   scaffold a collection
    flock-mcp ids mint | ids add <path> | ids add-sections <path> | ids check <path>   mint an id; stamp missing file/section ids; check the namespace
    flock-mcp new <collection-path> <area>/<topic> --kind K [--title T] [--owner @x]   a memory file with minted id and frontmatter; prints path and id
    flock-mcp ingest flock <flock-clone> <collection-path> [--select team|personal] [--owner @x]   bring a ducklabs-flock shared_memories tree in
    flock-mcp model fetch [NAME] [--from SRC] [--force] | model verify | model list   the embedding model (the only command that downloads; fetched = used by serve)

`km` is the deprecated name of the same binary, kept one release for the index workflow.
"""
import sys
from pathlib import Path


def _usage(code=2):
    print(__doc__.strip(), file=sys.stderr)
    return code


def _index_publish(argv):
    """index publish <collection-path> [--repo O/R] [--keep N]: build the index with this machine's model (or BM25
    only) and upload it to the collection repo's rolling `index` release as knowledge-<sha>-s<schema>-<model>.duckdb,
    so a server at that commit downloads it instead of building (collections.ensure_index). Meant for the
    collection's CI on every push to main (.github/workflows/publish-index.yml, workflow_call)."""
    import subprocess, tempfile
    a = list(argv); repo = None; keep = 10
    if "--repo" in a:
        i = a.index("--repo"); repo = a[i + 1]; del a[i:i + 2]
    if "--keep" in a:
        i = a.index("--keep"); keep = int(a[i + 1]); del a[i:i + 2]
    base = Path(a[0] if a else ".").resolve()
    from flock_mcp.indexer.build import build, load_base_config, git_sha
    from flock_mcp.server import collections as C
    cfg = load_base_config(base)
    repo = repo or cfg["base"].get("repo")
    if not repo:
        print("index publish: no repo (config.toml [base].repo or --repo)", file=sys.stderr); return 2
    C.set_embeddings(None)                         # a fetched default model is used, as the server does
    sha = git_sha(base)
    name = C.index_asset_name(sha, C.EMBEDDER)
    out = Path(tempfile.mkdtemp(prefix="flock-index-")) / name
    build(base, out, strict=True, embedder=C.EMBEDDER)
    gh = lambda *args: subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
    try:
        gh("release", "view", C.INDEX_RELEASE, "-R", repo)
    except subprocess.CalledProcessError:
        gh("release", "create", C.INDEX_RELEASE, "-R", repo, "--prerelease", "--title", "Prebuilt search indexes",
           "--notes", "Rolling release: one prebuilt flock-mcp index per commit on main, named knowledge-<sha>-s<schema>-<model>.duckdb. "
                      "A server at that commit downloads it instead of building. Not a release of the knowledge itself.")
    gh("release", "upload", C.INDEX_RELEASE, "-R", repo, str(out), "--clobber")
    import json
    assets = json.loads(gh("release", "view", C.INDEX_RELEASE, "-R", repo, "--json", "assets"))["assets"]
    assets.sort(key=lambda x: x.get("createdAt") or x.get("updatedAt") or "", reverse=True)
    for old in assets[keep:]:
        gh("release", "delete-asset", C.INDEX_RELEASE, old["name"], "-R", repo, "-y")
    print(f"published {name} to {repo} release {C.INDEX_RELEASE} ({out.stat().st_size // 1024} KB; {len(assets[:keep])} kept)")
    return 0


def _index(argv):
    if argv and argv[0] == "publish":
        return _index_publish(argv[1:])
    if not argv or argv[0] != "build":
        return _usage()
    a = argv[1:]
    strict = "--no-strict" not in a
    a = [x for x in a if x != "--no-strict"]
    out = None
    if "--out" in a:
        i = a.index("--out"); out = a[i + 1]; del a[i:i + 2]
    base = Path(a[0] if a else ".").resolve()
    out = Path(out) if out else base / "index" / "knowledge.duckdb"
    from flock_mcp.indexer.build import build
    build(base, out, strict=strict)
    import duckdb
    con = duckdb.connect(str(out), read_only=True)
    files, sections = con.execute("SELECT (SELECT count(*) FROM files), (SELECT count(*) FROM sections)").fetchone()
    print(f"index: {out} ({files} files, {sections} sections)")
    return 0


def _gaps(argv):
    from flock_mcp import gaps as G
    opt = lambda n, d=None: argv[argv.index(n) + 1] if n in argv else d
    cs = G.clusters(G.queue(opt("--collection") or opt("--base")))
    if not argv or argv[0] not in ("file", "drop"):
        if not cs:
            print("queue empty"); return 0
        for c in cs:
            print(f"[{c['n']}] asked {c['asked']}x / {c['sessions']} sessions  {c['prefix'] or '-'}\n     {c['question'][:110]}"
                  + (f"\n     partial: {c['partial'][:100]}" if c['partial'] else ""))
        return 0
    nums = {int(x) for x in argv[1:] if x.isdigit()}
    chosen = [c for c in cs if c["n"] in nums]
    if argv[0] == "drop":
        for c in chosen:
            G.drop_cluster(c); print("dropped", c["n"])
        return 0
    from flock_mcp.indexer.build import load_base_config
    from flock_mcp.server import tracker as T
    bp = Path(opt("--path") or opt("--base-path") or ".").resolve(); cfg = load_base_config(bp); alias = T.whoami()
    for c in chosen:
        print(c["n"], "->", G.file_cluster(c, bp, cfg, alias))
    return 0


def _sweep(argv):
    # The digest is the cluster listing; posting it anywhere is the caller's job (the workflow
    # has the webhook secret, this tool does not). Without a queue there is nothing to say.
    return _gaps([x for x in argv if x != "--digest" and not Path(x).is_dir()])


def _search(argv):
    a = list(argv)
    specs, limit, offset = [], 5, 0
    for flag in ("--collection", "--base"):
        while flag in a:
            i = a.index(flag); specs.append(a[i + 1]); del a[i:i + 2]
    if "--limit" in a:
        i = a.index("--limit"); limit = int(a[i + 1]); del a[i:i + 2]
    if "--offset" in a:
        i = a.index("--offset"); offset = int(a[i + 1]); del a[i:i + 2]
    if not a:
        return _usage()
    q = " ".join(a)
    from flock_mcp.server.collections import load_collections
    from flock_mcp.indexer import query as Q
    cols, _ = load_collections(specs or None)
    for c in cols:
        page = Q.search_page(c.con, q, limit=limit, offset=offset)
        print(f"{c.alias}: {page['total']} match(es) for {q!r}, showing {offset}..{offset + len(page['hits'])}")
        for h in page["hits"]:
            ref = f"{c.alias}/{h['file_id'] if not h['position'] else h['sid']}"
            print(f"[{ref}] {h['score']:.1f}/{h['coverage']:.0%} {h['kind']} {h['last_verified']}  {h['title']}")
            print(f"        {h['path']}" + (f"  §{h['heading']}" if h["position"] else ""))
    return 0


def _discover(argv):
    a = [x for x in argv if x != "--write"]
    if not a:
        return _usage()
    from flock_mcp.server import collections as C
    found = C.discover(a[0])
    if not found:
        print(f"no collection-shaped repo readable in {a[0]}", file=sys.stderr); return 1
    text = C.to_toml(found)
    if "--write" in argv:
        C.DEFAULT_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        existing = C.DEFAULT_CONFIG.read_text() if C.DEFAULT_CONFIG.exists() else ""
        new = [e for e in found if f'repo = "{e["repo"]}"' not in existing]
        if not new:
            print(f"{C.DEFAULT_CONFIG}: nothing to add"); return 0
        with C.DEFAULT_CONFIG.open("a") as f:
            f.write(("\n" if existing and not existing.endswith("\n") else "") + C.to_toml(new))
        print(f"{C.DEFAULT_CONFIG}: added {len(new)} collection(s): " + ", ".join(e["alias"] for e in new))
        return 0
    print(text, end="")
    return 0


def _init(argv):
    a = list(argv)
    opt = {}
    for k in ("--name", "--profile", "--repo", "--description", "--lead"):
        if k in a:
            i = a.index(k); opt[k[2:]] = a[i + 1]; del a[i:i + 2]
    public = "--public" in a
    a = [x for x in a if x != "--public"]
    from flock_mcp.init_collection import init
    written = init(Path(a[0] if a else "."), visibility="public" if public else "private", **opt)
    print("\n".join(f"wrote {w}" for w in written) if written else "nothing to write: every file exists")
    print("next: edit config.toml (repo, description), CODEOWNERS; add memories under collection/; commit")
    return 0


def _new(argv):
    a = list(argv); opt = {}
    for k in ("--kind", "--title", "--owner"):
        if k in a:
            i = a.index(k); opt[k[2:]] = a[i + 1]; del a[i:i + 2]
    if len(a) < 2 or "kind" not in opt:
        return _usage()
    import datetime as dt, tomllib
    from flock_mcp import ids as I
    from flock_mcp.indexer.build import load_profile
    base = Path(a[0]).resolve(); rel = a[1].strip("/")
    if not rel.endswith(".md"):
        rel += ".md"
    dst = base / I.ITEMS_DIR / rel
    if dst.exists():
        print(f"{dst} exists", file=sys.stderr); return 1
    cfg = tomllib.loads((base / "config.toml").read_text())
    kinds = load_profile(cfg["base"]["profile"])["kinds"]
    if opt["kind"] not in kinds:
        print(f"kind {opt['kind']!r} not in profile kinds {kinds}", file=sys.stderr); return 1
    owner = opt.get("owner") or cfg.get("people", {}).get("lead", "@CHANGE-ME")
    new_id = I.mint(set(I.collect_ids(base)))
    title = opt.get("title") or dst.stem.replace("-", " ").capitalize()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(f"""---
id: {new_id}
topic: {dst.stem}
kind: {opt['kind']}
owner: "{owner}"
last_verified: {dt.date.today().isoformat()}
sources: []
---
# {title}

""")
    print(f"{dst.relative_to(base)}  id {new_id}  (link it from an overview as [[{new_id}]])")
    return 0


def _ingest(argv):
    a = list(argv); opt = {"--select": "team", "--owner": "@carlopi"}
    for k in list(opt):
        if k in a:
            i = a.index(k); opt[k] = a[i + 1]; del a[i:i + 2]
    if len(a) < 3 or a[0] != "flock":
        return _usage()
    from flock_mcp.ingest import flock as F
    n, skipped = F.ingest(Path(a[1]), Path(a[2]), owner=opt["--owner"], select=opt["--select"])
    print(f"wrote {n} file(s) ({opt['--select']})" + (f"; skipped {len(skipped)}:" if skipped else ""))
    for s in skipped:
        print("  ", s)
    return 0


def _ids(argv):
    from flock_mcp import ids as I
    if not argv:
        return _usage()
    sub, rest = argv[0], argv[1:]
    if sub == "mint":
        base = Path(rest[0]).resolve() if rest else None
        print(I.mint(set(I.collect_ids(base)) if base and (base / I.ITEMS_DIR).exists() else set())); return 0
    base = Path(rest[0] if rest else ".").resolve()
    if sub == "add":
        for p, i in I.add_missing_ids(base):
            print(f"{i}  {p.relative_to(base)}")
        return 0
    if sub == "add-sections":
        for p, h, i in I.add_section_ids(base):
            print(f"{i}  {p.relative_to(base)}  ## {h}")
        return 0
    if sub == "check":
        problems = I.check(base)
        print("\n".join(problems) if problems else f"ok: {len(I.collect_ids(base))} ids, no problems")
        return 1 if problems else 0
    return _usage()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0].startswith("-"):
        from flock_mcp.server.main import run
        return run(argv)
    cmd, rest = argv[0], argv[1:]
    if cmd == "serve":
        from flock_mcp.server.main import run
        return run(rest)
    if cmd == "index":
        return _index(rest)
    if cmd == "gaps":
        return _gaps(rest)
    if cmd == "sweep":
        return _sweep(rest)
    if cmd == "search":
        return _search(rest)
    if cmd == "discover":
        return _discover(rest)
    if cmd in ("init", "init-collection"):
        return _init(rest)
    if cmd == "ids":
        return _ids(rest)
    if cmd == "new":
        return _new(rest)
    if cmd == "ingest":
        return _ingest(rest)
    if cmd == "model":
        from flock_mcp.models import cli as model_cli
        return model_cli(rest)
    return _usage()
