# Contract: ids

One namespace. Every id is unique across the base, whether it names a file or a section.
A citation is a bare id: `[n8vzq]`. The indexer resolves it to whatever carries it now.

## Format
5 characters, lowercase Crockford base32: `0123456789abcdefghjkmnpqrstvwxyz` (no `i l o u`).
Minted by `km id` (file) or `km id --section` (section). Never reused, never hand-typed.

## Where ids live
- File: `id:` in frontmatter, first line. Required.
- Section: trailing header attribute, `## Title {#n8vzq}`. Optional. Pandoc/kramdown/MkDocs/Obsidian
  turn it into the HTML anchor; GitHub shows the braces as text, which is acceptable.
- Metadata (owner, kind, last_verified, sources) lives ONLY in file frontmatter. Sections carry
  an id and nothing else.

## Resolution order
file id → section id → `aliases:` of any file → `collection/_retired.toml` → not found (CI fails for
a dangling `[[id]]` link).

## Moves keep ids
| operation | what happens to the id |
|---|---|
| section → own file | the section id becomes the new file's `id:`. Parent needs no change (optional stub `see [[id]]`). If the section had no id, the new file mints one and lists the old heading slug in `aliases:`. |
| file → section of another file | file id becomes `{#id}` on the heading; its `aliases:` move to the host file. |
| merge two files | survivor keeps its id, absorbed id goes to `aliases:`. |
| rename or move a file | nothing; paths are not references. |
| retire | `collection/_retired.toml`: `n8vzq = { reason = "...", see = "k7qxm" }`. |

## `k7qxm#n8vzq`
Display form only, for humans reading an answer. Stored references, log rows (`top_id`),
issue bodies (`memory:`), and cross-links (`[[id]]`) use the bare id.

## Who checks
`km ids check <base>` (also in CI): every file has a valid id; no duplicates across files,
sections, aliases, retired; every `[[id]]` resolves.
