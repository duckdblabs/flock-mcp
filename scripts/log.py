#!/usr/bin/env python3
"""log.py stats [--base B] [--days N] | sql "<query>" [--base B] | on | off | where"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import log
a = sys.argv[1:]
opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
cmd = a[0] if a else "stats"
if cmd == "stats":
    print(json.dumps(log.stats(opt("--base"), days=int(opt("--days", 30))), indent=1, default=str))
elif cmd == "sql":
    cols, rows = log.sql(a[1], opt("--base")); print("\t".join(cols)); [print("\t".join(map(str, r))) for r in rows]
elif cmd in ("on", "off"):
    log.set_enabled(cmd == "on"); print("logging", cmd)
elif cmd == "where":
    print(log.LOCAL_DIR, "enabled" if log.enabled() else "OFF")
