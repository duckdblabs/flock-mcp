import sys
#!/usr/bin/env python3
"""replay.py [--cwd PREFIX] [--index PATH] [--judge] [--limit N] [--out items.json]"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import replay as R
a = sys.argv[1:]
opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
idx = opt("--index") or sys.exit("--index <path to a collection's knowledge.duckdb> is required")
qs = R.extract(opt("--cwd"))
if "--limit" in a: qs = qs[-int(opt("--limit")):]
items = R.replay(qs, idx)
if "--judge" in a: items = R.judge(items)
if "--out" in a: Path(opt("--out")).write_text(json.dumps(items, indent=1, default=str))
print(json.dumps(R.report(items), indent=1))
