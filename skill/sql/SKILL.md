---
name: duckdb-sql-knowledge
description: Search DuckDB SQL idioms and gotchas before answering how-to-write-it questions; cite sources; report what was not found.
---

1. For a DuckDB SQL question, call `search_memories` with `base = duckdb-sql-knowledge`.
2. Prefer memories backed by `test:` or `docs:` sources. Say which version the memory covers.
3. If nothing scores above threshold, check duckdb.org docs and `test/sql/` in duckdb/duckdb.
4. Call `log_miss` with the question and your partial answer if the docs did not cover it.
   The issue will be public: write it for a stranger, no internal references.
