# Contract: memory file

One topic per file. Markdown with YAML frontmatter. Path is `memories/<area>/<topic>.md`
where `<area>` follows the profile's `areas` scheme, e.g. `git/duckdb/duckdb-httpfs`.

```markdown
---
repo: duckdb/duckdb-httpfs          # or area key for non-code profiles
topic: range-request-refresh        # equals the filename stem
kind: gotcha                        # one of profile.kinds
owner: "@alice"                     # GitHub handle or team; sweep assigns issues to it
last_verified: 2026-11-20           # date, or CI run timestamp when examples are executable
sources:                            # typed, required for public bases
  - issue:duckdb/duckdb#42
  - session:2026-09-14
  - docs:https://duckdb.org/docs/...
  - test:test/sql/copy/csv/foo.test
versions: [">=1.2"]                 # optional, SQL profile
links: [git/duckdb/duckdb/external-file-cache]   # optional, other memories
---
# Title a newcomer can read

One paragraph of context. Then the recipe, imperative. 5 to 60 lines.
```

Rules
- `repo`, `topic`, `kind`, `owner`, `last_verified` are required. `sources` required when `base.visibility = public`.
- `kind` must be in the profile's list. Indexer rejects otherwise.
- Sections split on `##` headings for indexing. A file with no `##` is one chunk.
- A memory may link to a memory in another base only if that base is at least as visible.

Readers: indexer (all), server (returns frontmatter with hits), sweep (`owner`, `last_verified`).
Writers: humans via PR. Capture plugins write drafts to `inbox/`, never here.
