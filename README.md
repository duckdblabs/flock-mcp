# flock-mcp (working name)

A generic tool that turns a folder of markdown memories into something agents can
search over MCP, and turns what they *cannot* find into documentation work for a
human. No backend: a local stdio server, a DuckDB index, a git repo, GitHub issues,
and a weekly GitHub Actions job over issues.

Status: skeleton. Contracts first, code second. See `docs/contracts/`.

**This repo is public and contains no knowledge.** It is the mechanism only. The bases it
serves are separate repos, private or public, listed in a config file outside this repo:
`~/.config/flock-mcp/config.toml` (template: `config.example.toml`; `flock-mcp discover <org>` writes it). Instance-specific
settings, owners, thresholds, and the log destination live in each base's own `config.toml`.

## Shape

```
knowledge/*.md ──► indexer ──► knowledge.duckdb ──► server ──► log/*.ndjson
                                                     │             │
                                                 GitHub API ◄── sweep
                                                     ▲             │
~/.claude/projects ──► capture ──► PR                └── Slack ◄───┘
```

| part | owns | input | output |
|---|---|---|---|
| indexer | memory format, chunking, embeddings | `knowledge/` | `knowledge.duckdb` |
| server | four MCP tools, log row, miss dedupe | index, `gh` token | log rows, issues |
| sweep | escalation ladder, digest, stale | open issues | issues, Slack post |
| ingest | bring existing markdown into a base: frontmatter, ids, section ids | a tree of .md, via an adapter (flock, plain tree) | files under `knowledge/` |
| capture | mining existing sources into topic files on a branch | transcripts, flock follow-ups, tickets, docs | a PR |
| skill | agent instructions per domain | profile | SKILL.md |

A new base starts from the template repo `template-knowledge` (issue template, workflows,
`config.toml`, `CODEOWNERS`). This repo ships no base files of its own.

One server serves many **bases**. A base is a repo laid out per `docs/contracts/config.md`
and described by a **profile** in `profiles/`. The proof that this tool is generic:
two bases with different profiles, zero lines of server or sweep code differ.

## Tools

One server, many **collections**; the agent names the collection in every call and every
reference is `<collection>/<id>` (contract: `docs/contracts/tools.md`).

| tool | does |
|---|---|
| `search(collection, query, kind?, limit=8, offset=0)` | BM25 over one collection's sections; each hit carries a `ref`, plus `is_miss`, `index` (commit), `total`, `next_offset` (paging is best effort) |
| `report(target, question, where_looked?, partial_answer?)` | a gap or a stale memory; `target` is `<collection>` or `<collection>/<id>` (the id's scope becomes the issue's area and owner). Local checkout: queued for `flock-mcp gaps`; remote: dedupe against open `undocumented` issues, bump or open, spool if the tracker is unreachable |
| `explore(target)` | `<collection>`: front door (description, state, curated pointers from `knowledge/_overview.md`, id `00000`); `<collection>/<id>`: a memory with its sections and links as refs, or one section |
| `explore_collections()` | alias, source, descriptions, direction, index commit, pending reports |
| `sync(collection?)` | pull and rebuild now, returning the refs added or changed; push pending reports |
| `add(collection, source, description?)` | bind one more collection for this session |

`search_memories`, `get_memory`, `log_miss`, `list_gaps` remain one release as deprecated shims.
The question log is itself a collection, alias `log`: `search("log", …)` finds what was asked before.

## Command line

```
flock-mcp --collection example=duckdblabs/example-knowledge         # the MCP server (serve is implied)
flock-mcp init <path> [--name N --repo O/R --description D]           # scaffold a collection
flock-mcp index build <path> --out index/memories.duckdb              # what serve does on the fly; CI runs it
flock-mcp search --collection example=<path|owner/repo> "<question>"       # the server's search from the shell
flock-mcp gaps [file N.. --path P | drop N..]                          # queued reports of a local checkout
flock-mcp discover <org> [--write]                                     # readable collection-shaped repos, as config entries
```

`km` is the deprecated name of the same binary.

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
2. Nothing lands in `knowledge/` without a PR. The PR is the inbox; agents write issues, capture plugins open PRs.
3. Every answer PR closes an `undocumented` issue.
4. The question log never leaves the machine. Only issues do.
5. A miss is never routed into a public base by guesswork.

## Lineage

Memory layout, follow-up format, and the historian come from
[duckdblabs/ducklabs-flock](https://github.com/duckdblabs/ducklabs-flock).
Prior art reviewed 2026-11-27: nothing closes the loop; see `docs/prior-art.md`.
