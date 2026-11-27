# Contract: log row

One JSON object per line. Written only by the server. Read only by the sweep.
File: `<log_repo>/log/<alias>/<YYYY-MM-DD>.ndjson`. Per-alias files never conflict.

```json
{"ts":"2026-11-27T14:03:11Z","alias":"carlopi","session":"a1b2","client":"claude-code/2.1",
 "tool":"search_memories","base":"ducklabs-code-knowledge","question":"httpfs 403 range refresh",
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
- Rows for a public base still go to the private `log_repo`.
- `flock-mcp log --off` disables logging for this machine.

## Sync (docs/contracts/scope.md has the read side)
The server's cache clone of the base is the channel. A background thread ticks while the server runs:
- **pull**, every `refresh_minutes` (default 60): `git pull --ff-only` the base; rebuild the index
  if the knowledge sha changed.
- **push**, once a day and at shutdown: commit the local rows to `log/<alias>/<YYYY-MM-DD>.ndjson`
  on branch `log/<alias>` of `log_repo` and push that branch. Never `main`; never a PR. Per-alias
  branches cannot conflict. The weekly sweep reads all `log/*` branches.
- A machine that was off catches up at the next server start (first tick runs immediately).
- `flock-mcp sync` does one pull+push tick for people who prefer cron or launchd.
- `log_repo` must be private. When it differs from the base repo, the server keeps a second cache
  clone for it.
