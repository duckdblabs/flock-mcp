# Contract: base repo layout and `config.toml`

A base is a git repo:

```
<base>/
  config.toml
  knowledge/<area>/<topic>.md
  inbox/                      capture drafts awaiting review
  index/                      built by CI, published as release artifact, not committed
  CODEOWNERS                  owner map for the engineering profile
  .github/ISSUE_TEMPLATE/undocumented.yml
  .github/workflows/index.yml     on push to knowledge/
  .github/workflows/sweep.yml     weekly
  .github/workflows/stale.yml     monthly
  log/                        only if this repo is also its own log_repo
```

```toml
[base]
name       = "ducklabs-code-knowledge"
profile    = "engineering"             # file in flock-mcp/profiles/
visibility = "private"                 # private | public
repo       = "duckdblabs/ducklabs-code-knowledge"
log_repo   = "duckdblabs/ducklabs-code-knowledge"   # must be private; public bases point elsewhere
index_url  = "release:latest/knowledge.duckdb"

[scope]
repos = ["duckdb/duckdb", "duckdb/duckdb-httpfs", "duckdb/duckdb-aws"]   # engineering profile

[thresholds]
miss_score      = 0.55     # below this, search counts as a miss
dedupe_sim      = 0.85     # issue dedupe
cluster_people  = 2        # weekly: distinct askers to open an issue
cluster_asks    = 3        # weekly: asks by one person to open an issue
escalate_asked  = 5
escalate_days   = 14

[people]
lead    = "@carlopi"
owners  = "CODEOWNERS"     # or inline table for non-code profiles

[digest]
slack_webhook_secret = "SLACK_WEBHOOK"
day = "monday"

[redact]
patterns = ["(?i)customer[- ]\\w+", "T\\d{9,}", "arn:aws:[^ ]+"]
```

The server's own config lists bases:

```toml
# ~/.config/flock-mcp/config.toml  (full template: config.example.toml in flock-mcp)
[[bases]]
path = "~/src/ducklabs-code-knowledge"
[[bases]]
path = "~/src/duckdb-sql-knowledge"
```
