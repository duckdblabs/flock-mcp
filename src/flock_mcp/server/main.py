"""flock-mcp serve: MCP server over one or more collections, stdio. Contract: docs/contracts/tools.md.

  flock-mcp serve [--collection ALIAS=SOURCE ...] [--scope PREFIX]
  flock-mcp --collection example=./example                           (serve is the default)

Tools: search, report, explore, explore_collections, sync, add. The v1 names (search_memories,
get_memory, log_miss, list_gaps) remain for one release as deprecated shims.
"""
import argparse, re, sys, threading, time, uuid
from mcp.server.mcpserver import MCPServer, Context
from . import collections as C, tracker as T
from .. import log as L, ids as idmod
from ..indexer import query as Q

ROOT = idmod.ROOT_ID
LINK_RE = re.compile(r"\[\[([0-9a-z]{5})\]\]")
MAX_LIMIT = 50

def parse_target(target: str) -> tuple[str, str]:
    """'alias' | 'alias/' | 'alias/id' -> (alias, id); bare alias means the root node 00000."""
    target = (target or "").strip().strip("/")
    if not target:
        raise ValueError("target is required: <collection> or <collection>/<id>")
    alias, _, rest = target.partition("/")
    if "/" in rest:
        raise ValueError(f"{target!r}: targets are <collection>/<id>; paths and prefixes are not addressable")
    return alias, (rest or ROOT)

