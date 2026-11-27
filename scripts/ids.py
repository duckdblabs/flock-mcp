#!/usr/bin/env python3
"""ids.py add <base> | add-sections <base> | check <base> | mint <base>   (thin CLI over flock_mcp.ids)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import ids

cmd, base = sys.argv[1], sys.argv[2]
if cmd == "add":
    for p, i in ids.add_missing_ids(base):
        print(i, p)
elif cmd == "check":
    probs = ids.check(base)
    print("\n".join(probs) or "ok"); sys.exit(1 if probs else 0)
elif cmd == "add-sections":
    for p, h, i in ids.add_section_ids(base):
        print(i, p.name, "|", h[:70])
elif cmd == "mint":
    print(ids.mint(set(ids.collect_ids(base))))
