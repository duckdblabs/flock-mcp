"""km replay: real questions from past Claude Code transcripts, replayed against the current index.

Step 1 extract user prompts (short, question- or task-shaped) from ~/.claude/projects/**;
step 2 search each; step 3 (optional) judge with `claude -p`; step 4 report.
Everything stays local except the optional judge call.
"""
import json, re, subprocess
from pathlib import Path
import duckdb
from .indexer import query as Q

PROJECTS = Path("~/.claude/projects").expanduser()
SQL = r"""
WITH raw AS (SELECT json FROM read_ndjson_objects(?, ignore_errors=true, maximum_object_size=20000000)),
msgs AS (
  SELECT json_extract_string(json, '$.sessionId') AS session, json_extract_string(json, '$.cwd') AS cwd,
         try_cast(json_extract_string(json, '$.timestamp') AS TIMESTAMPTZ) AS ts,
         json_extract(json, '$.message.content') AS content
  FROM raw WHERE json_extract_string(json, '$.message.role') = 'user' AND json_extract_string(json, '$.type') = 'user')
SELECT session, cwd, ts,
       CASE WHEN json_type(content) = 'VARCHAR' THEN json_extract_string(content, '$')
            ELSE (SELECT string_agg(json_extract_string(b, '$.text'), ' ') FROM unnest(from_json(content, '["JSON"]')) AS u(b)
                  WHERE json_extract_string(b, '$.type') = 'text') END AS text
FROM msgs
"""
QUESTIONISH = re.compile(r"\?|^(how|why|what|where|which|when|can|does|do|is|are|should|explain|tell me|find|check|look)\b", re.I)
NOISE = re.compile(r"^(ok|yes|no|y|n|go|do it|proceed|thanks|great|next\??|continue|sure)\W*$|<system-reminder>|<pasted_content|\[Request interrupted", re.I)

def extract(cwd_filter: str | None = None, min_len=12, max_len=300) -> list[dict]:
    con = duckdb.connect()
    rows = con.execute(SQL, [str(PROJECTS / "*" / "*.jsonl")]).fetchall()
    out, seen = [], set()
    for session, cwd, ts, text in rows:
        if not text:
            continue
        t = re.sub(r"\s+", " ", text).strip()
        if not (min_len <= len(t) <= max_len) or NOISE.search(t) or not QUESTIONISH.search(t):
            continue
        if cwd_filter and not (cwd or "").startswith(cwd_filter):
            continue
        key = t.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"session": (session or "")[:8], "cwd": cwd, "ts": str(ts)[:16], "q": t})
    return out

def replay(questions: list[dict], index_path: str, miss_score=2.5) -> list[dict]:
    con = Q.connect(index_path)
    for item in questions:
        hits = Q.search(con, item["q"], limit=3)
        item["hits"] = [{"id": h["sid"], "title": h["title"][:70], "heading": h["heading"][:60], "score": round(h["score"], 2),
                         "coverage": h["coverage"], "snippet": h["snippet"][:300]} for h in hits]
        item["is_miss"] = Q.is_miss(hits, miss_score)
    return questions

JUDGE_PROMPT = """You evaluate a team knowledge base. For each item, a developer's real question and the top search
hits (title, heading, snippet). Decide if the hits would have given a sensible answer.
Reply with ONLY a JSON list, one object per item, same order: {"i": <index>, "verdict": "answered"|"partial"|"no"|"not_kb", "why": "<8 words>"}.
"not_kb" = the question is not something a knowledge base of codebase notes could answer (chit-chat, a command to run, project management).

"""

def judge(items: list[dict], batch=12, model=None) -> list[dict]:
    for start in range(0, len(items), batch):
        chunk = items[start:start + batch]
        body = "\n".join(f"[{i}] Q: {it['q']}\n" + "\n".join(f"   hit{j+1} ({h['score']}, cov {h['coverage']}): {h['title']} / {h['heading']} :: {h['snippet'][:200]}" for j, h in enumerate(it["hits"])) or "   (no hits)" for i, it in enumerate(chunk))
        cmd = ["claude", "-p", "--output-format", "text"] + (["--model", model] if model else [])
        out = subprocess.run(cmd, input=JUDGE_PROMPT + body, capture_output=True, text=True, timeout=300).stdout
        m = re.search(r"\[.*\]", out, re.S)
        verdicts = json.loads(m.group(0)) if m else []
        for v in verdicts:
            if isinstance(v, dict) and isinstance(v.get("i"), int) and v["i"] < len(chunk):
                chunk[v["i"]]["verdict"] = v.get("verdict"); chunk[v["i"]]["why"] = v.get("why")
    return items

def report(items: list[dict]) -> dict:
    n = len(items)
    judged = [i for i in items if i.get("verdict")]
    rep = {"questions": n, "flagged_miss": sum(i["is_miss"] for i in items)}
    from collections import Counter
    attract = Counter(h["id"] for i in items for h in i["hits"][:1])
    rep["top1_attractors"] = attract.most_common(6)
    if judged:
        v = Counter(i["verdict"] for i in judged); rep["verdicts"] = dict(v)
        kb = [i for i in judged if i["verdict"] != "not_kb"]
        tp = sum(1 for i in kb if i["is_miss"] and i["verdict"] == "no")
        fn = sum(1 for i in kb if not i["is_miss"] and i["verdict"] == "no")
        fp = sum(1 for i in kb if i["is_miss"] and i["verdict"] in ("answered", "partial"))
        tn = sum(1 for i in kb if not i["is_miss"] and i["verdict"] in ("answered", "partial"))
        rep["miss_rule"] = {"true_miss": tp, "missed_miss(false hit)": fn, "false_miss": fp, "true_hit": tn,
                            "kb_questions": len(kb), "answer_rate": round((v.get("answered", 0) + 0.5 * v.get("partial", 0)) / max(len(kb), 1), 2)}
        rep["unanswered_sample"] = [i["q"][:90] for i in kb if i["verdict"] == "no"][:15]
    return rep
