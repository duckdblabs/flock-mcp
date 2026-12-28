# Contract: log row

One JSON object per line. Written only by the server, **kept on this machine**:
`~/.local/state/flock-mcp/log/<base>/<YYYY-MM-DD>.ndjson`. It never goes to a repo. The shared
signal is the `undocumented` issue, not the log.

```json
{"ts":"2026-11-27T14:03:11Z","alias":"carlopi","session":"a1b2","client":"claude-code/2.1",
 "tool":"search","base":"example-knowledge","question":"httpfs 403 range refresh",
 "repo":"duckdb/duckdb-httpfs","hits":3,"top_score":0.81,"top_id":"k7qxm",
 "matched_issue":null,"partial_answer":null}
```

| field | type | notes |
|---|---|---|
| id | string | 5-char id of the row; `log/<id>` is its ref |
| ts | RFC3339 UTC | |
| alias | string | resolved once at server start from `gh api user` or `KM_ALIAS` |
| session | string | MCP session id, short |
| client | string | `clientInfo.name/version` from initialize |
| tool | enum | search, explore, report (rows written before 2026-12-28 may say search_memories or log_miss) |
| base | string or null | null when searching all bases |
| question | string | redacted per profile patterns before writing |
| repo | string or null | filter argument if given |
| hits | int | |
| top_score | float or null | |
| top_id | string or null | memory id, survives renames |
| matched_issue | int or null | set by report; "failed" when spooled |
| partial_answer | string or null | set by report, redacted |

Rules
- The row is written after redaction. Redaction patterns come from the profile plus base config.
- `flock-mcp log off|on` toggles logging for this machine. `flock-mcp log stats` (hit rate, misses, repeat
  questions, most-read ids) and `flock-mcp log sql "<query>"` analyse it locally with DuckDB.
- The log is a `push` collection (`tools.md`): rows are its items, redacted on append, pushed to its `source`
  by `sync` or the background flush. No `source` means local only. A public source may not receive log rows.

## What leaves the machine
Only issues. Two paths, both explicit and attributed to the person:
- `report`, called by the agent during a session.
- the **local weekly tick**: the server clusters this machine's low-score rows; a cluster asked
  `cluster_asks` times with no `report` opens or bumps the issue itself (after dedupe), with the
  questions as the body. Cross-person demand shows up as "asked again" comments on the issue.

## Sync
The cache clone of the base is pulled every `refresh_minutes` and re-indexed when the sha moves.
There is no push. The Actions sweep works on issues only (escalation, digest, stale).
