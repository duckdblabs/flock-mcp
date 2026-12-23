"""flock-mcp: MCP server over one or more knowledge bases. stdio.

  flock-mcp [--base PATH|owner/repo|URL ...] [--scope PREFIX]
"""
import argparse, sys, threading, time, uuid
from pathlib import Path
from mcp.server.mcpserver import MCPServer, Context
from . import bases as B, tracker as T
from .. import log as L
from ..indexer import query as Q

def build_server(base_args, default_scope=None) -> MCPServer:
    bases = B.load_bases(base_args)
    by_name = {b.name: b for b in bases}
    session = uuid.uuid4().hex[:8]
    alias = T.whoami()
    opened_this_session: set = set()
    server = MCPServer("knowledge", instructions=(
        "Team knowledge base of curated, human-reviewed notes about the codebases in scope: internals, design "
        "decisions, conventions, gotchas, build and test recipes, history of why things are the way they are. "
        "Call search_memories FIRST for any question about how the code works, why it is designed that way, what "
        "a concept means in this codebase, where something lives, how to build/test/debug it, or what broke before. "
        "Examples: 'what are secure views', 'how does vector size work', 'why does CI run without RTTI', 'how do I "
        "run the MinIO tests locally'. It is one cheap call; grep and reading code come after. Cite hits by id "
        "like [k7qxm]. Trust is_miss: when true, answer from code, then call log_miss once with your partial "
        "answer so the gap gets documented."))

    def _client(ctx):
        try:
            p = ctx.session.client_params
            ci = getattr(p, "client_info", None) or getattr(p, "clientInfo", None)
            return f"{ci.name}/{ci.version}" if ci else "unknown"
        except Exception:
            return "unknown"

    def _pick(base):
        if base is None:
            return bases
        if base not in by_name:
            raise ValueError(f"unknown base {base!r}; have {sorted(by_name)}")
        return [by_name[base]]

    @server.tool(description="Search curated team knowledge about the codebase: internals, design decisions, "
                             "concepts, conventions, gotchas, build/test recipes, history. Use before grep or reading "
                             "code for any 'what is / how does / why / where / how do I' question. Returns ranked "
                             "sections with ids to cite, coverage of your terms, owner, last_verified, and is_miss. "
                             "prefix narrows (e.g. git/duckdb/duckdb-httpfs); scope boosts hits near your directory.")
    def search_memories(query: str, base: str | None = None, prefix: str | None = None, kind: str | None = None,
                        scope: str | None = None, limit: int = 8, ctx: Context = None) -> dict:
        hits = []
        for b in _pick(base):
            for h in Q.search(b.con, query, prefix=prefix, kind=kind, caller_scope=scope or default_scope, limit=limit):
                h["base"] = b.name
                h["cite"] = h["file_id"] if not h["position"] else h["sid"]
                h["last_verified"] = str(h["last_verified"]) if h["last_verified"] else None
                hits.append(h)
        hits.sort(key=lambda h: -h["score"]); hits = hits[:limit]
        top = hits[0] if hits else None
        thr = min(b.config.get("thresholds", {}).get("miss_score", 3.0) for b in bases)
        mincov = min(b.config.get("thresholds", {}).get("min_coverage", 0.5) for b in bases)
        miss = Q.is_miss(hits, thr, mincov)
        L.write_row(top["base"] if top else (base or bases[0].name), dict(
            alias=alias, session=session, client=_client(ctx), tool="search_memories", question=query,
            prefix=prefix, hits=len(hits), top_score=(top["score"] * top["coverage"]) if top else None,
            top_id=top["cite"] if top else None))
        return {"hits": hits, "miss_threshold": thr, "is_miss": miss,
                "miss_rule": f"hit = top score >= {thr} AND top hit covers >= {mincov:.0%} of your content terms; coverage is per hit, judge borderline cases yourself",
                "bases_searched": [b.name for b in _pick(base)]}

    @server.tool(description="Fetch a memory by id (file or section id) or by path. Returns full markdown and metadata.")
    def get_memory(id_or_path: str, base: str | None = None, ctx: Context = None) -> dict:
        for b in _pick(base):
            r = Q.resolve(b.con, id_or_path)
            if r is None:
                row = b.con.execute("SELECT id FROM files WHERE path = ?", [id_or_path.removeprefix("knowledge/")]).fetchone()
                r = Q.resolve(b.con, row[0]) if row else None
            if r:
                text = (b.path / "knowledge" / r["path"]).read_text()
                L.write_row(b.name, dict(alias=alias, session=session, client=_client(ctx), tool="get_memory",
                                         question=id_or_path, hits=1, top_score=None, top_id=r["id"]))
                return {"base": b.name, **{k: (str(v) if k == "last_verified" else v) for k, v in r.items()}, "markdown": text}
        return {"error": f"{id_or_path!r} not found in {[b.name for b in _pick(base)]}"}

    @server.tool(description="Report a question the knowledge base could not answer. Dedupes against open "
                             "'undocumented' issues, then bumps one or opens a new issue assigned to the area owner. "
                             "Include where you looked and your best partial answer. Never include secrets.")
    def log_miss(question: str, where_looked: str = "", partial_answer: str = "", area: str = "",
                 base: str | None = None, ctx: Context = None) -> dict:
        if base is None:
            best, best_s = None, -1.0
            for b in bases:
                hs = Q.search(b.con, question, limit=1)
                s = hs[0]["score"] if hs else 0.0
                if s > best_s:
                    best, best_s = b, s
            if best is None or (best.visibility == "public" and best_s <= 0):
                return {"error": "cannot pick a base for this miss; pass base= explicitly", "bases": sorted(by_name)}
            b = best
        else:
            b = by_name[base]
        repo = b.config["base"]["repo"]
        thr = b.config.get("thresholds", {}).get("dedupe_sim", 0.5)
        pa = L.redact(partial_answer, b.config.get("redact", {}).get("patterns", []))
        if b.gaps_mode == "queue":
            L.write_row(b.name, dict(alias=alias, session=session, client=_client(ctx), tool="log_miss", question=question,
                                     prefix=area or None, hits=0, top_score=None, top_id=None, matched_issue=None, partial_answer=pa))
            return {"action": "queued", "base": b.name,
                    "note": "this base is a local checkout: misses are queued locally. Review with `flock-mcp gaps`, file with `flock-mcp gaps file N`."}
        try:
            dup = T.find_duplicate(repo, question, thr)
            if dup:
                res = T.bump_issue(repo, dup, question, alias, where_looked)
                action, num = "bumped", dup["number"]
            elif b.name in opened_this_session:
                return {"action": "rate-limited", "note": "one new issue per base per session; comment on an existing one or pass base="}
            else:
                owner = T.codeowner(b.path, area) or b.config.get("people", {}).get("lead")
                body = T.issue_body(question, b.name, area, owner, where_looked, pa, alias)
                res = T.create_issue(repo, f"undocumented: {question[:80]}", body, owner)
                opened_this_session.add(b.name); action, num = "opened", None
        except Exception as e:  # gh not logged in, repo missing, no network: never crash the session
            msg = getattr(e, "stderr", None) or str(e)
            L.write_row(b.name, dict(alias=alias, session=session, client=_client(ctx), tool="log_miss", question=question,
                                     prefix=area or None, hits=0, top_score=None, top_id=None, matched_issue="failed",
                                     partial_answer=pa))
            return {"action": "failed", "repo": repo, "error": str(msg).strip()[:400],
                    "note": "the question and partial answer were logged locally (~/.local/state/flock-mcp/log); "
                            "tell the user the issue was NOT filed, and why"}
        L.write_row(b.name, dict(alias=alias, session=session, client=_client(ctx), tool="log_miss", question=question,
                                 prefix=area or None, hits=0, top_score=None, top_id=None, matched_issue=num, partial_answer=pa))
        return {"action": action, "issue": res, "repo": repo}

    @server.tool(description="List open 'undocumented' issues (knowledge gaps) sorted by how often they were asked.")
    def list_gaps(base: str | None = None, limit: int = 20, ctx: Context = None) -> list[dict]:
        out = []
        for b in _pick(base):
            for i in T.open_gaps(b.config["base"]["repo"], limit):
                out.append({"base": b.name, "number": i["number"], "title": i["title"], "asked": i["asked"],
                            "assignees": [a.get("login") for a in i.get("assignees", [])], "url": i.get("url")})
        return sorted(out, key=lambda i: -i["asked"])[:limit]

    @server.resource("knowledge://boot/{scope}", description="Overviews along a scope path, shallowest first.")
    def boot(scope: str) -> str:
        parts = []
        for b in bases:
            for o in Q.boot(b.con, scope.replace("|", "/")):
                parts.append(f"<!-- {b.name} {o['path']} [{o['id']}] -->\n# {o['title']}\n{o['body']}\n")
        return "\n".join(parts) or f"(no overview for {scope})"

    @server.resource("knowledge://bases", description="Loaded bases and index metadata.")
    def list_bases() -> str:
        import json
        return json.dumps([{"name": b.name, "visibility": b.visibility, "profile": b.profile, "path": str(b.path),
                            **Q.stats(b.con)} for b in bases], indent=1)

    def _sync_loop():
        while True:
            time.sleep(300)
            for b in bases:
                try:
                    B.refresh(b)
                except Exception as e:
                    print(f"sync {b.name}: {e}", file=sys.stderr)
    threading.Thread(target=_sync_loop, daemon=True).start()
    return server

def run(argv=None):
    ap = argparse.ArgumentParser(prog="flock-mcp", description=__doc__)
    ap.add_argument("--base", action="append", help="path, owner/repo, or git URL; repeatable. Default: config file")
    ap.add_argument("--scope", help="default caller scope for ranking, e.g. git/duckdb/duckdb-httpfs")
    a = ap.parse_args(argv)
    build_server(a.base, a.scope).run("stdio")

if __name__ == "__main__":
    run()
