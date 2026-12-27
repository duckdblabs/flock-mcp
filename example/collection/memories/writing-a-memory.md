---
id: 1vvr5
topic: writing-a-memory
kind: convention
owner: "@carlopi"
last_verified: 2026-12-27
sources: []
---
# Writing a memory

A memory is one topic in one markdown file with YAML frontmatter: `id`, `topic` (equals the file
stem), `kind` (from the profile), `owner`, `last_verified`, `sources`. Five to sixty lines, context
first, then the recipe in the imperative. `flock-mcp new <collection> <area>/<topic> --kind K` writes
the frontmatter with a minted id; you write the body.

## Sections and their ids
`##` headings split the file into sections for search. A heading may carry its own id as a trailing
attribute, `## Flaky tests {#n8vzq}`, so a section can be cited and later promoted to its own file
without losing its id. `flock-mcp ids add-sections <collection>` stamps missing ones.

## Where a file lives
The path under `collection/` is the scope: `git/<owner>/<repo>/<area>/<topic>.md` for code,
`generic/` for craft that is not tied to code. Nothing references the path, only ids, so moving a
file costs nothing. `flock-mcp ids check <collection>` verifies the namespace and every `[[id]]` link.
