---
id: 5cswz
topic: reporting-a-gap
kind: convention
owner: "@carlopi"
last_verified: 2026-12-27
sources: []
---
# Reporting a gap or a stale memory

When the hits of `search` do not answer the question, or the answer had to come from the code anyway, call `report`
once with the question, where you looked, and your best partial answer. The target is the collection
alone when nothing was close, or `<collection>/<id>` of the nearest hit, the area's overview, or the
memory being corrected; the id's scope gives the issue its area and owner.

## Queue or file
A collection loaded from a local path queues reports on this machine; `flock-mcp gaps` lists them,
`gaps file N` turns a cluster into an issue after deduplicating against open ones. A collection loaded
as `owner/repo` files immediately with your own `gh` login, one new issue per collection per session;
a repeat of an open question bumps the existing issue. If the tracker is unreachable the report is
spooled and retried by `sync` or the background flush.
