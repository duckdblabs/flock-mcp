"""End-to-end: launch `flock-mcp --base <path>` as a subprocess over stdio and exercise the tools.
Run: FLOCK_MCP_DRY_RUN=1 .venv/bin/python -I tests/test_e2e_stdio.py <base-path>"""
import asyncio, json, os, sys, tempfile
from pathlib import Path
from mcp import Client
from mcp.client.stdio import StdioServerParameters

def val(r):
    v = r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)
    return v.get("result", v) if isinstance(v, dict) else v

async def main(base):
    logdir = tempfile.mkdtemp(prefix="flock-log-")
    exe = os.environ.get("FLOCK_MCP_EXE") or str(Path(sys.executable).parent / "flock-mcp")
    params = StdioServerParameters(command=exe, args=["--base", base, "--scope", "git/duckdb/duckdb-httpfs"],
                                   env={**os.environ, "FLOCK_MCP_DRY_RUN": "1", "FLOCK_MCP_LOG_DIR": logdir})
    async with Client(params) as c:
        tools = await c.list_tools()
        names = [t.name for t in tools.tools]
        assert names == ["search_memories", "get_memory", "log_miss", "list_gaps"], names
        r = val(await c.call_tool("search_memories", {"query": "credential chain profile lookup", "limit": 3}))
        # The base grows: a newer, deeper credential-chain topic may outrank the gotchas file, so pin the
        # area and the presence of the known answer, not the exact top hit.
        assert r["hits"] and r["hits"][0]["path"].startswith("git/duckdb/duckdb-aws/"), r["hits"][:1]
        assert "fk4z1" in [h["cite"] for h in r["hits"]], [h["cite"] for h in r["hits"]]
        assert r["is_miss"] is False
        g = val(await c.call_tool("get_memory", {"id_or_path": "fk4z1"}))
        assert g["markdown"].startswith("---\nid: fk4z1"), g["markdown"][:40]
        m = val(await c.call_tool("search_memories", {"query": "zzzqqq nonexistent gibberish"}))
        assert m["is_miss"] is True and all(h["score"] < m["miss_threshold"] for h in m["hits"])
        lm = val(await c.call_tool("log_miss", {"question": "zzzqqq nonexistent gibberish", "area": "git/duckdb/duckdb"}))
        assert lm["action"] == "queued" and lm["base"] == "ducklabs-code-knowledge-base", lm   # local path => queue mode
        res = await c.read_resource("knowledge://boot/git|duckdb|duckdb-httpfs")
        text = res.contents[0].text
        assert "[teb0h]" in text, text[:100]
        bases = json.loads((await c.read_resource("knowledge://bases")).contents[0].text)
        assert bases[0]["name"] == "ducklabs-code-knowledge-base"
        print("client saw clientInfo via server? rows:")
    rows = [json.loads(l) for p in Path(logdir).rglob("*.ndjson") for l in p.read_text().splitlines()]
    assert len(rows) == 4, rows
    print(f"OK: {len(names)} tools, {len(rows)} log rows, client={rows[0]['client']}, alias={rows[0]['alias']}")

asyncio.run(main(sys.argv[1]))
