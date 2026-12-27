# Contract: `undocumented` issue

Lives in the base repo's issue tracker. Opened by `report` (v1: `log_miss`) or by the sweep. Closed only by
a PR with `Closes #N` (same repo) or a PR URL recorded in the `closed-by:` line (another repo,
e.g. duckdb-web).

## When a miss becomes an issue
A search below `miss_score` is a log row, nothing else. `report` is the explicit call, once per topic
per session. What it does depends on the base's **gaps mode**:
- `live` (default when the base was loaded as `owner/repo` or a URL): dedupe against open issues, then
  bump or open, one new issue per base per session.
- `queue` (default when the base is a local checkout): the row is kept locally; `flock-mcp gaps` lists the
  queue clustered by similarity, `flock-mcp gaps file N` files chosen clusters (deduped), `drop N` discards.
`[gaps] mode = "live" | "queue"` in the base's `config.toml` overrides the default. The weekly local tick
treats repeated misses (≥ `cluster_asks`) like queued `report` rows.

Labels: `undocumented` always. `needs-expert` until a PR exists, then `drafted`.

Body, machine-readable lines first:

```
asked: 3
asked-public: 0
base: ducklabs-code-knowledge-base
area: git/duckdb/duckdb-httpfs
owner: @alice
first-seen: 2026-11-20
closed-by:
memory:                 # id of the memory that answered, set when closed

## Question
How does httpfs refresh a range request after a 403?

## Where the agent looked
memories: 2 hits, top score 0.41 (git/duckdb/duckdb-httpfs/convention.md)
code: src/httpfs.cpp HTTPFileHandle::Read, no comment on retry

## Partial answer
<the agent's best attempt, redacted>

## Asked again
- 2026-11-22 carlopi: "403 on presigned url retry httpfs"
- 2026-11-25 bob: "httpfs refresh credentials mid-read"
```

Rules
- `asked` is incremented by `report` on dedupe match and by the local weekly tick for clusters that match.
- `asked-public` is set by the public-demand capture plugin (duplicates, upvotes) for public bases.
- Assignee is `owner` from the nearest memory's frontmatter, else the owner map, else unassigned.
- Dedupe: embedding similarity against open `undocumented` issues in the base, threshold from config.
- Rate limit: one new issue per session per base. Further misses comment.
- Escalation (sweep): mention `config.lead` when `asked >= 5` and no PR after 14 days, when owner is
  not in the owner map, or when the matching cluster reappears after `closed-by` was set.
