"""Search and resolution over knowledge.duckdb. Pure SQL; used by the server, the CLI, and tests."""
import duckdb, re

STOP = set("""a an the and or of to in on for with by from at as is are was were be been being do does did how what
why when where which who whom this that these those it its into about over under vs versus can could should would
will may might must i we you they me us them my our your their there here than then so if not no yes work works
working use using used get got make makes made way ways thing things mean means""".split())
TOK = re.compile(r"[a-z0-9_]{2,}")

def content_terms(q: str) -> list[str]:
    return [t for t in TOK.findall(q.lower()) if t not in STOP]

def coverage(terms: list[str], text: str) -> float:
    """Fraction of the query's content terms that occur in the hit (heading + body). Prefix match
    so 'views' covers 'view' and 'vector' covers 'vectors'."""
    if not terms:
        return 1.0
    low = text.lower()
    hit = 0
    for t in terms:
        stem = t[:-1] if len(t) > 4 and t.endswith("s") else t
        if stem in low:
            hit += 1
    return hit / len(terms)

def connect(index_path: str, read_only=True):
    con = duckdb.connect(index_path, read_only=read_only)
    try:
        con.execute("LOAD fts")
    except duckdb.Error:
        con.execute("INSTALL fts; LOAD fts")
    return con

def search(con, q: str, prefix: str | None = None, kind: str | None = None, caller_scope: str | None = None, limit=10,
           offset=0, embedder=None, fusion=None):
    """BM25 over sections, joined with file metadata. prefix narrows; caller_scope boosts hits whose
    scope shares a longer path prefix with the caller (docs/contracts/scope.md). The order is total
    (score, path, position) so pages are stable while the index is (docs/contracts/tools.md).
    With an embedder (indexer/embed.py) the first `fusion.pool` BM25 candidates are reordered by
    reciprocal rank fusion of the BM25 rank and the cosine rank; see rerank()."""
    if embedder is not None and embeddings_match(con, embedder):
        from .embed import Fusion
        fusion = fusion or Fusion()
        n = max(fusion.pool, offset + limit)
        hits = _bm25(con, q, prefix, kind, caller_scope, n, 0)
        return rerank(con, hits, embedder.embed_query(q), fusion)[offset:offset + limit]
    return _bm25(con, q, prefix, kind, caller_scope, limit, offset)

def embeddings_match(con, embedder) -> bool:
    """The index must carry embeddings from the same model the server embeds questions with; otherwise BM25 only."""
    return dict(con.execute("SELECT key, value FROM meta WHERE key = 'embed_model'").fetchall()).get("embed_model") == embedder.name

def rerank(con, hits: list[dict], qvec: list[float], fusion) -> list[dict]:
    """Reorder the first fusion.pool hits by RRF: 1/(k + bm25_rank) + weight/(k + cosine_rank), ranks 1-based
    within the pool; ties by (path, position). Hits past the pool keep their BM25 order. Only ranks enter the
    fused score, so a different machine's float noise in the cosine can flip near-ties and nothing else.
    Every hit gets `similarity` (cosine, a hint like score); `score` stays BM25."""
    if not hits:
        return hits
    sims = dict(con.execute(f"""SELECT sid, array_cosine_similarity(v, ?::FLOAT[{len(qvec)}]) FROM embeddings
                                WHERE sid IN (SELECT unnest(?::VARCHAR[]))""",
                            [qvec, [h["sid"] for h in hits]]).fetchall())
    for h in hits:
        h["similarity"] = round(float(sims.get(h["sid"], 0.0)), 3)
    pool, rest = hits[:fusion.pool], hits[fusion.pool:]
    by_cos = sorted(pool, key=lambda h: (-sims.get(h["sid"], -1.0), h["path"], h["position"]))
    crank = {h["sid"]: i + 1 for i, h in enumerate(by_cos)}
    k = fusion.rrf_k
    for i, h in enumerate(pool, 1):
        h["fused"] = round(1 / (k + i) + fusion.weight / (k + crank[h["sid"]]), 6)
    pool.sort(key=lambda h: (-h["fused"], h["path"], h["position"]))
    return pool + rest

