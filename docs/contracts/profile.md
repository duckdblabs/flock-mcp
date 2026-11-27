# Contract: domain profile

A profile makes the tool fit a domain without code changes. Two shipped: `engineering`, `sql`.
If adding a profile requires editing `src/`, the boundary is wrong.

```toml
[profile]
name     = "engineering"
areas    = "git/{owner}/{repo}"         # HINT only: how a checkout maps to a starting prefix; the tree is free
kinds    = ["convention", "gotcha", "build-env", "testing", "architecture", "invariant"]
fallback = ["code", "ci-logs"]          # where an agent looks before log_miss; used in skill text
capture  = ["claude-transcripts"]       # capture plugins enabled
tracker  = "github"                     # tracker adapter
owners   = "CODEOWNERS"                 # owner map source
boot     = ["convention"]               # kinds injected as boot context (MCP resource)
skill    = "skill/engineering/SKILL.md"
```
