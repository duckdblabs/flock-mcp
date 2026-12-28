# Contract: base repo layout and `config.toml`

A base is a git repo:

```
<base>/
  config.toml
  collection/<area>/<topic>.md
  index/                      built by CI, published as release artifact, not committed
  CODEOWNERS                  owner map for the engineering profile
  .github/ISSUE_TEMPLATE/undocumented.yml
  .github/workflows/index.yml     on push to collection/
  .github/workflows/sweep.yml     weekly
  .github/workflows/stale.yml     monthly
```

```toml
[base]
name       = "example-knowledge"
profile    = "engineering"             # file in flock-mcp/profiles/
description = "an example collection; not created yet"
visibility = "public"                  # private | public
repo       = "duckdblabs/example-knowledge"
index_url  = "release:latest/knowledge.duckdb"

[scope]
repos = ["duckdb/duckdb", "duckdb/duckdb-httpfs", "duckdb/duckdb-aws"]   # engineering profile

[thresholds]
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
alias = "example"
repo  = "duckdblabs/example-knowledge"
description = "an example collection; not created yet"      # local_description
[[collections]]
alias = "team-kb"
path  = "~/src/your-team-knowledge"
```

Optional hybrid search (`docs/design/2026-12-28-embeddings.md`): one model per server,
local files only, nothing downloaded at serve time; absent model or dependency = plain BM25.
`flock-mcp model fetch` installs the default model (bge-small-en-v1.5, pinned by sha256) under
`~/.cache/flock-mcp/models/`; `serve` does the same in the background when the onnx extra is installed
and no model is present (`auto_fetch = false` or `FLOCK_MCP_NO_FETCH=1` to forbid). Once there it is used
with NO `[embeddings]` table. The table is for another model or other knobs:

```toml
[embeddings]
backend   = "onnx"                                           # onnx | model2vec | none (default)
model_dir = "~/.cache/flock-mcp/models/bge-small-en-v1.5"    # tokenizer.json, config.json, *.onnx
method = "sweep" # sweep: best at w, best BM25, best cosine, then score order | score: w * lexical + (1-w) * cosine | rrf
weight = 0.7      # score: BM25 share in 0..1 (1 = pure BM25, 0 = pure cosine); rrf: cosine term weight
rrf_k  = 60
pool   = 20       # candidates from each list (BM25 top-pool, cosine top-pool over all sections)
```

`FLOCK_MCP_EMBED_DIR=<model_dir>` is the environment form (backend `onnx`, or `FLOCK_MCP_EMBED_BACKEND`);
`FLOCK_MCP_EMBED_METHOD`, `FLOCK_MCP_EMBED_WEIGHT`, `FLOCK_MCP_EMBED_POOL`, `FLOCK_MCP_EMBED_RRF_K` override the fusion knobs per
process. The active model and knobs show up in `explore_collections()` as `embed_model` and `fusion` `{method, weight, rrf_k, pool}`.
The index records `embed_model`; an index built with another model (or none) is rebuilt on load.

`[[bases]]` entries are still read (alias = the base's `name`). `[base].description` in the
collection's own config is what it says about itself; `collection/_overview.md` with `id: 00000`
is its front door (`flock-mcp init` writes both).
