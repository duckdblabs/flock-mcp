# Contract: ingesting big files and splitting them later

A multi-topic file may be ingested as-is. Section ids make that safe: retrieval chunks by
heading, citations point at section ids, and the split is a later, reviewable operation.

## Ingest
1. `km ids add <base>` gives every file an id.
2. `km ids add-sections <base>` stamps `{#id}` on every `##`..`######` heading (not inside code fences).
3. `km lint <base>` flags **multi-topic candidates**: more than 8 `##` sections, or more than
   400 lines, or `##` headings whose first word differs wildly (heuristic). A flag is advice,
   not a failure. The file is served meanwhile.

## Split
`km split <base> <file> [--section ID ...] [--all] [--stub]`

Runs on a branch; the result is a PR. Sections that are not lessons ("Open follow-up ideas",
TODO lists) are printed for the human to move to the backlog, not written anywhere.

For each chosen section:
- New file `<dir>/<facet>/<slug-of-heading>.md`, facet inferred from heading words (`storage`, `optimizer`, ...), or `<dir>/` when none; reviewable, since moving later is free. Frontmatter: `id` = the section id (promotion keeps
  the id); `repo`, `owner`, `kind` copied from the parent, `kind` re-inferred from
  heading words when obvious (`Testing:` → testing, `Optimizer:` → architecture, ...);
  `last_verified` copied; `sources` = parent's sources plus `memory:<parent-id>`.
- Body = the section's content with its `##` promoted to `#` and inner headings lifted one level.
  Relative links and `[[id]]` links are untouched; they still resolve.
- Parent loses the section. With `--stub`, a one-line `## <heading> → see [[id]]` remains.
- The parent's `_overview.md` (created if missing) gains a link line.

`--all` splits every section and turns the parent into `_overview.md` if nothing but an intro remains.
The result is a normal PR. Nothing outside the two files changes, because nothing references paths.

## Merge and demote
`km merge <base> <survivor-id> <absorbed-id>` and `km demote <base> <file-id> --into <host-id>`
are the inverses; see `ids.md` for how ids and aliases move.