def build_server(specs, default_scope=None, ready_wait: float = 5.0) -> MCPServer:
    # Collections load in the background: cloning, pulling and (re)indexing can take a minute on a first start
    # and MCP clients drop a server that does not answer `initialize` within seconds. Tool calls wait for the
    # load; if it failed, every tool returns that error instead of the server dying.
    reg: dict[str, C.Collection] = {}
    logc: C.LogCollection = C.LogCollection()
    READY = threading.Event()
    load_error: list[str] = []

    def _load():
        nonlocal logc
        try:
            cols, lc = C.load_collections(specs)
            reg.update({c.alias: c for c in cols}); logc = lc
        except Exception as e:
            load_error.append(f"{type(e).__name__}: {e}")
            print(f"flock-mcp: collections failed to load: {e}", file=sys.stderr)
        finally:
            READY.set()
    threading.Thread(target=_load, name="flock-mcp-load", daemon=True).start()
    READY.wait(ready_wait)             # a warm start is done by now and the instructions can list the collections
    session = uuid.uuid4().hex[:8]
    alias_user = T.whoami()
    opened_this_session: set = set()

    def _instructions():
        lines = ["Curated, human-reviewed team knowledge about the codebases in scope, served as collections. "
                 "Call search FIRST for any question about how the code works, why it is designed that way, what a "
                 "concept means here, where something lives, how to build/test/debug it, or what broke before. It is one "
                 "cheap call; grep and reading code come after. Every hit carries a ref `<collection>/<id>`: pass it to "
                 "explore for the full text, cite the bare id like [k7qxm] in prose. Judge the hits yourself (score and "
                 "coverage are hints, not a verdict): when they do not answer the question, answer from the code, then call "
                 "report once on that collection with your partial answer so the gap gets documented. "
                 "explore(<collection>) is a collection's front door; explore_collections() lists what is bound."]
        if READY.is_set() and not load_error:
            lines.append("Collections bound in this server:")
            for c in list(reg.values()) + [logc]:
                d = c.local_description or c.description or ""
                lines.append(f"- `{c.alias}` ({c.direction}): {d}")
        else:
            lines.append("Collections are still loading (first start clones and indexes them); explore_collections() lists them once ready.")
        return "\n".join(lines)

    server = MCPServer("knowledge", instructions=_instructions())

    def _client(ctx):
        try:
            p = ctx.session.client_params
            ci = getattr(p, "client_info", None) or getattr(p, "clientInfo", None)
            return f"{ci.name}/{ci.version}" if ci else "unknown"
        except Exception:
            return "unknown"

    def _col(alias: str) -> C.Collection:
        C.apply_pending(list(reg.values()))     # a background model fetch finished: switch to hybrid search now
        if alias not in reg:
            raise ValueError(f"unknown collection {alias!r}; bound: {sorted(reg) + [logc.alias]}")
        return reg[alias]

    # One DuckDB connection per collection is shared by every tool call, and the MCP layer runs sync tools on a
    # thread pool, so two calls arriving together (a client's parallel tool calls) would hit the same connection;
    # DuckDB refuses that ("connection is busy with another call") instead of waiting. Tool work is milliseconds
    # (the one exception is the first index build), so every call simply takes this lock. The background refresh
    # loop takes it too because it swaps connections.
    LOCK = threading.RLock()

    def _safe(fn):
        """Tool errors go back as {"error": ...}: the MCP layer hides exception text behind a generic message."""
        import functools
        @functools.wraps(fn)
        def w(*a, **k):
            READY.wait()
            if load_error:
                return {"error": f"collections failed to load: {load_error[0]}"}
            with LOCK:
                try:
                    return fn(*a, **k)
                except ValueError as e:
                    return {"error": str(e)}
        return w

    def _row(alias, ctx, **kw):
        L.write_row(alias, dict(alias=alias_user, session=session, client=_client(ctx), **kw))

    def _refs(alias, text):
        return LINK_RE.sub(lambda m: f"[[{alias}/{m.group(1)}]]", text or "")

    NUMERIC = ("score", "coverage", "lexical", "similarity", "fused", "picked_at")

    def _hit(c, h):
        """Shape a hit for the agent: a ref and the text, no numbers. The order already encodes the server's
        judgement; a per-hit score invites over-trust in the top one (decided 2026-12-28, docs/contracts/tools.md)."""
        h["ref"] = f"{c.alias}/{h['file_id'] if not h['position'] else h['sid']}"
        h["last_verified"] = str(h["last_verified"]) if h["last_verified"] else None
        for k in ("file_id", "sid", "scope", *NUMERIC):
            h.pop(k, None)
        return h

    # ---- v2 tools ------------------------------------------------------------------------------

    @server.tool(description="Search one collection of curated team knowledge (internals, design decisions, conventions, "
                             "gotchas, build/test recipes, history). Use before grep or reading code for any 'what is / how "
                             "does / why / where / how do I' question. Returns up to `limit` sections (default 8) in the server's "
                             "order of likely relevance: the best overall match first, then the best match on wording alone, then "
                             "the best match on meaning alone, then the rest overall. No scores are returned on purpose: read "
                             "every snippet and judge each on its text; the order is a hint, not a verdict. Each hit has a ref "
                             "<collection>/<id> for explore; the page carries index (the collection's commit), total and "
                             "next_offset for paging (best effort: a background sync may shift pages). `kind` narrows by "
                             "memory kind. Searching `log` searches this machine's own question log.")
    @_safe
    def search(collection: str, query: str, kind: str | None = None, limit: int = 8, offset: int = 0,
               ctx: Context = None) -> dict:
        limit = max(1, min(int(limit), MAX_LIMIT)); offset = max(0, int(offset))
        if collection == logc.alias:
            page = L.search_rows(query, limit=limit, offset=offset)
            for h in page["hits"]:
                h["ref"] = f"{logc.alias}/{h.pop('rid')}"
            return {**page, "collection": logc.alias, "index": None}
        c = _col(collection)
        page = Q.search_page(c.con, query, kind=kind, limit=limit, offset=offset, embedder=C.EMBEDDER, fusion=C.FUSION)
        raw = page["hits"]
        top_score = (raw[0]["score"] * raw[0]["coverage"]) if raw and raw[0].get("score") is not None else None   # log only
        hits = [_hit(c, h) for h in raw]
        _row(c.alias, ctx, tool="search", question=query, prefix=kind, hits=len(hits),
             top_score=top_score, top_id=hits[0]["ref"].split("/")[1] if hits else None)
        return {"collection": c.alias, "hits": hits, "index": c.sha(), "offset": offset, "limit": limit, "total": page["total"], "next_offset": page["next_offset"]}

    def _report(c, question, where_looked, partial_answer, area, memory, owner, ctx) -> dict:
        repo = c.repo
        thr = c.config.get("thresholds", {}).get("dedupe_sim", 0.5)
        pa = L.redact(partial_answer, c.config.get("redact", {}).get("patterns", []))
        base_row = dict(tool="report", question=question, prefix=area or None, hits=0, top_score=None,
                        top_id=memory, partial_answer=pa)
        if c.gaps_mode == "queue" or not repo:
            _row(c.alias, ctx, matched_issue=None, **base_row)
            return {"action": "queued", "collection": c.alias, "pending": c.pending(),
                    "note": "this collection is a local checkout: reports are queued locally. Review with `flock-mcp gaps`, file with `flock-mcp gaps file N`."}
        try:
            dup = T.find_duplicate(repo, question, thr)
            if dup:
                res = T.bump_issue(repo, dup, question, alias_user, where_looked)
                action, num = "bumped", dup["number"]
            elif c.alias in opened_this_session:
                return {"action": "rate-limited", "collection": c.alias,
                        "note": "one new issue per collection per session; comment on an existing one instead"}
            else:
                owner = owner or T.codeowner(c.path, area or "") or c.config.get("people", {}).get("lead")
                body = T.issue_body(question, c.name, area, owner, where_looked, pa, alias_user, memory=memory)
                res = T.create_issue(repo, f"undocumented: {question[:80]}", body, owner)
                opened_this_session.add(c.alias); action, num = "opened", None
        except Exception as e:   # gh not logged in, no network: spool it, never crash the session
            msg = getattr(e, "stderr", None) or str(e)
            C.spool_add(c.alias, dict(question=question, where_looked=where_looked, partial_answer=pa, area=area,
                                      memory=memory, owner=owner, ts=time.time()))
            _row(c.alias, ctx, matched_issue="failed", **base_row)
            return {"action": "pending", "collection": c.alias, "repo": repo, "error": str(msg).strip()[:400],
                    "pending": c.pending(),
                    "note": "the tracker was unreachable; the report is spooled and retried by sync or the background flush. Tell the user the issue was NOT filed yet."}
        _row(c.alias, ctx, matched_issue=num, **base_row)
        return {"action": action, "collection": c.alias, "issue": res, "repo": repo}

    @server.tool(description="Report what a collection could not answer, or a memory that is wrong or stale. target is "
                             "<collection> (gap with no anchor) or <collection>/<id> (the nearest hit, the area's overview, "
                             "or the memory being corrected; its scope becomes the issue's area and owner). Dedupes against "
                             "open 'undocumented' issues, then bumps one or opens a new one assigned to the owner. Include "
                             "where you looked and your best partial answer. Never include secrets.")
    @_safe
    def report(target: str, question: str, where_looked: str = "", partial_answer: str = "", ctx: Context = None) -> dict:
        alias, i = parse_target(target)
        if alias == logc.alias:
            return {"error": "the log is not a knowledge collection; report against the collection the question was about"}
        c = _col(alias)
        area = memory = owner = None
        if i != ROOT:
            r = Q.resolve(c.con, i)
            if r is None:
                return {"error": f"{target!r} not found"}
            area = r.get("scope") if r.get("scope") not in (None, ".") else None
            owner = r.get("owner") or None
            if r.get("file_kind") != "overview":
                memory = i
        return _report(c, question, where_looked, partial_answer, area, memory, owner, ctx)

    def _node_file(c, r):
        text = (c.path / idmod.ITEMS_DIR / r["path"]).read_text()
        secs = Q.file_sections(c.con, r["file_id"])
        links = list(dict.fromkeys(LINK_RE.findall(text)))     # document order: the overview's order is the curation
        return {"ref": f"{c.alias}/{r['file_id']}", "collection": c.alias, "kind": r.get("file_kind"), "title": r.get("title"),
                "path": r["path"], "owner": r.get("owner"), "last_verified": str(r["last_verified"]) if r.get("last_verified") else None,
                "sections": [{"ref": f"{c.alias}/{s['sid']}", "heading": s["heading"]} for s in secs],
                "links": [f"{c.alias}/{l}" for l in links], "markdown": _refs(c.alias, text)}

    @server.tool(description="Open a node by ref. <collection> or <collection>/00000: the collection's front door "
                             "(description, state, a few curated entry refs). <collection>/<id>: a memory (full markdown, "
                             "its sections and links as refs) or one section. Follow [[<collection>/<id>]] links in the text "
                             "with further explore calls. No path or prefix addressing.")
    @_safe
    def explore(target: str, ctx: Context = None) -> dict:
        alias, i = parse_target(target)
        if alias == logc.alias:
            if i == ROOT:
                return {**logc.record(), "hint": "search('log', ...) finds past questions; explore('log/<id>') opens one row"}
            r = L.row(i)
            return {"ref": f"{logc.alias}/{i}", **r} if r else {"error": f"{target!r} not found"}
        c = _col(alias)
        r = Q.resolve(c.con, i)
        if i == ROOT:
            node = {**c.record(), "ref": f"{c.alias}/{ROOT}"}
            if r:
                f = _node_file(c, r)
                node.update(title=f["title"], markdown=f["markdown"], pointers=f["links"])
            else:
                node.update(pointers=[], hint="no root overview (collection/_overview.md with id 00000) yet; use search")
            return node
        if r is None:
            return {"error": f"{target!r} not found in {c.alias}"}
        _row(c.alias, ctx, tool="explore", question=target, hits=1, top_score=None, top_id=i)
        if r["resolves_as"] == "section":
            return {"ref": f"{c.alias}/{i}", "collection": c.alias, "file": f"{c.alias}/{r['file_id']}", "title": r.get("title"),
                    "heading": r.get("heading"), "position": r.get("position"), "markdown": _refs(c.alias, r.get("body"))}
        return _node_file(c, r)

    @server.tool(description="List the collections bound in this server: alias, source, descriptions, direction "
                             "(pull/push/both), index commit, pending reports. explore(<alias>) opens one.")
    @_safe
    def explore_collections(ctx: Context = None) -> list[dict]:
        return [c.record() for c in reg.values()] + [logc.record()]

    def _flush(c) -> dict:
        items, kept, filed = C.spool_items(c.alias), [], 0
        for it in items:
            try:
                dup = T.find_duplicate(c.repo, it["question"], c.config.get("thresholds", {}).get("dedupe_sim", 0.5))
                if dup:
                    T.bump_issue(c.repo, dup, it["question"], alias_user, it.get("where_looked"))
                else:
                    owner = it.get("owner") or T.codeowner(c.path, it.get("area") or "") or c.config.get("people", {}).get("lead")
                    body = T.issue_body(it["question"], c.name, it.get("area"), owner, it.get("where_looked"),
                                        it.get("partial_answer"), alias_user, memory=it.get("memory"))
                    T.create_issue(c.repo, f"undocumented: {it['question'][:80]}", body, owner)
                filed += 1
            except Exception:
                kept.append(it)
        C.spool_replace(c.alias, kept)
        return {"pushed": filed, "pending": c.pending()}

    @server.tool(description="Sync now. pull/both collections: pull and rebuild the index if the commit moved, returning "
                             "index before/after and the refs added or changed (what is new since you last looked). "
                             "push/both: push pending reports to the tracker. No argument syncs every collection.")
    @_safe
    def sync(collection: str | None = None, ctx: Context = None) -> list[dict]:
        targets = [_col(collection)] if collection and collection != logc.alias else list(reg.values())
        out = []
        for c in targets:
            res = C.pull(c, force=True) if c.direction in ("pull", "both") else {"alias": c.alias}
            if c.direction in ("push", "both") and c.gaps_mode == "live":
                res.update(_flush(c))
            else:
                res["pending"] = c.pending()
            out.append(res)
        if collection == logc.alias or collection is None:
            out.append({"alias": logc.alias, "pending": logc.pending(),
                        "note": "log push is not implemented yet; rows stay on this machine" if logc.source else "no source: rows stay on this machine"})
        return out

    @server.tool(description="Bind another collection for this session under an alias. source is a path, owner/repo "
                             "(cloned with your gh login) or a git URL. Fails if the alias is in use or the source cannot "
                             "be cloned or is not a collection. Not persisted: put it in the launcher config to keep it.")
    @_safe
    def add(collection: str, source: str, description: str | None = None, ctx: Context = None) -> dict:
        if collection in reg or collection == logc.alias:
            return {"error": f"alias {collection!r} is already bound"}
        entry = C.parse_spec(f"{collection}={source}")
        if description:
            entry["description"] = description
        try:
            c = C.load_one(entry)
        except Exception as e:
            return {"error": str(e)[:400]}
        same = next((x for x in reg.values() if x.path == c.path), None)
        if same:
            c.con.close()
            return {"error": f"{source!r} is already bound as {same.alias!r}", "alias": same.alias}
        reg[c.alias] = c
        return c.record()

    # ---- v1 shims (deprecated, one release) -----------------------------------------------------

    def _dep(name):
        return f"DEPRECATED ({name}): use the v2 tools; see docs/contracts/tools.md"

    @server.tool(description="DEPRECATED, use search(collection, query). Searches every bound collection.")
    @_safe
    def search_memories(query: str, base: str | None = None, prefix: str | None = None, kind: str | None = None,
                        scope: str | None = None, limit: int = 8, ctx: Context = None) -> dict:
        targets = [_col(base)] if base else list(reg.values())
        hits = []
        for c in targets:
            for h in Q.search(c.con, query, prefix=prefix, kind=kind, caller_scope=scope or default_scope, limit=limit):
                h["base"] = c.alias; h["cite"] = h["file_id"] if not h["position"] else h["sid"]
                h["ref"] = f"{c.alias}/{h['cite']}"
                h["last_verified"] = str(h["last_verified"]) if h["last_verified"] else None
                hits.append(h)
        hits.sort(key=lambda h: (-h["score"], h["base"], h["path"], h["position"])); hits = hits[:limit]
        top = hits[0] if hits else None
        _row(top["base"] if top else (base or (targets[0].alias if targets else "none")), ctx, tool="search_memories", question=query,
             prefix=prefix, hits=len(hits), top_score=(top["score"] * top["coverage"]) if top else None, top_id=top["cite"] if top else None)
        return {"hits": hits, "bases_searched": [c.alias for c in targets], "deprecated": _dep("search_memories")}

    @server.tool(description="DEPRECATED, use explore(<collection>/<id>).")
    @_safe
    def get_memory(id_or_path: str, base: str | None = None, ctx: Context = None) -> dict:
        for c in ([_col(base)] if base else list(reg.values())):
            r = Q.resolve(c.con, id_or_path)
            if r is None:
                row = c.con.execute("SELECT id FROM files WHERE path = ?", [id_or_path.removeprefix(idmod.ITEMS_DIR + "/")]).fetchone()
                r = Q.resolve(c.con, row[0]) if row else None
            if r:
                out = explore(f"{c.alias}/{r['id']}", ctx)
                return {**out, "base": c.alias, "deprecated": _dep("get_memory")}
        return {"error": f"{id_or_path!r} not found"}

    @server.tool(description="DEPRECATED, use report(<collection>[/<id>], question, ...).")
    @_safe
    def log_miss(question: str, where_looked: str = "", partial_answer: str = "", area: str = "",
                 base: str | None = None, ctx: Context = None) -> dict:
        if base is None:
            best, best_s = None, -1.0
            for c in reg.values():
                hs = Q.search(c.con, question, limit=1)
                s = hs[0]["score"] if hs else 0.0
                if s > best_s:
                    best, best_s = c, s
            if best is None or (best.visibility == "public" and best_s <= 0):
                return {"error": "cannot pick a collection for this miss; use report(<collection>, ...)", "collections": sorted(reg)}
            c = best
        else:
            c = _col(base)
        out = _report(c, question, where_looked, partial_answer, area or None, None, None, ctx)
        return {**out, "deprecated": _dep("log_miss")}

    @server.tool(description="DEPRECATED: open 'undocumented' issues sorted by how often they were asked.")
    @_safe
    def list_gaps(base: str | None = None, limit: int = 20, ctx: Context = None) -> list[dict]:
        out = []
        for c in ([_col(base)] if base else list(reg.values())):
            if not c.repo:
                continue
            for i in T.open_gaps(c.repo, limit):
                out.append({"collection": c.alias, "number": i["number"], "title": i["title"], "asked": i["asked"],
                            "assignees": [a.get("login") for a in i.get("assignees", [])], "url": i.get("url")})
        return sorted(out, key=lambda i: -i["asked"])[:limit]

    # ---- background: pull and rebuild pull/both collections, flush push ones ----------------------
    def _loop():
        READY.wait()
        while True:
            time.sleep(300)
            for c in list(reg.values()):
                try:
                    with LOCK:
                        if c.direction in ("pull", "both"):
                            C.pull(c)
                        if c.direction in ("push", "both") and c.gaps_mode == "live" and C.spool_items(c.alias):
                            _flush(c)
                except Exception as e:
                    print(f"background {c.alias}: {e}", file=sys.stderr)
    threading.Thread(target=_loop, daemon=True).start()
    return server

def run(argv=None):
    ap = argparse.ArgumentParser(prog="flock-mcp serve", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--collection", action="append", metavar="ALIAS=SOURCE",
                    help="path, owner/repo or git URL, optionally prefixed with an alias; repeatable. Default: config file")
    ap.add_argument("--base", action="append", help="deprecated spelling of --collection (alias = the base's name)")
    ap.add_argument("--scope", help="default caller scope for the deprecated search_memories ranking")
    a = ap.parse_args(argv)
    specs = (a.collection or []) + (a.base or [])
    build_server(specs or None, a.scope).run("stdio")

if __name__ == "__main__":
    run()
