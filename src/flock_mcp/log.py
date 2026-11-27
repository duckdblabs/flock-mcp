"""Question log: local NDJSON per base per day, redacted; local analysis with DuckDB. Never leaves the machine.

  ~/.local/state/flock-mcp/log/<base>/<YYYY-MM-DD>.ndjson      (docs/contracts/log-row.md)
"""
import datetime as dt, json, os, re
from pathlib import Path
import duckdb

LOCAL_DIR = Path(os.environ.get("FLOCK_MCP_LOG_DIR", "~/.local/state/flock-mcp/log")).expanduser()
OFF_FLAG = LOCAL_DIR / ".off"
DEFAULT_REDACT = [r"AKIA[0-9A-Z]{16}", r"gh[pousr]_[A-Za-z0-9]{30,}", r"(?i)bearer [a-z0-9._-]{16,}",
                  r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", r"arn:aws:[^\s]+"]

def enabled() -> bool:
    return not OFF_FLAG.exists()

def set_enabled(on: bool):
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    OFF_FLAG.unlink(missing_ok=True) if on else OFF_FLAG.touch()

def redact(text: str | None, patterns=()) -> str | None:
    if text is None:
        return None
    for pat in list(DEFAULT_REDACT) + list(patterns):
        text = re.sub(pat, "[redacted]", text)
    return text

def write_row(base: str, row: dict, patterns=()):
    """row: alias, session, client, tool, question, prefix, hits, top_score, top_id, matched_issue, partial_answer."""
    if not enabled():
        return
    now = dt.datetime.now(dt.timezone.utc)
    full = {"ts": now.isoformat(timespec="seconds"), "base": base, **row}
    for k in ("question", "partial_answer"):
        full[k] = redact(full.get(k), patterns)
    d = LOCAL_DIR / base
    d.mkdir(parents=True, exist_ok=True)
    with (d / f"{now:%Y-%m-%d}.ndjson").open("a") as f:
        f.write(json.dumps(full, ensure_ascii=False) + "\n")

def _glob(base: str | None) -> str:
    return str(LOCAL_DIR / (base or "*") / "*.ndjson")

def connect(base: str | None = None):
    con = duckdb.connect()
    import glob
    if not glob.glob(_glob(base)):
        con.execute("""CREATE VIEW log AS SELECT NULL::TIMESTAMPTZ ts, NULL::VARCHAR base, NULL::VARCHAR alias,
            NULL::VARCHAR session, NULL::VARCHAR client, NULL::VARCHAR tool, NULL::VARCHAR question,
            NULL::VARCHAR prefix, NULL::INTEGER hits, NULL::DOUBLE top_score, NULL::VARCHAR top_id,
            NULL::INTEGER matched_issue, NULL::VARCHAR partial_answer WHERE false""")
        return con
    con.execute(f"""CREATE VIEW log AS
        SELECT * FROM read_ndjson('{_glob(base)}', union_by_name=true, ignore_errors=true,
            columns={{ts:'TIMESTAMPTZ', base:'VARCHAR', alias:'VARCHAR', session:'VARCHAR', client:'VARCHAR',
                     tool:'VARCHAR', question:'VARCHAR', prefix:'VARCHAR', hits:'INTEGER', top_score:'DOUBLE',
                     top_id:'VARCHAR', matched_issue:'INTEGER', partial_answer:'VARCHAR'}})""")
    return con

def stats(base: str | None = None, days=30, miss_score=2.5) -> dict:
    con = connect(base)
    one = lambda q, *p: con.execute(q, p).fetchone()
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    n, = one("SELECT count(*) FROM log WHERE tool='search_memories' AND ts >= ?", since)
    if not n:
        return {"searches": 0}
    miss, = one("SELECT count(*) FROM log WHERE tool='search_memories' AND ts >= ? AND coalesce(top_score,0) < ?", since, miss_score)
    logged, = one("SELECT count(*) FROM log WHERE tool='log_miss' AND ts >= ?", since)
    sessions, = one("SELECT count(DISTINCT session) FROM log WHERE ts >= ?", since)
    top = con.execute("""SELECT top_id, count(*) c FROM log WHERE tool='search_memories' AND ts >= ? AND top_id IS NOT NULL
                         GROUP BY 1 ORDER BY c DESC LIMIT 5""", [since]).fetchall()
    misses = con.execute("""SELECT question, count(*) c FROM log WHERE tool='search_memories' AND ts >= ?
                            AND coalesce(top_score,0) < ? GROUP BY 1 ORDER BY c DESC, 1 LIMIT 10""", [since, miss_score]).fetchall()
    return {"days": days, "searches": n, "sessions": sessions, "misses": miss, "miss_rate": round(miss / n, 3),
            "log_miss_calls": logged, "top_memories": top, "repeat_misses": misses}

def sql(query: str, base: str | None = None):
    con = connect(base)
    cur = con.execute(query)
    return [d[0] for d in cur.description], cur.fetchall()
