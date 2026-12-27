"""The README walkthrough, executed: create a collection, add a memory, index it strictly, serve it over
stdio, search / explore / report, see the report in the queue, edit and sync. Everything in a temp dir;
no GitHub, no network. Run: uv run python -I tests/test_walkthrough.py"""
import asyncio, json, os, subprocess, sys, tempfile
from pathlib import Path
from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
EXE = os.environ.get("FLOCK_MCP_EXE") or str(Path(sys.executable).parent / "flock-mcp")

def val(r):
    v = r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)
    return v.get("result", v) if isinstance(v, dict) else v

def sh(*args, env=None):
    r = subprocess.run([EXE, *args], capture_output=True, text=True, env={**os.environ, **(env or {})})
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout

async def main():
    work = Path(tempfile.mkdtemp(prefix="flock-walk-")); col = work / "example-knowledge"
    state = work / "state"; env = {"FLOCK_MCP_LOG_DIR": str(state / "log"), "FLOCK_MCP_DRY_RUN": "1",
                                   "HOME": str(work)}   # HOME: the cache and config of this run stay in the temp dir
    # 1. create
    out = sh("init", str(col), "--name", "example", "--repo", "your-org/example-knowledge",
             "--description", "an example collection", "--lead", "@you", env=env)
    assert "wrote config.toml" in out and "wrote collection/_overview.md" in out, out
    subprocess.run(["git", "-C", str(col), "add", "-A"], check=True); subprocess.run(["git", "-C", str(col), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "scaffold"], check=True)
    # 2. one memory, linked from the root overview
    out = sh("new", str(col), "testing/run-the-tests", "--kind", "testing", "--title", "Running the test suite", "--owner", "@you", env=env)
    mid = out.split("id ")[1].split()[0]
    sys.path.insert(0, str(ROOT / "src")); from flock_mcp import ids
    sid = ids.mint({mid})
    p = col / "collection" / "testing" / "run-the-tests.md"
    p.write_text(p.read_text() + f"""`make test` runs the unit tests; the slow ones need `SLOW=1`.

## Flaky tests {{#{sid}}}
`test_clock_skew` fails when the host clock jumps; rerun once before investigating.
""")
    ov = col / "collection" / "_overview.md"
    ov.write_text(ov.read_text().replace("- (none yet)", f"- [[{mid}]] how to run the tests"))
    # BM25 scores grow with the corpus: two files cannot reach the 3.0 floor calibrated on 300. A young
    # collection lowers miss_score in its own config.toml and raises it as it grows.
    cfg = col / "config.toml"; cfg.write_text(cfg.read_text().replace("miss_score     = 3.0", "miss_score     = 0.5"))
    # 3. the checks, then the strict index build
    out = sh("ids", "check", str(col), env=env)
    assert out.startswith("ok: 3 ids"), out
    minted = sh("ids", "mint", str(col), env=env).strip()
    assert len(minted) == 5 and minted not in (mid, sid, "00000"), minted
    out = sh("index", "build", str(col), "--out", str(work / "k.duckdb"), env=env)
    assert "(2 files, 3 sections)" in out, out
    # 4. serve and use it
    params = StdioServerParameters(command=EXE, args=["--collection", f"example={col}"], env={**os.environ, **env})
    async with Client(params) as c:
        front = val(await c.call_tool("explore", {"target": "example"}))
        assert front["pointers"] == [f"example/{mid}"] and front["description"] == "an example collection", front
        r = val(await c.call_tool("search", {"collection": "example", "query": "how do I run the slow tests"}))
        assert r["hits"] and r["hits"][0]["ref"] == f"example/{mid}" and r["is_miss"] is False, r["hits"][:1]
        m = val(await c.call_tool("explore", {"target": r["hits"][0]["ref"]}))
        assert m["sections"] == [{"ref": f"example/{sid}", "heading": "Flaky tests"}] and m["title"] == "Running the test suite", m
        s = val(await c.call_tool("explore", {"target": f"example/{sid}"}))
        assert "clock jumps" in s["markdown"] and s["file"] == f"example/{mid}", s
        miss = val(await c.call_tool("search", {"collection": "example", "query": "zzqx deployment rollback"}))
        assert miss["is_miss"] is True
        rep = val(await c.call_tool("report", {"target": f"example/{mid}", "question": "how do I roll back a deployment",
                                                "where_looked": "search: miss; README has no section"}))
        assert rep["action"] == "queued" and rep["pending"] == 1, rep      # path collection: queued, not filed
        before = val(await c.call_tool("sync", {"collection": "example"}))[0]
        assert before["rebuilt"] is False
        # 5. edit a memory in the working tree: sync sees it (no commit needed) and names the changed ref
        p = col / "collection" / "testing" / "run-the-tests.md"
        p.write_text(p.read_text().replace("rerun once", "rerun twice"))
        after = val(await c.call_tool("sync", {"collection": "example"}))[0]
        assert after["rebuilt"] is True and after["index_before"] != after["index_after"], after
        # changed refs come from `git diff` between commits; a dirty tree shows as a new index key instead
        s2 = val(await c.call_tool("explore", {"target": f"example/{sid}"}))
        assert "rerun twice" in s2["markdown"]
        cols = val(await c.call_tool("explore_collections", {}))
        assert [x["alias"] for x in cols] == ["example", "log"] and cols[0]["pending"] == 1
    # 6. the queued report is visible from the shell
    out = sh("gaps", "--collection", "example", env=env)
    assert "roll back a deployment" in out, out
    # 7. the collection shipped in this repo serves the same way
    params = StdioServerParameters(command=EXE, args=["--collection", f"example={ROOT / 'example'}"], env={**os.environ, **env})
    async with Client(params) as c:
        front = val(await c.call_tool("explore", {"target": "example"}))
        assert len(front["pointers"]) == 5 and "flock-mcp itself" in front["description"], front
        r = val(await c.call_tool("search", {"collection": "example", "query": "how do I cite a hit in prose"}))
        assert r["hits"] and r["hits"][0]["path"] == "memories/refs-and-citations.md" and r["is_miss"] is False, r["hits"][:1]
    print(f"OK walkthrough in {work}")

asyncio.run(main())
