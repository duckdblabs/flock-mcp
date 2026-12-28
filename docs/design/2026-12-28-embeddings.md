# Design: cosine-similarity (embedding) rerank for `search` — spike, 2026-12-28

Status: spike on branch `spike-embeddings`; nothing merged. Prototype: `src/flock_mcp/indexer/embed.py`,
the `embedder`/`fusion` arguments of `query.search`, `scripts/embed_eval.py`, `tests/test_embed_fusion.py`.

## Question

Does adding an embedding similarity to `search` help, what does each way of getting embeddings cost on a
Mac and on a Linux aarch64 EC2 box with no general internet, and what has to change in build, query, config
and contract to do it without breaking the determinism the contract promises?

## Constraints (from `docs/contracts/tools.md`, the box setup, and the package)

- The index is built **per machine** into `~/.cache/flock-mcp`, so every machine that serves must also be
  able to **embed the question** and, when the collection moves, **re-embed the sections**. There is no
  "embed once on the Mac and ship the index" shortcut unless the box also has the model.
- Boxes reach AWS Bedrock (instance role), PyPI and GitHub (via uv). They do **not** reach Hugging Face.
  Anything that downloads a model at serve time is out; anything hosted that is not Bedrock is out.
- `tools.md`: ordering is total, embeddings are bit-stable on one machine but not across machines.
  (The spike's first cut kept the lexical candidate set as the source of truth; revised 2026-12-28, see
  "Revision: union, not rerank" below.) No `is_miss` (dropped 2026-12-28);
  scores stay hints.
- Dependency weight: today `duckdb + mcp + pyyaml`. The package is installed with `uv tool` on every box.

## What was measured

Collection: `ducklabs-code-knowledge` (368 files, 1151 sections at measurement time; the tree was being
edited during the spike, so counts drift by a few between runs). Second collection `carlopi-kb` (40 files,
154 sections) for build-time scaling. Questions: the 312 distinct `search`/`search_memories` rows in
`~/.local/state/flock-mcp/log/*/*.ndjson`. Machine: Apple Silicon Mac, Python 3.13, duckdb 2.0.1.
All 312 questions have at least one BM25 hit (they are keyword-dense agent queries), so the "no lexical
candidates" case did not occur and is not the problem embeddings would solve here.

### Options

