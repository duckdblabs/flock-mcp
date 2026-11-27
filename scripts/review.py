#!/usr/bin/env python3
"""review.py [--prefix mcp__knowledge__] [--glob PATTERN] [--events]"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from flock_mcp import review as R
a = sys.argv[1:]
opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
ev = R.review(opt("--prefix", "mcp__knowledge__"), opt("--glob"))
print(json.dumps(R.summary(ev), indent=1))
if "--events" in a:
    for e in ev[-25:]:
        print(f"{e['ts']} {e['session']} {e['tool']:16} ret={e['returned']} open={e['opened']} cite={e['cited']} re={int(e['reformulated'])} esc={int(e['escalated'])}  {e['question']}")
