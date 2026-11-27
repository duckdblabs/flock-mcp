# Contract: log row

One JSON object per line. Written only by the server. Read only by the sweep.
File: `<log_repo>/log/<alias>/<YYYY-MM-DD>.ndjson`. Per-alias files never conflict.

```json
{"ts":"2026-11-27T14:03:11Z","alias":"carlopi","session":"a1b2","client":"claude-code/2.1",
 "tool":"search_memories","base":"ducklabs-code-knowledge","question":"httpfs 403 range refresh",
 "repo":"duckdb/duckdb-httpfs","hits":3,"top_score":0.81,"top_path":"git/duckdb/duckdb-httpfs/range-request-refresh.md",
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
| top_path | string or null | |
| matched_issue | int or null | set by log_miss |
| partial_answer | string or null | set by log_miss, redacted |

Rules
- The row is written after redaction. Redaction patterns come from the profile plus base config.
- Rows for a public base still go to the private `log_repo`.
- The server appends locally; a daily push commits the file to `log_repo`. `tk log --off` disables.
