"""End-to-end: launch `flock-mcp --collection kb=<path>` over stdio and exercise the v2 tools plus the v1 shims.
Run: FLOCK_MCP_DRY_RUN=1 uv run python -I tests/test_e2e_stdio.py <collection-path>"""
import asyncio, json, os, sys, tempfile, time
from pathlib import Path
from mcp import Client
from mcp.client.stdio import StdioServerParameters

def val(r):
    v = r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)
    return v.get("result", v) if isinstance(v, dict) else v

V2 = {"search", "report", "explore", "explore_collections", "sync", "add"}
V1 = {"search_memories", "get_memory", "log_miss", "list_gaps"}

async def main(base):
    logdir = tempfile.mkdtemp(prefix="flock-log-")
    exe = os.environ.get("FLOCK_MCP_EXE") or str(Path(sys.executable).parent / "flock-mcp")
    params = StdioServerParameters(command=exe, args=["--collection", f"kb={base}"],
                                   env={**os.environ, "FLOCK_MCP_DRY_RUN": "1", "FLOCK_MCP_LOG_DIR": logdir})
    async with Client(params) as c:
        tools = await c.list_tools()
        names = {t.name for t in tools.tools}
        assert names == V2 | V1, names
        # search: one collection, refs, paging fields, total order
        r = val(await c.call_tool("search", {"collection": "kb", "query": "credential chain profile lookup", "limit": 3}))
        assert r["hits"] and not ({"score", "coverage", "lexical", "similarity", "fused", "picked_at"} & set(r["hits"][0])), r["hits"][0].keys()
        assert r["collection"] == "kb" and r["hits"] and "is_miss" not in r, r
        refs = [h["ref"] for h in r["hits"]]
        assert all(x.startswith("kb/") for x in refs) and "kb/fk4z1" in refs, refs
        assert r["total"] >= 3 and r["offset"] == 0 and r["limit"] == 3 and r["index"], {k: r[k] for k in ("total", "offset", "limit", "index")}
        r2 = val(await c.call_tool("search", {"collection": "kb", "query": "credential chain profile lookup", "limit": 2, "offset": 1}))
        assert [h["ref"] for h in r2["hits"]] == refs[1:3], (refs, [h["ref"] for h in r2["hits"]])
        assert r2["next_offset"] in (3, None)
        # parallel tool calls (a client fans out) share one DuckDB connection per collection: the server serialises
        # them; without that DuckDB refuses the second call ("connection is busy with another call")
        for _ in range(3):
            rs = await asyncio.gather(c.call_tool("search", {"collection": "kb", "query": "credential chain profile lookup"}),
                                      c.call_tool("explore_collections", {}),
                                      c.call_tool("explore", {"target": "kb/fk4z1"}),
                                      c.call_tool("search", {"collection": "kb", "query": "how do I run the tests"}))
            assert not any(x.is_error for x in rs), [x.content[0].text for x in rs if x.is_error]
        m = val(await c.call_tool("search", {"collection": "kb", "query": "zzzqqq xqzvvk gibberishqq"}))
        # BM25 has nothing for gibberish; with a model installed the cosine leg still proposes neighbours (by design,
        # reading more is cheap), so only the shape is fixed here: no numbers, no is_miss, total consistent
        assert "is_miss" not in m and m["total"] >= len(m["hits"]), m
        assert not any({"score", "fused", "similarity"} & set(h) for h in m["hits"]), m["hits"]
        u = val(await c.call_tool("search", {"collection": "nope", "query": "x"}))
        assert "unknown collection" in u["error"], u
        # explore: file, section, root, collections
        f = val(await c.call_tool("explore", {"target": "kb/fk4z1"}))
        assert f["ref"] == "kb/fk4z1" and f["markdown"].startswith("---\nid: fk4z1") and "sections" in f, list(f)
        assert all(s["ref"].startswith("kb/") for s in f["sections"]) and all(l.startswith("kb/") for l in f["links"])
        if f["sections"]:
            s = val(await c.call_tool("explore", {"target": f["sections"][0]["ref"]}))
            assert s["file"] == "kb/fk4z1" and s["heading"] == f["sections"][0]["heading"], s
        root = val(await c.call_tool("explore", {"target": "kb"}))
        assert root["ref"] == "kb/00000" and root["alias"] == "kb" and root["direction"] == "both" and "pointers" in root, root
        bad = val(await c.call_tool("explore", {"target": "kb/zzzzz"}))
        assert "error" in bad
        pt = val(await c.call_tool("explore", {"target": "kb/git/duckdb"}))
        assert "not addressable" in pt["error"], pt
        cols = val(await c.call_tool("explore_collections", {}))
        assert [x["alias"] for x in cols] == ["kb", "log"] and cols[0]["pending"] == 0, cols
        # report: queue mode for a path collection; anchored target gives area
        rep = val(await c.call_tool("report", {"target": "kb/fk4z1", "question": "zzzqqq xqzvvk gibberishqq", "where_looked": "nowhere"}))
        assert rep["action"] == "queued" and rep["collection"] == "kb" and rep["pending"] == 1, rep
        rep0 = val(await c.call_tool("report", {"target": "kb", "question": "another gap"}))
        assert rep0["action"] == "queued" and rep0["pending"] == 2, rep0
        assert "error" in val(await c.call_tool("report", {"target": "kb/zzzzz", "question": "x"}))
        # sync: path collection, nothing moved
        sy = val(await c.call_tool("sync", {"collection": "kb"}))
        assert sy[0]["alias"] == "kb" and sy[0]["rebuilt"] is False and sy[0]["index_before"] == sy[0]["index_after"], sy
        # add: alias in use, same source twice, bogus source
        assert "already bound" in val(await c.call_tool("add", {"collection": "kb", "source": base}))["error"]
        dup = val(await c.call_tool("add", {"collection": "kb2", "source": base}))
        assert "already bound as 'kb'" in dup["error"], dup
        bogus = val(await c.call_tool("add", {"collection": "x", "source": tempfile.mkdtemp()}))
        assert "not a collection" in bogus["error"], bogus
        # log collection: search over this session's rows
        lg = val(await c.call_tool("search", {"collection": "log", "query": "credential chain"}))
        assert lg["collection"] == "log" and lg["hits"] and lg["hits"][0]["ref"].startswith("log/"), lg
        # v1 shims still answer
        old = val(await c.call_tool("search_memories", {"query": "credential chain profile lookup", "limit": 3}))
        assert "fk4z1" in [h["cite"] for h in old["hits"]] and old["deprecated"], old
        g = val(await c.call_tool("get_memory", {"id_or_path": "fk4z1"}))
        assert g["ref"] == "kb/fk4z1" and g["deprecated"]
        lm = val(await c.call_tool("log_miss", {"question": "zzzqqq xqzvvk gibberishqq", "area": "git/duckdb/duckdb"}))
        assert lm["action"] == "queued" and lm["deprecated"], lm
    rows = [json.loads(l) for p in Path(logdir).rglob("*.ndjson") for l in p.read_text().splitlines()]
    tools_logged = sorted({r["tool"] for r in rows})
    assert tools_logged == ["explore", "report", "search", "search_memories"], tools_logged   # log_miss logs as report
    assert all(r.get("id") for r in rows), "rows need ids"
    # deferred load: a server whose collection cannot be cloned still answers initialize at once, and every tool
    # call reports the load error instead of the process dying (MCP clients drop a server that is slow to initialize)
    t0 = time.time()
    bad = StdioServerParameters(command=exe, args=["--collection", "kb=nonexistent-owner-zz/nonexistent-repo-zz"],
                                env={**os.environ, "FLOCK_MCP_DRY_RUN": "1", "FLOCK_MCP_LOG_DIR": logdir, "FLOCK_MCP_NO_FETCH": "1"})
    async with Client(bad) as c2:
        assert time.time() - t0 < 20, time.time() - t0
        err = val(await c2.call_tool("search", {"collection": "kb", "query": "x"}))
        assert "failed to load" in err.get("error", ""), err
    print(f"OK: {len(names)} tools, {len(rows)} log rows, client={rows[0]['client']}, alias={rows[0]['alias']}")

asyncio.run(main(sys.argv[1]))