| | (a) local ONNX: bge-small-en-v1.5 | (a) local ONNX: all-MiniLM-L6-v2 | (a') model2vec: potion-base-8M | (b) Bedrock Titan v2 (256-d) | (b) Bedrock Cohere embed-en-v3 | (c) TF-IDF cosine, no model |
|---|---|---|---|---|---|---|
| Extra installed deps (macOS arm64) | onnxruntime 81 MB + numpy 22 + tokenizers 11 ≈ **115 MB** (fastembed adds PIL, hf_hub, requests… ≈ +30 MB; not used) | same | numpy 22 + tokenizers 11 + model2vec_rs 9 + safetensors 2 ≈ **45 MB** | boto3+botocore ≈ **30 MB** | same | **0** |
| Linux aarch64 wheels (PyPI, cp313) | onnxruntime 23 MB + numpy 15 + tokenizers 2 compressed | same | small | botocore 18 MB | same | — |
| Model on disk | **64 MB** (one .onnx + tokenizer.json + config.json) | 87 MB | 30 MB | none | none | none |
| Needs at **index-build** time | model dir on disk; CPU | same | same | AWS creds + network, 1151 `InvokeModel` calls (8 threads: 38 s) | creds + network, 12 calls of 96 | nothing |
| Needs at **serve/query** time | model dir on disk; CPU | same | same | creds + network **per question** | same | nothing |
| Embed 1151 sections (build, alone) | **45 s** (26 s batched via fastembed) | 22 s | **1.7 s** | 38 s + network | 23 s + network | 0.1 s |
| Embed 154 sections (carlopi-kb) | 6.6 s | 3.6 s | 0.3 s | — | — | — |
| Query embed | **4–6 ms** | 4 ms | <0.1 ms | **280 ms** | ~300 ms/call | 0 |
| `search` latency, BM25 → hybrid | 8 ms → **16–18 ms** | 12 → 15 ms | 7 → 8.5 ms | 8 → ~300 ms | same | 9 → 32 ms (16k-dim vectors) |
| Index growth (1151 sections) | 6.9 → **11.0 MB** (+4.1 MB with the `embeddings` table + PK; raw floats 1.7 MB; the first cut, UPDATE into the `FLOAT[]` list column, was +6.4 MB) | same dims, same | +5.6 MB via the list column (256-d); not re-measured with the table | 256-d: like potion | 1024-d: ~2.7x bge | 16k sparse dims; not storable as is |
| Offline behaviour | works; model must have arrived some other way | same | same | **fails → BM25 only**; Mac and box then rank differently as creds come and go | same | works |
| Deterministic on one machine | yes (same batch → bit-identical; batched vs single differs by ≤4.5e-4) | yes | yes (static lookup, exact) | not guaranteed by the service | same | yes |
| Top-1 changed, default fusion (k=60, w=0.5, pool=20) | **61–65 / 312 (20–21 %)** | 74 (24 %) | 69 (22 %) | — (measured at k=60,w=1,pool=50: 116) | — (107 at w=1,pool=50) | 92 at w=1,pool=50 |
| Top-1 changed, k=60, w=1.0, pool=50 | 103–110 (35 %) | 118 (38 %) | 109 (35 %) | 116 (37 %) | 107 (34 %) | 92 (29 %) |

Agreement between models (which questions flip, and to what): of bge's 65 default-fusion flips, MiniLM
flips 41 of the same questions and lands on the same new top-1 for 28; potion 38 / 26; all three agree on
19. At w=1/pool=50, Titan agrees with bge on the new top for 40 of 79 shared flips, Cohere 47 of 85, TF-IDF
25 of 59 (lowest: it only reweights the same tokens). So roughly half of what the small local model does,
the hosted models also do; the other half is model-specific noise around near-ties. TF-IDF behaves least
like the neural models and is the one option that cannot see synonyms at all.

Where the BM25 top-1 sits by cosine among its own 50 candidates (bge): rank 1 for 136/312, rank 2 for 40,
rank ≥10 for 66. That last group is where BM25 is confidently wrong about the semantics ("Hunted PRs — angle
inventory" sections and "Building locally (macOS)" winning on one shared rare token) and where the flips
are visibly right.

### Fusion sensitivity (bge; flips / 312)

| | pool = all 50 | pool = 10 |
|---|---|---|
| k=60, w=1.0 | 110 (35 %) | 87 (28 %) |
| k=60, w=0.5 | 86 (28 %) | 45 (14 %) |
| k=60, w=0.3 | 68 (22 %) | — |
| k=20, w=0.5 | 80 (26 %) | 43 (14 %) |

Default chosen for the prototype: **k=60, w=0.5, pool=20 → 61–65 flips (20 %)**; file-level top-1
changes 54–58. New top-1s come from BM25 rank 2 (43), 3 (17), 4–7 (5): the reranker promotes something
BM25 already had near the top, never something lexically marginal. 20 % is still a lot of movement; the
examples below say whether it is the good kind.

### 15 examples (bge-small, default fusion; human judgement in the last column is the spike author's)

| question (trimmed) | BM25 top-1 | hybrid top-1 | reading |
|---|---|---|---|
| aws_sdk_call interpreter build test | duckdb-aws — the credential chain: SDK internals and offline mock testing › Explorations | duckdb-aws — `aws_sdk_call` interpreter: wire-parity and SigV4 rules | better |
| PEG grammar extension: prefer generated transformer path over manual extraction… | Parser / query pipeline › `Identifier` unset vs empty, and the PEG direction from review | The PEG transformer: two parser paths… › Regenerating after a grammar change | better |
| duckdb -serve CONNECT remote database client http server attach | Concurrency model (#172) › An in-process server shares the client's catalogs | Concurrency model (#172) (file intro) | lateral (same file) |
| how are generated columns bound and planned, projection above table scan | The two scan paths, and the fetch-tag bug | Optimizer: late materialization × the two COLUMN_LIFETIME passes | lateral |
| DuckDBPyRelation.map() column types ENUM object columns schema abi3 limited API | introspection stream (`duckdb_<registry>()` listings) › Provenance column | statically linking extensions › C-API loadables | both wrong (no memory) |
| Free List Block Writer ran out of blocks WriteHeader single_file_block_lock lock order | compressed files since Dec 2026: codecs are scalar functions | read-ahead parking and the UNMERGED FS async-read rework | both wrong |
| parquet writer does not split a vector so ROW_GROUP_SIZE 2048 gives one row group per vector… | row-limit hint to table scans | Parquet read path › DuckDB writes ONE data page per column per… | better |
| execute SQL during binding nested query in bind phase ClientContext Query inside Bind | The wire fix was only HALF the error story | running SQL on the same instance from inside bind: `CreateInternal` vs `CreateInTransaction` | better |
| Julia Yggdrasil jll release runbook DuckDB_jll | duckdb-internal › Two extension-bump scripts move in OPPOSITE directions | CI flakiness › Repro without CI | both wrong (no memory; BM25 score 1.8) |
| debug_verification_mode SET and RESET inside a sqllogictest under a test config… | test-config system › Dec 2026 additions | test-config system (file intro) | lateral (same file) |
| file system GetLastModifiedTime unknown modification time read_blob last_modified NULL | `nextval()`/`setval()` mark the database modified at EXECUTION | remote-attach I/O reduction › Follow-up TODOs | both weak |
| single matching dictionary entry constant vector Parquet DICT_FSST predicate cache… | Parquet read path › Dec 2026 reader speedups | FSST / DICT_FSST compression — the storage contract | better |
| duplicate column names should be allowed everywhere and only an ambiguous reference should throw | maintainer directions heard in review | Binder / column names (from the quack_columns dedupe work) | better |
| UPDATE RETURNING indexed table delete insert path index_update written columns | Write operators & RETURNING (#114 phantom-data fix) | Planner / physical-plan internals › MERGE INTO and DelimJoinCTERewriter | **worse** |
| DUCKDB_API export macro Windows DLL extensions MSVC unresolved symbols | what PR CI never builds: an INSTALLED consumer, a DLL consumer, and MSVC | Extension symbol export mechanics (`… D2Ev not found in table`) | better |

Tally on this random sample of flips: 7 better, 1 worse, 4 lateral/same file, 3 both wrong. The earlier
(w=1, pool=50) sample had the same shape with more lateral moves. Reading all 61 flips, not just these,
the pattern holds: the reranker fixes the "one rare shared token" failure of BM25 and mostly leaves
near-ties alone at w=0.5; it occasionally prefers a broader section over a precise one.

## Recommendation

**Option (a), bge-small-en-v1.5 as ONNX, run with `onnxruntime` + `tokenizers` directly from a local model
directory; brute-force cosine in DuckDB (`array_cosine_similarity` over the ≤50 BM25 candidates, no `vss`,
no HNSW); reciprocal rank fusion with the BM25 rank, defaults k=60, weight=0.5, pool=20; all of it
optional (`flock-mcp[onnx]` extra + a model dir), BM25 unchanged when absent.**

Why this one:
- Hosted (b) is the wrong shape for this server: 280 ms per question on top of an 8 ms search, network and
  credentials on **every** question, and a laptop whose cloud credentials have expired silently ranks
  differently from a box with an instance role. Build-time-only use of Bedrock does not exist: the question
  must be embedded with the same model as the sections.
- (c) TF-IDF needs no model but adds the least and agrees least with every neural model; it cannot see
  synonyms, which is the only thing BM25 lacks. Not worth the complexity of a 16k-dim vector per section.
- (a') model2vec/potion is the lightweight fallback: 45 MB of deps, 30 MB model, 1.7 s builds, exact
  determinism. Its flips agree with bge about as often as MiniLM's do. Keep it as a supported backend
  (`flock-mcp[model2vec]`) for a box where 115 MB of onnxruntime is unwelcome; the quality gap to bge is
  real on public benchmarks but was not measurable here without relevance judgements.
- bge-small over MiniLM: bge is stronger on retrieval benchmarks, the measured flip rate is lower (fewer
  near-tie flips), and its only cost is 2x build time (45 s vs 22 s per 1151 sections; on a refresh that
  is background work). `fastembed` is not needed: the thin runner in `embed.py` (CLS pooling, bge's query
  prefix, L2 normalisation) is 60 lines and avoids PIL/hf_hub/requests/loguru.
- Fusion on ranks, not scores: BM25 scores grow with query length and cosine lives in [0.5, 0.85] here;
  mixing them needs per-query normalisation and reintroduces the cross-query incomparability that killed
  `is_miss`. RRF only needs the two orderings.

### What changes

`indexer/build.py`: `build(base, out, strict, embedder=None)`. With an embedder, after the FTS index:
`embeddings(sid VARCHAR PRIMARY KEY, v FLOAT[dim])` is filled in one pass (text = `title — heading` +
first 2000 chars of body) and `meta` gets `embed_model` (e.g. `onnx:BAAI/bge-small-en-v1.5:384`) and
`embed_dim`. The `sections.embedding FLOAT[]` column from the original schema stays NULL and can be dropped
from the schema contract: a fixed-size ARRAY in its own table measured 1.8 MB for 1151×384 floats against
3.3 MB for the list column, and filling the list column by UPDATE left the file at +6.4 MB.

`indexer/query.py`: `search(..., embedder=None, fusion=None)`. When an embedder is given **and**
`meta.embed_model` equals the embedder's name: fetch the top `max(pool, offset+limit)` BM25 hits in the
existing total order, compute cosine for them in DuckDB, RRF the first `pool`, leave the rest in BM25
order, slice the page. Otherwise exactly the old query. Hits gain `similarity` (cosine) and, inside the
pool, `fused`; `score` stays BM25. `total` stays the BM25 count.

`server/collections.py`: one embedder per server (`set_embeddings` from `[embeddings]` in the server
config or `FLOCK_MCP_EMBED_DIR`); `ensure_index` treats an index whose `embed_model` differs from the
server's as stale, so switching models rebuilds, and a box without a model keeps serving a BM25-only
index. `server/main.py`: `search` passes the embedder through. `pyproject.toml`: extras `onnx`,
`model2vec`, `bedrock` (the last kept only so the comparison can be re-run).

`docs/contracts/config.md`: the `[embeddings]` table (backend, model_dir, weight, rrf_k, pool).
`docs/contracts/tools.md`: ordering becomes "`fused DESC, path, position` within the reranked pool, then
`score DESC, path, position`"; `similarity` and `fused` join `score` and `coverage` as hints; the existing
sentence about embeddings flipping near-ties across machines becomes operative.

### How the model gets onto a machine (never at serve time)

Done 2026-12-28: `flock-mcp model fetch` (`src/flock_mcp/models.py`). The model is pinned by content: name,
upstream repository and revision, sha256 of each of its five files. Sources in order: the release asset
`model-bge-small-en-v1.5-51f1bd0a` on this repository (boxes reach GitHub), then the upstream Hugging Face
files at the pinned revision; `--from <tarball|url|dir>` overrides. Every file is verified before the
directory is moved into `~/.cache/flock-mcp/models/<name>`. A complete model there is used by `serve` with
no configuration at all; `[embeddings]`/`FLOCK_MCP_EMBED_DIR` are only for another model or other knobs.
The fetch command is the only code path that downloads anything; the server never calls it. An image bake
or an S3 mirror is `model fetch --from` at bootstrap time.

### Start-up cost: the collection ships its index (decided 2026-12-28)

"Knowledge ships prebuilt index AND data": the collection repo's CI (`.github/workflows/publish-index.yml`,
reusable) runs `flock-mcp index publish` on every push to main, uploading `knowledge-<sha>-s<schema>-<model>.duckdb`
to a rolling `index` release. `ensure_index` tries that asset before building: a fresh server at that commit
answered its first search in 3 s including the 11 MB download, against 54 s to build with embeddings. Boxes
(path collections, no GitHub) still build locally. And `serve` fetches the model itself in the background when
the onnx extra is present and no model is installed (opt-out `auto_fetch = false` / `FLOCK_MCP_NO_FETCH=1`),
switching to hybrid search on the next tool call; `flock-mcp model fetch` stays for bootstraps.

The model name and sha live in `meta.embed_model` of every index, so a mismatch between a Mac and a box is
visible in `explore_collections()` (`index` record can grow an `embed_model` field) rather than silent.

### Stability consequences, spelled out

- Within one machine: onnxruntime gives bit-identical vectors for identical inputs in identical batches;
  a section embedded alone vs inside a batch of 32 differs by up to 4.5e-4 per component. Build embeds
  sections in fixed batches in `(path, position)` order, so rebuilds on one machine are identical.
  Questions are embedded alone, so query vectors are stable.
- Across machines (macOS arm64 vs Linux aarch64, different onnxruntime builds): low-order bits differ.
  Because only **ranks** enter the fused score, this changes the order only where two candidates' cosines
  are within that noise — a near-tie — and the tie-break `(path, position)` keeps the order total on each
  machine. The contract's existing wording ("a reranker may flip near-ties and nothing may depend on the
  order being identical across machines") is exactly this.
- Paging stays correct within a machine and an index: the pool is the top-`pool` BM25 candidates, which is
  deterministic, so page 2 is page 1's continuation. Across a background rebuild it is best effort, as
  before.
- (First cut, superseded.) The embedding never added or removed a candidate. See the revision below:
  cosine-only sections now enter the union with `score: null`, and `total` grows by their number.

### Fallback = plain BM25, when

- `[embeddings]` absent or `backend = "none"`; the optional dependency is not installed (`ImportError`);
  `model_dir` is missing; the model fails to load; the index was built by a server with a different (or no)
  model. Each is one line on stderr at startup, never an error to the agent, never an exception in `search`.

## Revision: union, not rerank (decided 2026-12-28)

The first cut only reordered the BM25 pool, so a question phrased with none of the memory's words could
never reach it, which is the case embeddings exist for. Cost was never the reason: a brute-force
`array_cosine_similarity` over all ~1200 `FLOAT[384]` rows is well under a millisecond in DuckDB. Decided
with the user: take the BM25 top-`pool` and the cosine top-`pool` over **all** sections, union them, fuse
by reciprocal rank with `weight` on the cosine term, and give a section 0 points from any list it is not
in. BM25 hits past the pool follow in BM25 order. The measurements above were taken with the first cut;
the tuning loop below re-measures the union (the eval script is unchanged in use).

## Tuning the FTS / embedding balance (to be iterated)

Decided 2026-12-28 with the user, after a judged pass over the 61 top-1 flips of the first cut
(8 better, 19 worse, 9 lateral, 25 both-wrong: rank fusion at w=0.5 was *negative* at top-1; dominant
failure "the fact is in the body, the embedding prefers the section whose heading is about the question's
nouns"; genuine wins were lexical accidents such as cross-repo homonyms):

1. **Fuse scores, not ranks**: `fused = w * lexical + (1 - w) * cosine`, both terms and the result in 0..1,
   so `fused` is comparable across questions and machines (raw BM25 is not).
2. **`lexical` has an absolute scale**: BM25 over the larger of the question's best BM25 score and its
   ideal score, the sum of its terms' IDFs (`log((N - df + 0.5)/(df + 0.5) + 1)`, the index's own analyzer
   via `fts_main_sections.analyze_text`; a term no section carries counts with df 0). A covered question
   gets max-normalization (best hit 1, the rest relative, no clamping); a question the collection lacks
   stays low for every hit instead of its best weak hit being promoted to 1 (e.g. 0.12 for a question
   about a Julia release runbook nobody wrote). Pure clamping at the ideal was tried and regressed:
   several hits saturate at 1 and cosine alone decides among them.
3. **Default w = 0.7.** Tuning set: the 27 judged flips with a clear right section (8 where the hybrid
   top-1 was right, 19 where BM25's was), biased toward BM25 by construction. Rank of the right section:

   | setting | top-1 flips / 312 | right@1 / 27 | right@3 | right@8 | MRR |
   |---|---|---|---|---|---|
   | BM25 only | 0 | 18 | 25 | 26 | 0.791 |
   | score w=0.9 | 5 | 18 | 25 | 26 | 0.791 |
   | score w=0.8 | 8 | 18 | 25 | 26 | 0.793 |
   | **score w=0.7** | 15 | 19 | 25 | 26 | 0.818 |
   | score w=0.6 | 22 | 19 | 25 | 26 | 0.818 |
   | score w=0.5 | 27 | 20 | 24 | 26 | 0.827 |
   | score w=0.3 | 55 | 16 | 23 | 26 | 0.745 |
   | **sweep 0.7 / BM25 / cosine / 0.7** (shipped order) | 15 | 19 | 23 | 26 | 0.804 |
   | rrf w=0.5 (first cut) | 88 | 8 | 15 | 22 | 0.478 |

   The sweep's first pick is the w=0.7 pick, so right@1 is identical; right@3 drops by two because slots 2
   and 3 are now the single-signal hedges (the cosine pick is a section with no lexical match for 109 of
   the 312 questions), and right@8, the metric that matters when reading eight local snippets is cheap,
   is unchanged at 26/27 (the 27th is a question whose answer BM25 also missed).
   `pool` made no difference between 20 and 50: the cosine top-20 already holds every contender.

4. **Presentation (decided later the same day): 8 items, in the sweep order, no numbers.** The agent gets
   the best hit at 0.7/0.3 first, then the best pure-BM25 hit not yet shown, then the best pure-cosine hit
   not yet shown, then the 0.7/0.3 tail;
   `score`, `coverage`, `lexical`, `similarity`, `fused` are computed (CLI, eval, log) but not returned by the
   `search` tool. Reason: agents read the top snippets and rarely explore (3 % opened, 4 % cited in the
   transcript review); a per-hit number next to the first hit deepens that anchoring, and the two
   single-signal picks are the hedge against a wrong first pick. Measured on the 27 labels below.

Knobs: `method` (sweep | score | rrf), `weight`, `pool`, `rrf_k` in `[embeddings]`, overridable per process with
`FLOCK_MCP_EMBED_METHOD` / `_WEIGHT` / `_POOL` / `_RRF_K`; `explore_collections()` reports the active
`embed_model` and `fusion`. Iteration loop: `scripts/embed_eval.py --json` over the logged questions,
judge the flips on section *bodies*, move one knob, repeat; the metric that matters is "right answer
still in the top 3", since agents read the top-3 snippets. Not yet tried: adaptive weight
(`w = w0 * best lexical`), geometric mean, a coverage gate (cosine may only promote a section that holds
the rarest query term), embedding per bullet/paragraph with max-pooling.

## Open questions

1. **Is a 20 % top-1 change rate acceptable without relevance judgements?** The sample reads 7 better / 1
   worse / 7 neutral, but that is one reader. A cheap next step: replay the 61 flips through an LLM judge
   with both sections' full text, or have two humans label 30 of them. The same harness
   (`scripts/embed_eval.py --json`) produces the material.
2. (Settled for now: w = 0.7, see Tuning.) Re-judge after the next batch of logged questions.
3. Should the rerank be collection-level config (a `[search]` table in the collection's `config.toml`) or
   server-level as prototyped? Server-level matches "one model per machine"; collection-level would let a
   backlog collection opt out. Probably server-level with a per-collection `embeddings = false`.
4. Should `embed_model` be part of the `index` string returned by `search` so an agent comparing pages
   across machines can see the difference? Cheap, but it changes a field agents may already parse.
5. Section text for embedding is `title — heading` + 2000 chars of body. Sections longer than that (the
   90th percentile body is 3.7k chars, max 27k) are embedded by their head. Chunking long sections into
   several vectors (max-pool at query time) is the standard fix; not measured.
6. onnxruntime on the boxes: the Linux aarch64 wheel is 23 MB compressed; nothing exotic, but it has not
   been exercised there in this spike. model2vec is the fallback if it misbehaves.
7. The `sections.embedding FLOAT[]` column in `memory.md`'s schema is now dead; drop it in the schema
   contract when this lands, or keep the name and point it at the new table.
8. Cost of Bedrock was not the problem (1151 Titan calls ≈ $0.01), latency and credentials were. If a
   future collection is 100x larger and build time matters, Bedrock at build time is still ruled out by
   the question-side requirement, so the answer would be a bigger box, not a hosted model.

## Reproduce

```
uv venv /tmp/v && VIRTUAL_ENV=/tmp/v uv pip install -e . onnxruntime tokenizers numpy
# model dir: tokenizer.json, config.json, special_tokens_map.json, tokenizer_config.json, model_optimized.onnx
# (the Qdrant/bge-small-en-v1.5-onnx-Q files as published; 64 MB)
FLOCK_MCP_EMBED_DIR=~/models/bge-small-en-v1.5 /tmp/v/bin/python scripts/embed_eval.py <collection> --json out.json
/tmp/v/bin/python -I tests/test_embed_fusion.py          # no model needed
```
