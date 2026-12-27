"""flock-mcp — one binary: the MCP server and the collection-side commands.

    flock-mcp [serve] [--collection ALIAS=SOURCE ...]       the MCP server over stdio (default when the first arg is a flag)
    flock-mcp index build <collection-path> [--out F] [--no-strict]   build the search index (what serve does on the fly)
    flock-mcp search [--collection SPEC] [--limit N] [--offset N] <question>   the server's search, from the shell
    flock-mcp gaps [--collection ALIAS] | gaps file N.. --path P | gaps drop N..   the queued reports
    flock-mcp sweep <collection-path> [--digest]              print the report clusters; the weekly digest reads this
    flock-mcp discover <org> [--write]                        collections the current gh login can read, as config entries
    flock-mcp init <path> [--name N] [--profile P] [--repo O/R] [--description D] [--lead @x] [--public]   scaffold a collection

`km` is the deprecated name of the same binary, kept one release for the index workflow.
"""
import sys
from pathlib import Path


def _usage(code=2):
    print(__doc__.strip(), file=sys.stderr)
    return code


def _index(argv):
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
        thr = c.config.get("thresholds", {}).get("miss_score", 3.0)
        cov = c.config.get("thresholds", {}).get("min_coverage", 0.5)
        verdict = "miss" if (offset == 0 and Q.is_miss(page["hits"], thr, cov)) else "hit"
        print(f"{c.alias}: {verdict}, {page['total']} match(es) for {q!r}, showing {offset}..{offset + len(page['hits'])}")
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
    print("next: edit config.toml (repo, description), CODEOWNERS; add memories under knowledge/; commit")
    return 0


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
    return _usage()
