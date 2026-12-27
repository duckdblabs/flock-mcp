# Contract: base repo layout and `config.toml`

A base is a git repo:

```
<base>/
  config.toml
  knowledge/<area>/<topic>.md
  index/                      built by CI, published as release artifact, not committed
  CODEOWNERS                  owner map for the engineering profile
  .github/ISSUE_TEMPLATE/undocumented.yml
  .github/workflows/index.yml     on push to knowledge/
  .github/workflows/sweep.yml     weekly
  .github/workflows/stale.yml     monthly
```

```toml
[base]
name       = "ducklabs-code-knowledge-base"
profile    = "engineering"             # file in flock-mcp/profiles/
description = "how to build, test and extend DuckDB and its extensions"
visibility = "private"                 # private | public
repo       = "duckdblabs/ducklabs-code-knowledge-base"
index_url  = "release:latest/knowledge.duckdb"

[scope]
repos = ["duckdb/duckdb", "duckdb/duckdb-httpfs", "duckdb/duckdb-aws"]   # engineering profile

[thresholds]
miss_score      = 3.0      # BM25 floor; below is a miss (judged replay 2026-11-27)
min_coverage    = 0.5      # top hit must contain this share of the question's content terms
dedupe_sim      = 0.5      # token overlap with an open issue to count as the same question
cluster_people  = 2        # weekly: distinct askers to open an issue
cluster_asks    = 3        # weekly: asks by one person to open an issue
escalate_asked  = 5
escalate_days   = 14

[people]
lead    = "@carlopi"
owners  = "CODEOWNERS"     # or inline table for non-code profiles

[gaps]
# mode = "live" | "queue"   default: queue for a local checkout, live for owner/repo or URL

[digest]
slack_webhook_secret = "SLACK_WEBHOOK"
day = "monday"


[redact]
patterns = ["(?i)customer[- ]\\w+", "T\\d{9,}", "arn:aws:[^ ]+"]
```

The server's own config binds collections to aliases (`tools.md`):

```toml
# ~/.config/flock-mcp/config.toml  (full template: config.example.toml in flock-mcp)
[[collections]]
alias = "kb"
repo  = "duckdblabs/ducklabs-code-knowledge-base"
description = "how to build, test and extend DuckDB"      # local_description
[[collections]]
alias = "sql"
path  = "~/src/duckdb-sql-knowledge"
```

`[[bases]]` entries are still read (alias = the base's `name`). `[base].description` in the
collection's own config is what it says about itself; `knowledge/_overview.md` with `id: 00000`
is its front door (`flock-mcp init` writes both).
