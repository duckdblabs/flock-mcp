# Contract: scope resolution

The path is the scope. Two questions the server answers from it.

## Boot context for a working directory
1. Map the checkout to a prefix using the profile hint: `git remote get-url origin` →
   `git/duckdb/duckdb`. No remote: `generic`.
2. Collect `_overview.md` (and any `kind: overview`) at every level along the path:
   `git/_overview.md`, `git/duckdb/_overview.md`, `git/duckdb/duckdb/_overview.md`.
   Plus files of the profile's `boot` kinds at those levels (e.g. `convention`).
3. Serve them, shallowest first, as the `knowledge://boot` MCP resource. Deeper overviews
   may link `[[id]]`s the agent can fetch on demand.

## Search ranking
Historical (v1): `search_memories(q, prefix?)` searched everything, then boosted hits whose path shared
a longer prefix with the caller's scope. The v2 `search` takes an explicit collection and no scope. A `git/duckdb/convention.md` hit ranks above a `generic/` hit of
equal score for a caller in `git/duckdb/duckdb-httpfs`. `prefix` narrows explicitly.

## Owners
CODEOWNERS is path-based already, so an owner at `collection/git/duckdb/` answers for every repo
below unless a deeper line overrides. Same for `undocumented` issues: `area:` is the deepest
prefix the question clearly belongs to.