def _bm25(con, q: str, prefix, kind, caller_scope, limit, offset):
    sql = """
    WITH scored AS (
      SELECT s.sid, s.file_id, s.heading, s.body, s.position,
             fts_main_sections.match_bm25(s.sid, ?) AS bm25
      FROM sections s
    )
    SELECT f.id AS file_id, sc.sid, f.path, f.scope, f.kind, f.owner, f.last_verified, f.title,
           sc.heading, sc.position,
           sc.body AS body,
           sc.bm25 * (1 + 0.15 * ?::DOUBLE * len(
              list_filter(range(1, len(str_split(f.scope, '/')) + 1),
                          lambda i: str_split(f.scope, '/')[1:i] = str_split(?::VARCHAR, '/')[1:i])
           )) AS score
    FROM scored sc JOIN files f ON f.id = sc.file_id
    WHERE sc.bm25 IS NOT NULL AND f.kind <> 'overview'
    """
    params = [q, 1.0 if caller_scope else 0.0, caller_scope or ""]
    if prefix:
        sql += " AND (f.scope = ? OR f.scope LIKE ? || '/%')"; params += [prefix, prefix]
    if kind:
        sql += " AND f.kind = ?"; params.append(kind)
    sql += " ORDER BY score DESC, f.path, sc.position LIMIT ? OFFSET ?"; params += [limit, offset]
    cur = con.execute(sql, params)
    cols = [d[0] for d in cur.description]
    terms = content_terms(q)
    out = []
    for r in cur.fetchall():
        h = dict(zip(cols, r))
        h["coverage"] = round(coverage(terms, f"{h['title']} {h['heading']} {h['body']}"), 2)
        h["snippet"] = (h.pop("body") or "")[:400]
        out.append(h)
    return out

def count(con, q: str, kind: str | None = None) -> int:
    """Rows search() would return without LIMIT: sections with any matching term."""
    sql = """SELECT count(*) FROM sections s JOIN files f ON f.id = s.file_id
             WHERE fts_main_sections.match_bm25(s.sid, ?) IS NOT NULL AND f.kind <> 'overview'"""
    params = [q]
    if kind:
        sql += " AND f.kind = ?"; params.append(kind)
    return con.execute(sql, params).fetchone()[0]

def search_page(con, q: str, kind: str | None = None, limit=8, offset=0, embedder=None, fusion=None) -> dict:
    """v2 search: one collection, no prefix/scope, best-effort paging (docs/contracts/tools.md)."""
    hits = search(con, q, kind=kind, limit=limit, offset=offset, embedder=embedder, fusion=fusion)
    total = count(con, q, kind)
    nxt = offset + limit if offset + limit < total else None
    return {"hits": hits, "total": total, "offset": offset, "limit": limit, "next_offset": nxt}

def file_sections(con, file_id: str) -> list[dict]:
    rows = con.execute("SELECT sid, heading, position FROM sections WHERE file_id = ? AND position > 0 ORDER BY position",
                       [file_id]).fetchall()
    return [dict(zip(["sid", "heading", "position"], r)) for r in rows]

def ids_for_paths(con, paths: list[str]) -> list[str]:
    if not paths:
        return []
    return [r[0] for r in con.execute("SELECT id FROM files WHERE path IN (SELECT unnest(?::VARCHAR[])) ORDER BY path", [paths]).fetchall()]

def resolve(con, i: str):
    """One namespace: file -> section -> alias -> retired. Returns dict or None."""
    r = con.execute("SELECT kind, file_id FROM ids WHERE id = ?", [i]).fetchone()
    if not r:
        return None
    kind, fid = r
    f = con.execute("SELECT id, path, scope, kind, owner, last_verified, title FROM files WHERE id = ?", [fid]).fetchone()
    out = {"id": i, "resolves_as": kind, "file_id": fid}
    if f:
        out.update(dict(zip(["file_id", "path", "scope", "file_kind", "owner", "last_verified", "title"], f)))
    if kind == "section":
        s = con.execute("SELECT heading, body, position FROM sections WHERE sid = ?", [i]).fetchone()
        if s:
            out.update(dict(zip(["heading", "body", "position"], s)))
    return out

def boot(con, scope: str):
    """Overviews (and boot kinds) along the path: '', 'git', 'git/duckdb', 'git/duckdb/duckdb'."""
    parts = [p for p in scope.split("/") if p]
    prefixes = ["."] + ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    rows = con.execute("""
        SELECT f.id, f.path, f.scope, f.kind, f.title, s.body
        FROM files f JOIN sections s ON s.file_id = f.id AND s.position = 0
        WHERE f.kind = 'overview' AND f.scope IN (SELECT unnest(?::VARCHAR[]))
        ORDER BY length(f.scope)""", [prefixes]).fetchall()
    return [dict(zip(["id", "path", "scope", "kind", "title", "body"], r)) for r in rows]

def stats(con):
    return dict(con.execute("SELECT key, value FROM meta").fetchall())
