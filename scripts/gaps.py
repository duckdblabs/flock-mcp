#!/usr/bin/env python3
"""gaps.py [--base B] | file N [N..] --base-path P | drop N [N..]"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import gaps as G
from flock_mcp.indexer.build import load_base_config
from flock_mcp.server import tracker as T
a = sys.argv[1:]
opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
cs = G.clusters(G.queue(opt("--base")))
if not a or a[0] not in ("file", "drop"):
    if not cs: print("queue empty"); sys.exit()
    for c in cs:
        print(f"[{c['n']}] asked {c['asked']}x / {c['sessions']} sessions  {c['prefix'] or '-'}\n     {c['question'][:110]}" + (f"\n     partial: {c['partial'][:100]}" if c['partial'] else ""))
    sys.exit()
nums = {int(x) for x in a[1:] if x.isdigit()}
chosen = [c for c in cs if c["n"] in nums]
if a[0] == "drop":
    for c in chosen: G.drop_cluster(c); print("dropped", c["n"])
else:
    bp = Path(opt("--base-path", ".")).resolve(); cfg = load_base_config(bp); alias = T.whoami()
    for c in chosen: print(c["n"], "->", G.file_cluster(c, bp, cfg, alias))
