"""km — the base-side CLI the workflows call.

    km index build <base> --out <file.duckdb> [--no-strict]   build the search index (what the server does on the fly)
    km gaps [--base NAME] | km gaps file N.. --base-path P | km gaps drop N..   the queued misses, as scripts/gaps.py
    km sweep <base> [--digest]                                 print the miss clusters; the weekly digest reads this
    km search [--base PATH|owner/repo] [--limit N] <question>  the same search the server runs, from the shell

Before this, the console script was a stub that printed its arguments and exited 0, so the
index workflow went green while building nothing.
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
    cs = G.clusters(G.queue(opt("--base")))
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
    bp = Path(opt("--base-path", ".")).resolve(); cfg = load_base_config(bp); alias = T.whoami()
    for c in chosen:
        print(c["n"], "->", G.file_cluster(c, bp, cfg, alias))
    return 0


def _sweep(argv):
    # The digest is the cluster listing; posting it anywhere is the caller's job (the workflow
    # has the webhook secret, this tool does not). Without a queue there is nothing to say.
    return _gaps([x for x in argv if x != "--digest" and not Path(x).is_dir()])


def _search(argv):
    a = list(argv)
    bases_arg, limit = [], 5
    while "--base" in a:
        i = a.index("--base"); bases_arg.append(a[i + 1]); del a[i:i + 2]
    if "--limit" in a:
        i = a.index("--limit"); limit = int(a[i + 1]); del a[i:i + 2]
    if not a:
        return _usage()
    q = " ".join(a)
    from flock_mcp.server.bases import load_bases
    from flock_mcp.indexer import query as Q
    bases = load_bases(bases_arg or None)
    hits = []
    for b in bases:
        for h in Q.search(b.con, q, limit=limit):
            h["base"] = b.name; h["cite"] = h["file_id"] if not h["position"] else h["sid"]; hits.append(h)
    hits.sort(key=lambda h: -h["score"]); hits = hits[:limit]
    thr = min(b.config.get("thresholds", {}).get("miss_score", 3.0) for b in bases)
    cov = min(b.config.get("thresholds", {}).get("min_coverage", 0.5) for b in bases)
    print(f"{'miss' if Q.is_miss(hits, thr, cov) else 'hit'}: {len(hits)} result(s) for {q!r}")
    for h in hits:
        print(f"[{h['cite']}] {h['score']:.1f}/{h['coverage']:.0%} {h['kind']} {h['last_verified']}  {h['title']}")
        print(f"        {h['path']}" + (f"  §{h['heading']}" if h["position"] else ""))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return _usage()
    cmd, rest = argv[0], argv[1:]
    if cmd == "index":
        return _index(rest)
    if cmd == "gaps":
        return _gaps(rest)
    if cmd == "sweep":
        return _sweep(rest)
    if cmd == "search":
        return _search(rest)
    return _usage()
