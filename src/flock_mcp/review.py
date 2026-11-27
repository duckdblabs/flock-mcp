"""km review: join Claude Code transcripts with knowledge tool calls to see whether responses were used.

Reads ~/.claude/projects/**/*.jsonl (read-only), finds tool_use blocks of the knowledge MCP server,
their tool_result, and what the assistant did next in the same session: open a returned id
(get_memory), cite an id in prose, search again (reformulate), or escalate (log_miss).
"""
import json, re
from pathlib import Path
import duckdb

PROJECTS = Path("~/.claude/projects").expanduser()
ID_RE = re.compile(r"\[([0-9a-hjkmnp-tv-z]{5})\]")

SQL = r"""
WITH raw AS (
  SELECT json, filename FROM read_ndjson_objects(?, ignore_errors=true, maximum_object_size=20000000, filename=true)
), msgs AS (
  SELECT json_extract_string(json, '$.sessionId') AS session,
         try_cast(json_extract_string(json, '$.timestamp') AS TIMESTAMPTZ) AS ts,
         json_extract_string(json, '$.message.role') AS role,
         json_extract(json, '$.message.content') AS content, filename
  FROM raw WHERE json_extract(json, '$.message') IS NOT NULL
), blocks AS (
  SELECT session, ts, role, filename, b
  FROM msgs, unnest(CASE WHEN json_type(content) = 'ARRAY' THEN from_json(content, '["JSON"]') ELSE [] END) AS u(b)
)
SELECT session, ts, role, filename,
       json_extract_string(b, '$.type') AS type, json_extract_string(b, '$.name') AS tool,
       json_extract_string(b, '$.id') AS tool_use_id, json_extract_string(b, '$.tool_use_id') AS result_for,
       json_extract(b, '$.input') AS input,
       CASE WHEN json_extract_string(b, '$.type') = 'text' THEN json_extract_string(b, '$.text')
            WHEN json_extract_string(b, '$.type') = 'tool_result' THEN left(CAST(json_extract(b, '$.content') AS VARCHAR), 20000) END AS text
FROM blocks
WHERE json_extract_string(b, '$.type') IN ('text', 'tool_use', 'tool_result')
ORDER BY session, ts
"""

def load_blocks(prefix: str, pattern: str | None = None):
    con = duckdb.connect()
    rows = con.execute(SQL, [pattern or str(PROJECTS / "*" / "*.jsonl")]).fetchall()
    cols = ["session", "ts", "role", "filename", "type", "tool", "tool_use_id", "result_for", "input", "text"]
    blocks = [dict(zip(cols, r)) for r in rows]
    # keep only sessions that used the server at all
    used = {b["session"] for b in blocks if b["type"] == "tool_use" and (b["tool"] or "").startswith(prefix)}
    return [b for b in blocks if b["session"] in used]

def review(prefix="mcp__knowledge__", pattern=None):
    blocks = load_blocks(prefix, pattern)
    by_session = {}
    for b in blocks:
        by_session.setdefault(b["session"], []).append(b)
    events = []
    for sess, bs in by_session.items():
        results = {b["result_for"]: b for b in bs if b["type"] == "tool_result"}
        for i, b in enumerate(bs):
            if b["type"] != "tool_use" or not (b["tool"] or "").startswith(prefix):
                continue
            name = b["tool"][len(prefix):]
            inp = json.loads(b["input"]) if isinstance(b["input"], str) else (b["input"] or {})
            res = results.get(b["tool_use_id"])
            returned_ids = []
            if res and res["text"]:
                try:
                    payload = json.loads(res["text"]) if res["text"].lstrip().startswith(("{", "[")) else None
                    if isinstance(payload, list):
                        payload = json.loads(payload[0].get("text", "{}")) if payload and isinstance(payload[0], dict) else None
                    if isinstance(payload, dict):
                        payload = payload.get("result", payload)
                        returned_ids = [h.get("cite") for h in payload.get("hits", []) if h.get("cite")]
                except Exception:
                    pass
            after = bs[i + 1:]
            cited = sorted({m for a in after if a["type"] == "text" and a["role"] == "assistant" and a["text"]
                            for m in ID_RE.findall(a["text"])} & set(returned_ids)) if returned_ids else []
            opened = sorted({(json.loads(a["input"]) if isinstance(a["input"], str) else a["input"] or {}).get("id_or_path")
                             for a in after if a["type"] == "tool_use" and a["tool"] == prefix + "get_memory"} & set(returned_ids)) if returned_ids else []
            reformulated = any(a["type"] == "tool_use" and a["tool"] == prefix + "search_memories" for a in after[:6])
            escalated = any(a["type"] == "tool_use" and a["tool"] == prefix + "log_miss" for a in after)
            events.append({"session": sess[:8], "ts": str(b["ts"])[:16], "tool": name,
                           "question": (inp.get("query") or inp.get("question") or inp.get("id_or_path") or "")[:70],
                           "returned": len(returned_ids), "opened": len(opened), "cited": len(cited),
                           "reformulated": reformulated, "escalated": escalated})
    return events

def summary(events):
    s = [e for e in events if e["tool"] == "search_memories"]
    if not s:
        return {"searches": 0, "sessions": len({e["session"] for e in events}), "calls": len(events)}
    n = len(s)
    return {"sessions": len({e["session"] for e in events}), "searches": n,
            "opened_rate": round(sum(e["opened"] > 0 for e in s) / n, 2),
            "cited_rate": round(sum(e["cited"] > 0 for e in s) / n, 2),
            "reformulated_rate": round(sum(e["reformulated"] for e in s) / n, 2),
            "escalated_rate": round(sum(e["escalated"] for e in s) / n, 2),
            "other_calls": len(events) - n}
