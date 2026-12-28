# Contract: MCP tool surface (v2, settled 2026-12-27)

One server serves many **collections**. A collection is a named, versioned set of addressable
items with an owner and a tracker: a knowledge base, a backlog, an issue mirror, each under a
profile. The agent-facing name of a collection is its **alias**, bound at startup by whoever
launches the server (`--collection alias=source` or the config file); `add` extends the set for
one session only.

## The one reference form

`<collection>/<id>` is the only machine-facing reference. It comes out of `search` and `explore`,
and goes back into `explore` and `report`. Every `[[id]]` in returned text is rewritten to it.
Bare ids `[k7qxm]` are for prose only and never cross the tool boundary.

`00000` is reserved: it names the root node of a collection. `explore("kb")` is short for
`explore("kb/00000")`. `km id` never mints it; `km ids check` rejects it anywhere but
`collection/_overview.md`.

## Tools

```
search(collection, query, kind?, limit=8, offset=0)
report(target, question, where_looked?, partial_answer?)
explore(target)
explore_collections()
sync(collection?)
add(collection, source, description?)
```

### search
One collection per call; a question spanning two collections is two calls (different owners,
different trackers). Returns
`hits[ref, title, heading, snippet, score, coverage, kind, owner, last_verified]`,
`index` (the collection's commit), `offset`, `limit`, `total`,
`next_offset` (null when exhausted). `limit` is capped at 50.

Ordering is total: `score DESC, path, position`, so pages are stable while the index is. Paging
is **best effort**: the index may be rebuilt in the background between two pages, and the server
does not error on that. An agent that cares compares `index` across pages and restarts; most
will not care.

There is no hit-or-miss verdict (dropped 2026-12-28: BM25 scores grow with query length, so a
fixed floor called a third of real searches misses, many of them wrong). `score` and `coverage`
are hints; the agent judges the hits and calls `report` when they did not answer.

**Embedding rerank (spike, `docs/design/2026-12-28-embeddings.md`; optional).** When the server
has a local embedding model and the index was built with the same one, the first `pool` (default
20) BM25 candidates are reordered by reciprocal rank fusion of the BM25 rank and the cosine rank;
candidates past the pool keep BM25 order. The lexical candidate set is the source of truth: the
reranker never adds or removes a hit and `total` is unchanged. Hits then also carry `similarity`
(cosine) and, inside the pool, `fused`; `score` stays BM25. The ordering is still total:
`fused DESC, path, position` within the pool, then `score DESC, path, position`. Embeddings are
bit-stable on one machine but not across machines, so a reranker may flip near-ties and nothing
may depend on the order being identical across machines. Without a model, or with a model that
differs from the index's, search is plain BM25, exactly as above.

### report
`target = <collection>` is a gap with no anchor (goes to the collection lead).
`target = <collection>/<id>` anchors the report: the id's scope is the issue's `area:` and
drives the CODEOWNERS lookup. Point at the nearest hit, or the area's `_overview.md`, for an
area gap; point at the memory itself for a correction (stale, wrong). Gap vs correction is the
server's reading of the question, not the target's shape. Dedupe, queue/live modes and the
one-new-issue-per-collection-per-session rule are unchanged (`issue.md`). There is no
guess-the-collection routing any more, so the "never route into a public base by guesswork"
rule is satisfied by construction.

### explore
`<collection>/<id>` → the file (full markdown, its sections listed as refs) or the section.
`<collection>` / `<collection>/00000` → the root node: the collection record (source,
description, local_description, visibility, index, synced) plus a curated handful of entry
refs. The entry refs are the body of `collection/_overview.md` with `id: 00000` when the
collection has one; otherwise the server synthesises the node from `[base] description` and
says "use search". It is NOT a table of contents and never enumerates the tree. Navigation
below the root is `[[id]]` links inside overviews, i.e. curation in the memories, not in the tool.

There is no path or prefix addressing. Directories are a repo convention for humans and git;
the interface knows ids.

### explore_collections
The list: `[{alias, source, description, local_description, visibility, index, synced}]`; with an embedding model loaded each record also carries `embed_model` and `fusion` `{weight, rrf_k, pool}` (null otherwise).
`description` is what the collection says about itself (`config.toml`), `local_description`
what this server's config or `add` said about it. No per-collection filter: `explore(alias)`
is the per-collection view and carries the same record.

### sync
Pull (if remote) and rebuild the index when the commit moved. Returns commit before/after and
the refs added or changed, which is the "what is new since I last looked" answer. `sync` is
"now"; the background thread does the same every `refresh_minutes` without being asked, so an
8 h worker learns that a fix landed. The cost is best-effort paging (see `search`), accepted.

### add
`source` is a path, `owner/repo` or git URL, classified like `--collection`. Session-scoped:
nothing is written to the config file. Refuses an alias in use; returns the existing alias when
the source is already loaded. Returns the collection record.

## Direction: collections pull, push, or both
A collection has a `direction`, set by its profile:

- `pull` — remote is the source of truth, local is a cache. `sync` pulls and rebuilds now; the
  background thread does the same every `refresh_minutes`.
- `push` — local is the source of truth, remote is the sink. `sync` pushes pending items; the
  background thread flushes every `push_minutes` and at shutdown, and feeds `pending`. A failed
  flush leaves items in place; no tool call blocks on the network or loses an item.
- `both` — the common case for a knowledge base: pull memories, push reports.

Consequences:
- A **report is a push item of the target's own collection**. `report("kb/k7qxm", …)` appends to
  `kb`'s pending items; `kb`'s push adapter (profile `tracker = "github"`, issues in `[base].repo`)
  files it. Today's gaps queue IS those pending items; queue mode vs live mode becomes "flush on
  append or on the timer". Dedupe is a search over that collection's open reports, not a
  special code path. There is no separate `reports` collection: a report detached from the
  collection it is about has no tracker.
- The **log** is the one genuinely separate push collection: one per machine, spanning all
  collections, rows as ndjson items. `search("log", …)` answers "what did I ask about this
  before". Its push destination is its `source`; no `source` means local only, as today. This
  amends `log-row.md`.
- `explore_collections()` shows `direction`, `index`, `pending`. The launcher binds the log like
  any other collection; `add` can add one.
- Items are redacted on **append**, not on push. A push target that is public may not receive
  log rows.

## Startup
The launcher binds the standing set and its aliases: the agent cannot `add` what it does not
know exists, `add` does not survive a restart, and role text that says "search `kb`" is a
contract with the launcher, not with the agent. The handshake `instructions` list the bound
aliases with descriptions. A code repo may check in its own `.mcp.json` pointing at its
collection so a fresh checkout is wired without a launcher.

```
flock-mcp --collection example=duckdblabs/example-knowledge \
          --collection backlog=~/src/your-team-backlog
```

`flock-mcp discover <org> [--write]` lists the collection-shaped repos (root `config.toml` with
`[base]`) the current `gh` login can read in an org and prints or appends the config entries, so a
person's config matches their permissions. `flock-mcp init <path>` scaffolds a new collection:
`config.toml`, `CODEOWNERS`, the root `_overview.md` with id `00000`, the index workflow, a
`.mcp.json` serving the checkout.

Config file form adds `description`:

```toml
[[collections]]
alias = "example"
repo  = "duckdblabs/example-knowledge"
description = "an example collection; not created yet"
```

## Migration
`search_memories`, `get_memory`, `log_miss`, `list_gaps` stay for one release as deprecated
shims that log a `deprecated` row. `list_gaps` has no v2 successor: `report` dedupes
server-side, humans have `km gaps` and the tracker. The `knowledge://boot` and
`knowledge://bases` resources are removed (nothing reads resources); their content is
`explore(alias)` and `explore_collections()`. `--base` is accepted as `--collection` with the
alias defaulting to `[base].name`.

## Access: the repo's permissions are the only ones
Splitting a team's knowledge across several collections is how access is scoped: each
collection is a repo, GitHub's permissions on that repo decide who reads and who files, and the
server runs with the user's own `gh` login. flock-mcp adds no permission layer of its own.
Different people therefore see different subsets, and each person's launcher config lists the
collections they can read. A clone that fails is a failure: the server does not start, `add`
returns the error. There is no "unavailable" state and no shared list that degrades per user.
The same split lets a public collection and a private one sit side by side in one server with
different owners and trackers.

## Why these choices (short)
- Direction on collections: one `sync`, one `add`, one list; the gaps queue is just pending push
  items, and "what did I ask before" falls out of `search` over the log.
- Explicit collection everywhere: kills min-over-bases thresholds, cross-base merge tiebreaks,
  one `index` per result, and the routing guess in `log_miss`.
- `collection` over `base`/`kb`/`space`/`world`/`plane`: the parameter name is the only
  documentation an agent reliably reads; it must be dull and unambiguous, and generic enough
  for a backlog or an issue mirror. `base` reads as merge base; `repo` and `source` are taken.
- No TOC, no paths: a 300-file listing per call is cost without curation; overviews with ids
  are curation.
