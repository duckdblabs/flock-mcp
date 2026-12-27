---
id: 0aq4x
topic: refs-and-citations
kind: convention
owner: "@carlopi"
last_verified: 2026-12-27
sources: []
---
# Refs and citations: <collection>/<id>

Every hit from `search` and every node from `explore` carries a `ref` of the form `<collection>/<id>`,
such as `example/k7qxm`. That is the only machine-facing reference: pass it back to `explore` to read
the full text, or to `report` to anchor a gap or a correction. In prose for a human, cite the bare id
in brackets, `[k7qxm]`.

## The root node
`00000` is reserved for a collection's root: `explore("example")` is short for `explore("example/00000")`
and returns the collection's description, state, and the curated pointers written in
`collection/_overview.md`. It is a front door, not a table of contents; navigation is the `[[id]]` links
inside overviews.
