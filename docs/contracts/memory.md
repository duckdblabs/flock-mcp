# Contract: memory file

One topic per file. Markdown with YAML frontmatter. Path is `memories/<area>/<facets...>/<topic>.md`.
`<area>` follows the profile's `areas` scheme (e.g. `git/duckdb/duckdb`); below it the tree is a
human taxonomy of any depth (`execution/`, later `execution/vector_size/`), independent of the
code layout. The directory is the only source of facets; there is no `subsystem:` field. Moving a
file deeper changes nothing else, because references use ids. `_overview.md` may sit at any level.

```markdown
---
id: k7qxm                           # stable, 5 chars lowercase Crockford base32, minted by `km id`
repo: duckdb/duckdb-httpfs          # or area key for non-code profiles
topic: range-request-refresh        # equals the filename stem
kind: gotcha                        # one of profile.kinds; `overview` is reserved for _overview.md
owner: "@alice"                     # GitHub handle or team; sweep assigns issues to it
last_verified: 2026-11-20           # date, or CI run timestamp when examples are executable
sources:                            # typed, required for public bases
  - issue:duckdb/duckdb#42
  - session:2026-09-14
  - docs:https://duckdb.org/docs/...
  - test:test/sql/copy/csv/foo.test
versions: [">=1.2"]                 # optional, SQL profile
links: [[8f2nq]]                    # optional, other memories by id
aliases: []                         # ids this file absorbed (split, merge, rename)
---
# Title a newcomer can read

One paragraph of context. Then the recipe, imperative. 5 to 60 lines.
```

Rules
- `id` is required. One namespace for file and section ids; see `ids.md` for format, section
  syntax `## Title {#n8vzq}`, moves, aliases, retirement.
- A file is ONE topic. `##` sections are parts of that topic. If a section could carry its own title
  and be asked about alone, it is a topic and gets its own file.
- `_overview.md` per area (`kind: overview`) is the only multi-topic file: 20 to 40 lines, links only,
  no lessons. It is boot context, not a search hit.
- Everything external cites the id, not the path: agent answers `[k7qxm]`, issues `memory: k7qxm`,
  log rows `top_id`, cross-links `[[k7qxm]]`.
- `repo`, `topic`, `kind`, `owner`, `last_verified` are required. `sources` required when `base.visibility = public`.
- `kind` must be in the profile's list. Indexer rejects otherwise.
- Sections split on `##` headings for indexing. A file with no `##` is one chunk.
- A memory may link to a memory in another base only if that base is at least as visible.

Readers: indexer (all), server (returns frontmatter with hits), sweep (`owner`, `last_verified`).
Writers: humans via PR. Capture plugins write drafts to `inbox/`, never here.
