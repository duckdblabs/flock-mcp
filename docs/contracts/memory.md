# Contract: memory file

One topic per file. Markdown with YAML frontmatter. **The path is the scope.** The tree under
`collection/` is a human taxonomy of any depth, and a memory applies to everything below its
directory:

```
collection/git/convention.md                       every git repo we touch
collection/git/duckdb/convention.md                every repo in the duckdb org
collection/git/duckdb/duckdb/_overview.md          one repo
collection/git/duckdb/duckdb/execution/...         a subsystem
collection/git/duckdb/duckdb/execution/vector_size/...   deeper, when it earns it
collection/generic/...                             not tied to code at all
```

Nothing in the frontmatter repeats the path. There is no required `repo:` or `subsystem:`; the
profile's `areas` string is only a hint for mapping a checkout (`git remote get-url origin`) to a
starting prefix. Moving a file up, down or sideways changes nothing else, because every
reference is an id. `_overview.md` may sit at any level; the overviews along a path are the boot
context for an agent working in that scope.

```markdown
---
id: k7qxm                           # stable, 5 chars lowercase Crockford base32, minted by `km id`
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
- `topic`, `kind`, `owner`, `last_verified` are required. `topic` equals the filename stem. `sources` required when `base.visibility = public`.
- `kind` must be in the profile's list. Indexer rejects otherwise.
- Sections split on `##` headings for indexing. A file with no `##` is one chunk.
- A memory may link to a memory in another base only if that base is at least as visible.

Readers: indexer (all), server (returns frontmatter with hits), sweep (`owner`, `last_verified`).
Writers: humans via PR. Capture plugins and `km split` work on a branch and open a PR; there is no inbox directory.
