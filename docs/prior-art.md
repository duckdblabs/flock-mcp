# Prior art (checked 2026-11-27)

Nothing closes the loop: agent misses → owned issue → PR-reviewed memory → same index to agents.

| project | has | lacks |
|---|---|---|
| MarcusJellinghaus/q-and-a-agent | same idea, GitHub issues for unanswered agent questions | README only, abandoned 2026-04 |
| zavora-ai/mcp-knowledge-base | failed searches tracked as gaps, feedback boosts ranking | own store, no owners, no tracker |
| panuhen/recall | shared markdown KB over MCP, owner + review_every, health page | Postgres, no miss signal |
| Asun28/llm-wiki-flywheel | compiled wiki, coverage-based gap suggestions | gaps not from questions, no escalation |
| kapa.ai, Inkeep | unanswered-question analytics on docs sites | SaaS, not git, not MCP-first |
| MindCraft (Amazon) | memories, PENDING review, decay, MCP | no gap→task, internal only |
| Claude-Session-Miner, agent-knowledge, total-recall | transcript mining like flock's historian | no retrieval loop |

Borrow: zavora's gap/feedback primitives; recall's health page for the digest.
