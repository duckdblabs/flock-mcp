# flock-mcp (working name)

A generic tool that turns a folder of markdown memories into something agents can
search over MCP, and turns what they *cannot* find into documentation work for a
human. No backend: a local stdio server, a DuckDB index, a git repo, GitHub issues,
and a weekly GitHub Actions job over issues.

Status: skeleton. Contracts first, code second. See `docs/contracts/`.

**This repo is public and contains no team knowledge.** It is the mechanism, plus `example/`: a
complete collection whose memories are about flock-mcp itself, so a fresh clone has something to
serve. Try it:

```
uv sync && uv run flock-mcp --collection example=./example      # or just `claude` here: .mcp.json serves it
uv run flock-mcp search --collection example=./example "how do I cite a hit in prose"
```

The collections it serves for real are separate repos, private or public, listed in a config file outside this repo:
`~/.config/flock-mcp/config.toml` (template: `config.example.toml`; `flock-mcp discover <org>` writes it). Instance-specific
settings, owners, thresholds, and the log destination live in each base's own `config.toml`.

## Shape

```
collection/*.md ──► indexer ──► knowledge.duckdb ──► server ──► log/*.ndjson
                                                     │             │
                                                 GitHub API ◄── sweep
                                                     ▲             │
~/.claude/projects ──► capture ──► PR                └── Slack ◄───┘
```

| part | owns | input | output |
|---|---|---|---|
| indexer | memory format, chunking, embeddings | `collection/` | `knowledge.duckdb` |
| server | four MCP tools, log row, miss dedupe | index, `gh` token | log rows, issues |
| sweep | escalation ladder, digest, stale | open issues | issues, Slack post |
| ingest | bring existing markdown into a base: frontmatter, ids, section ids | a tree of .md, via an adapter (flock, plain tree) | files under `collection/` |
| capture | mining existing sources into topic files on a branch | transcripts, flock follow-ups, tickets, docs | a PR |
| skill | agent instructions per domain | profile | SKILL.md |

A new collection starts with `flock-mcp init <path>` (config, CODEOWNERS, root overview, index workflow,
`.mcp.json`); `example/` shows what one looks like with a few memories in it.

One server serves many **bases**. A base is a repo laid out per `docs/contracts/config.md`
and described by a **profile** in `profiles/`. The proof that this tool is generic:
two bases with different profiles, zero lines of server or sweep code differ.

## Tools

One server, many **collections**; the agent names the collection in every call and every
reference is `<collection>/<id>` (contract: `docs/contracts/tools.md`).

| tool | does |
|---|---|
| `search(collection, query, kind?, limit=8, offset=0)` | BM25 over one collection's sections; each hit carries a `ref`, plus `index` (commit), `total`, `next_offset` (paging is best effort) |
| `report(target, question, where_looked?, partial_answer?)` | a gap or a stale memory; `target` is `<collection>` or `<collection>/<id>` (the id's scope becomes the issue's area and owner). Local checkout: queued for `flock-mcp gaps`; remote: dedupe against open `undocumented` issues, bump or open, spool if the tracker is unreachable |
| `explore(target)` | `<collection>`: front door (description, state, curated pointers from `collection/_overview.md`, id `00000`); `<collection>/<id>`: a memory with its sections and links as refs, or one section |
| `explore_collections()` | alias, source, descriptions, direction, index commit, pending reports |
| `sync(collection?)` | pull and rebuild now, returning the refs added or changed; push pending reports |
| `add(collection, source, description?)` | bind one more collection for this session |

`search_memories`, `get_memory`, `log_miss`, `list_gaps` remain one release as deprecated shims.
The question log is itself a collection, alias `log`: `search("log", …)` finds what was asked before.

## Command line

```
flock-mcp --collection example=./example                           # the MCP server (serve is implied)
flock-mcp init <path> [--name N --repo O/R --description D]           # scaffold a collection
flock-mcp index build <path> --out index/memories.duckdb              # what serve does on the fly; CI runs it
flock-mcp search --collection example=<path|owner/repo> "<question>"       # the server's search from the shell
flock-mcp gaps [file N.. --path P | drop N..]                          # queued reports of a local checkout
flock-mcp discover <org> [--write]                                     # readable collection-shaped repos, as config entries
flock-mcp ids mint | add <path> | add-sections <path> | check <path>   # the id namespace
flock-mcp new <path> <area>/<topic> --kind K [--title T]                # a memory file with minted id and frontmatter
```

`km` is the deprecated name of the same binary.

## Walkthrough: from an empty directory to an agent using it

Executable as `tests/test_walkthrough.py` (CI runs it on every push), so it stays true.

