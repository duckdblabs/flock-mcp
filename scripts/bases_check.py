#!/usr/bin/env python3
"""bases_check.py [--base PATH_OR_URL ...]  — resolve bases like the server would, print what loaded."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp.server.bases import load_bases
from flock_mcp.indexer import query as Q
a = sys.argv[1:]
bases = load_bases([x for x in a if x != "--base"] or None)
for b in bases:
    st = Q.stats(b.con)
    print(f"{b.name:28} {b.visibility:8} {b.profile:12} sha={st['knowledge_sha']} files={st['n_files']} index={b.index}")
