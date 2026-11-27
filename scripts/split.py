#!/usr/bin/env python3
"""split.py <base> <file> [--section ID ...] [--stub]"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import split
a = sys.argv[1:]
only = None
if "--section" in a:
    only = set(x for x in a[a.index("--section") + 1:] if not x.startswith("--"))
r = split.split_file(a[0], a[1], only=only, stub="--stub" in a)
for p, sid, h in r["written"]:
    print(f"{sid}  {p.name:60.60}  {h[:60]}")
for d in r["drafts"]:
    print(f"draft  {d}")
print(f"parent -> {r['overview']}")
