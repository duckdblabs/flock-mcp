---
id: t0kqa
topic: young-collection-scores
kind: gotcha
owner: "@carlopi"
last_verified: 2026-12-27
sources: []
---
# A young collection scores low

BM25 scores grow with the corpus. The default miss floor of 3.0 was calibrated on a collection of
about three hundred files; a collection with a handful of memories never reaches it, so every search
reports `is_miss: true` even when the top hit is exactly right.

Lower `miss_score` in the collection's `config.toml` (0.5 is fine for a few files) and raise it as the
collection grows. The coverage rule, that the top hit must contain half of the question's content
terms, does not depend on corpus size and stays at 0.5.
