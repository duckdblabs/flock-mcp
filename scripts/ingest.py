#!/usr/bin/env python3
"""ingest.py flock <flock-clone> <base> [--owner @alias]
   ingest.py tree  <dir> <base> --area <python-expr-or-'flat'> [--owner @alias]

Thin CLI over flock_mcp.ingest. `tree` with --area flat puts everything under collection/generic/."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp.ingest import flock, markdown_tree as mt

a = sys.argv[1:]
owner = a[a.index("--owner") + 1] if "--owner" in a else "@CHANGE-ME"
if a[0] == "flock":
    n, skipped = flock.ingest(a[1], a[2], owner=owner)
elif a[0] == "tree":
    n, skipped = mt.ingest(a[1], a[2], area_of=lambda rel: ("generic", "generic"), owner=owner)
else:
    sys.exit(__doc__)
print(f"wrote {n} memories; skipped {len(skipped)}")
for s in skipped[:10]: print(" ", s)
