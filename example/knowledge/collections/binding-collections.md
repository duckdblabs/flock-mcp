---
id: zr388
topic: binding-collections
kind: convention
owner: "@carlopi"
last_verified: 2026-12-27
sources: []
---
# Binding collections at startup

The launcher binds every collection the agent will use: `flock-mcp --collection <alias>=<source>`,
repeatable, where the source is a local path, `owner/repo` (cloned with your `gh` login) or a git
URL. The alias is what the agent types in every call and what appears in every ref, so it should say
whose collection and what kind: `ducklabs-kb`, not `kb`.

## Several collections, several permissions
Each collection is a repo and GitHub's permissions on it decide who reads it; flock-mcp adds no layer
of its own. People see different subsets, each listing in their own config only what they can read.
`flock-mcp discover <org>` prints the collection-shaped repos your login can read as config entries.
A clone that fails is a failure: the server does not start, `add` returns the error.
