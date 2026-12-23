# Contract: log row

One JSON object per line. Written only by the server, **kept on this machine**:
`~/.local/state/flock-mcp/log/<base>/<YYYY-MM-DD>.ndjson`. It never goes to a repo. The shared
signal is the `undocumented` issue, not the log.

```json
{"ts":"2026-11-27T14:03:11Z","alias":"carlopi","session":"a1b2","client":"claude-code/2.1",
 "tool":"search_memories","base":"ducklabs-code-knowledge-base","question":"httpfs 403 range refresh",
 "repo":"duckdb/duckdb-httpfs","hits":3,"top_score":0.81,"top_id":"k7qxm",
 "matched_issue":null,"partial_answer":null}
```

| field | type | notes |
|---|---|---|
| ts | RFC3339 UTC | |
| alias | string | resolved once at server start from `gh api user` or `KM_ALIAS` |
| session | string | MCP session id, short |
| client | string | `clientInfo.name/version` from initialize |
| tool | enum | search_memories, get_memory, log_miss, list_gaps, tools/list |
| base | string or null | null when searching all bases |
| question | string | redacted per profile patterns before writing |
| repo | string or null | filter argument if given |
| hits | int | |
| top_score | float or null | |
| top_id | string or null | memory id, survives renames |
| matched_issue | int or null | set by log_miss |
| partial_answer | string or null | set by log_miss, redacted |

Rules
- The row is written after redaction. Redaction patterns come from the profile plus base config.
- `flock-mcp log off|on` toggles logging for this machine. `flock-mcp log stats` (hit rate, misses, repeat
  questions, most-read ids) and `flock-mcp log sql "<query>"` analyse it locally with DuckDB.
- Whether anything aggregate ever leaves the machine is undecided; nothing does today.

## What leaves the machine
Only issues. Two paths, both explicit and attributed to the person:
- `log_miss`, called by the agent during a session.
- the **local weekly tick**: the server clusters this machine's low-score rows; a cluster asked
  `cluster_asks` times with no `log_miss` opens or bumps the issue itself (after dedupe), with the
  questions as the body. Cross-person demand shows up as "asked again" comments on the issue.

## Sync
The cache clone of the base is pulled every `refresh_minutes` and re-indexed when the sha moves.
There is no push. The Actions sweep works on issues only (escalation, digest, stale).
