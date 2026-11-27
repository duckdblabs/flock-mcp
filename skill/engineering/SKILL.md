---
name: team-knowledge
description: Search the team knowledge base before reading code for how-to questions about building or extending DuckDB; cite memories; report misses.
---

# Using the team knowledge base

1. For any "how do I", "where is", "why does CI", or "what is the convention" question,
   call `search_memories` first. Pass `repo` when you know it.
2. Quote the memory path in your answer, e.g. `knowledge/git/duckdb/duckdb-httpfs/range-request-refresh.md`.
3. If the top score is below the threshold the tool reports, or the hits do not answer
   the question, fall back to code and CI logs. Keep notes on where you looked.
4. If the fallback took real effort and the answer should have been written down, call
   `log_miss` with the question, where you looked, and your best partial answer. Do this
   at most once per topic per session. Never include secrets, customer data, or private
   hostnames in the partial answer.
5. Do not edit `knowledge/` directly. The owner answers through a PR.