```
# 1. create a collection: config.toml, CODEOWNERS, the root overview (id 00000), the index workflow, .mcp.json
flock-mcp init ./example-knowledge --name example --repo your-org/example-knowledge \
    --description "an example collection" --lead @you
cd example-knowledge && git add -A && git commit -m scaffold

# 2. one memory: `new` mints the id and writes the frontmatter, you (or your agent) write the body; link it from the root overview
flock-mcp new . testing/run-the-tests --kind testing --title "Running the test suite"
#   testing/run-the-tests.md  id 578v3  (link it from an overview as [[578v3]])
echo '`make test` runs the unit tests; the slow ones need `SLOW=1`.' >> collection/testing/run-the-tests.md
sed -i 's/- (none yet)/- [[578v3]] how to run the tests/' collection/_overview.md

# 3. the checks: ids valid and unique, kinds in the profile, every [[id]] resolves
flock-mcp ids check .                                 # ok: 2 ids, no problems
flock-mcp index build . --out /tmp/k.duckdb          # index: /tmp/k.duckdb (2 files, 2 sections)

# 4. use it from the shell, then from an agent (the generated .mcp.json serves this checkout as `example`)
flock-mcp search --collection example=. "how do I run the slow tests"
claude            # in this directory: search(collection="example", ...), explore("example"), report("example/578v3", ...)

# 5. a path collection queues reports instead of filing them; review the queue, file or drop
flock-mcp gaps --collection example
flock-mcp gaps file 1 --path .

# 6. publish: reports now become issues in the repo, sync picks up merged PRs, discover finds it
gh repo create your-org/example-knowledge --private --source . --push
claude mcp add --scope user knowledge -- uvx --from "git+https://github.com/duckdblabs/flock-mcp" \
    flock-mcp --collection example=your-org/example-knowledge
flock-mcp discover your-org

# 7. hybrid search needs the embedding model (64 MB, MIT, verified by sha256). The server fetches it
#    once in the background on first start (BM25 until it lands); to do it now, or on a machine that
#    must not download at serve time (FLOCK_MCP_NO_FETCH=1):
uvx --from "git+https://github.com/duckdblabs/flock-mcp" flock-mcp model fetch

# 8. updating: uvx resolves the git URL once and keeps that build; to pick up a newer flock-mcp run
uvx --refresh --from "git+https://github.com/duckdblabs/flock-mcp" flock-mcp model list
```

**Collection maintainers: ship a prebuilt index.** Building the index with embeddings takes about a minute;
a collection's CI can do it once per commit and every reader downloads it instead. In the collection repo:

```yaml
# .github/workflows/index.yml
on: { push: { branches: [main] } }
permissions: { contents: write }
jobs:
  index: { uses: duckdblabs/flock-mcp/.github/workflows/publish-index.yml@main }
```

It runs `flock-mcp index publish`, which uploads `knowledge-<sha>-s<schema>-<model>.duckdb` to a rolling
`index` release on the repo; a server at that commit with that model downloads it (`gh release download`,
same read access as the clone) and builds locally only if there is none.

Inside the agent the loop is: `search` first, `explore(ref)` for the full text, cite `[578v3]`, and when
the hits do not answer, answer from the code and `report` once so the gap becomes an issue for the owner.

## Seeing whether it helps

- `scripts/log.py stats` — this machine's log: searches, miss rate, repeat misses, most-read ids.
- `scripts/gaps.py` — queued misses clustered; `file N` turns a cluster into an issue, `drop N` discards.
- `scripts/review.py --events` — joins Claude Code transcripts with the server's calls: for each
  search, did the agent open a returned id, cite it to the human, search again, or escalate.
  Read-only over `~/.claude/projects`; nothing leaves the machine.
- `scripts/replay.py --cwd PREFIX [--judge]` — real questions from past transcripts replayed against the
  index; `--judge` asks headless Claude whether the hits would have answered. Reports answer rate, the
  miss rule's confusion matrix, attractor ids, unanswered questions. First run (2026-11-27, 92 real
  questions): answer rate 0.33, miss rule 74% agreement at floor 3.0.
- `flock-mcp eval` (planned) — Recall@3, MRR, AUC over a gold set grown from closed issues.

## Instances

- `duckdblabs/ducklabs-code-knowledge-base` — private, how to build and extend DuckDB. Profile `engineering`.
- `duckdblabs/duckdb-sql-knowledge` — public, how to use DuckDB SQL. Profile `sql`.

## Rules the tool enforces

1. One topic per memory file, with typed frontmatter and a stable 5-char id. Sections may carry an id too; ids survive moves (`docs/contracts/ids.md`).
2. Nothing lands in `collection/` without a PR. The PR is the inbox; agents write issues, capture plugins open PRs.
3. Every answer PR closes an `undocumented` issue.
4. The question log never leaves the machine. Only issues do.
5. A miss is never routed into a public base by guesswork.

## Lineage

Memory layout, follow-up format, and the historian come from
[duckdblabs/ducklabs-flock](https://github.com/duckdblabs/ducklabs-flock).
Prior art reviewed 2026-11-27: nothing closes the loop; see `docs/prior-art.md`.
