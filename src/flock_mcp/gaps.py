"""Queued reports: report/log_miss rows kept locally, reviewed and filed in batches (a queue-mode collection's pending push items).

  flock-mcp gaps [--base B]            cluster and list the unfiled queue
  flock-mcp gaps file N [N ...]        file cluster(s) as issues (dedupe against open ones)
  flock-mcp gaps drop N [N ...]        mark cluster(s) handled without filing
"""
import json, re
from pathlib import Path
from . import log as L
from .server import tracker as T

STATE = L.LOCAL_DIR / ".gaps-handled.json"   # {row_key: "filed:<url>" | "dropped"}

def _key(r):
    return f"{r['ts']}|{r['session']}|{r['question'][:80]}"

def _handled() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}

def _mark(keys, value):
    h = _handled(); h.update({k: value for k in keys}); STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(h, indent=0))

def queue(base: str | None = None) -> list[dict]:
    con = L.connect(base)
    cols = ["ts", "base", "alias", "session", "question", "prefix", "partial_answer"]
    rows = [dict(zip(cols, r)) for r in con.execute(
        f"SELECT {', '.join(cols)} FROM log WHERE tool IN ('report', 'log_miss') ORDER BY ts").fetchall()]
    h = _handled()
    rows = [dict(r, ts=str(r["ts"])) for r in rows]
    return [r for r in rows if _key(r) not in h]

def clusters(rows: list[dict], sim=0.5) -> list[dict]:
    """Greedy token-overlap clustering. Each cluster: question (first), asked, sessions, rows."""
    out = []
    for r in rows:
        for c in out:
            if T.similarity(r["question"], c["question"]) >= sim:
                c["rows"].append(r); break
        else:
            out.append({"question": r["question"], "rows": [r]})
    for i, c in enumerate(out, 1):
        c["n"] = i; c["asked"] = len(c["rows"]); c["sessions"] = len({r["session"] for r in c["rows"]})
        c["prefix"] = next((r["prefix"] for r in c["rows"] if r["prefix"]), "")
        c["partial"] = next((r["partial_answer"] for r in reversed(c["rows"]) if r["partial_answer"]), "")
        c["base"] = c["rows"][0]["base"]
    return sorted(out, key=lambda c: (-c["asked"], c["rows"][0]["ts"]))

def file_cluster(c: dict, base_path: Path, base_cfg: dict, alias: str) -> str:
    repo = base_cfg["base"]["repo"]
    thr = base_cfg.get("thresholds", {}).get("dedupe_sim", 0.5)
    dup = T.find_duplicate(repo, c["question"], thr)
    if dup:
        res = T.bump_issue(repo, dup, c["question"], alias, f"queued {c['asked']}x across {c['sessions']} sessions")
    else:
        owner = T.codeowner(base_path, c["prefix"]) or base_cfg.get("people", {}).get("lead")
        others = "\n".join(f"- {r['ts'][:10]} {r['alias']}: {r['question'][:120]}" for r in c["rows"][1:])
        body = T.issue_body(c["question"], c["base"], c["prefix"], owner, f"queued locally; asked {c['asked']}x", c["partial"], alias, asked=c["asked"])
        if others:
            body = body.rstrip("\n") + "\n" + others + "\n"
        res = T.create_issue(repo, f"undocumented: {c['question'][:80]}", body, owner)
    _mark([_key(r) for r in c["rows"]], f"filed:{res}")
    return res

def drop_cluster(c: dict):
    _mark([_key(r) for r in c["rows"]], "dropped")
