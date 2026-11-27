#!/usr/bin/env python3
"""km index build <base> [--out PATH]      build knowledge.duckdb (default <base>/index/knowledge.duckdb)
   km search <index> "query" [--prefix P] [--kind K] [--scope S] [-n N]
   km resolve <index> <id>
   km boot <index> <scope>
   km stats <index>"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

def _opt(a, name, default=None):
    return a[a.index(name) + 1] if name in a else default

def main(a):
    if a[:2] == ["index", "build"]:
        from flock_mcp.indexer.build import build
        base = Path(a[2]); out = Path(_opt(a, "--out", base / "index" / "knowledge.duckdb"))
        r = build(base, out, strict="--lenient" not in a)
        print(f"built {r['out']}: {r['files']} files, {r['sections']} sections, {r['ids']} ids" + (f", {len(r['problems'])} warnings" if r["problems"] else ""))
        for p in r["problems"][:20]: print("  warn:", p)
        return
    from flock_mcp.indexer import query as Q
    con = Q.connect(a[1])
    if a[0] == "search":
        for h in Q.search(con, a[2], prefix=_opt(a, "--prefix"), kind=_opt(a, "--kind"), caller_scope=_opt(a, "--scope"), limit=int(_opt(a, "-n", 10))):
            where = f"{h['file_id']}" + (f"#{h['sid']}" if h["position"] else "")
            print(f"{h['score']:6.2f}  [{where:12}] {h['title'][:50]:50} | {h['heading'][:45]:45} ({h['scope']})")
    elif a[0] == "resolve":
        print(Q.resolve(con, a[2]))
    elif a[0] == "boot":
        for b in Q.boot(con, a[2]): print(f"-- {b['path']} [{b['id']}]\n{b['body'][:300]}\n")
    elif a[0] == "stats":
        for k, v in Q.stats(con).items(): print(f"{k:14} {v}")
    else:
        sys.exit(__doc__)

if __name__ == "__main__":
    main(sys.argv[1:])
