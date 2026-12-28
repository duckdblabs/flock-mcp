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
    With an embedder (indexer/embed.py) this is hybrid retrieval: the top `fusion.pool` BM25 hits and the
    top `fusion.pool` cosine hits over ALL embedded sections are fused by reciprocal rank; see fuse()."""
    if embedder is not None and embeddings_match(con, embedder):
        from .embed import Fusion
        fusion = fusion or Fusion()
        n = max(fusion.pool, offset + limit)
        lexical = _bm25(con, q, prefix, kind, caller_scope, n + offset + limit, 0)
        return fuse(con, q, lexical, embedder.embed_query(q), fusion, prefix, kind, n)[offset:offset + limit]
    return _bm25(con, q, prefix, kind, caller_scope, limit, offset)

def embeddings_match(con, embedder) -> bool:
    """The index must carry embeddings from the same model the server embeds questions with; otherwise BM25 only."""
    return dict(con.execute("SELECT key, value FROM meta WHERE key = 'embed_model'").fetchall()).get("embed_model") == embedder.name

def cosine_top(con, qvec: list[float], prefix, kind, n: int) -> list[tuple[str, float]]:
    """(sid, cosine) for the n most similar sections over the whole collection (brute force; a few
    thousand FLOAT[384] rows is well under a millisecond), same file filters as the lexical side."""
    sql = f"""SELECT e.sid, array_cosine_similarity(e.v, ?::FLOAT[{len(qvec)}]) AS sim
              FROM embeddings e JOIN sections s ON s.sid = e.sid JOIN files f ON f.id = s.file_id
              WHERE f.kind <> 'overview'"""
    params: list = [qvec]
    if prefix:
        sql += " AND (f.scope = ? OR f.scope LIKE ? || '/%')"; params += [prefix, prefix]
    if kind:
        sql += " AND f.kind = ?"; params.append(kind)
    sql += " ORDER BY sim DESC, f.path, s.position LIMIT ?"; params.append(n)
    return [(r[0], float(r[1])) for r in con.execute(sql, params).fetchall()]

def bm25_ideal(con, q: str) -> float:
    """Absolute BM25 scale for this query: the sum of its terms' IDFs, which is the BM25(F) score of a section that
    contains every query term once at average field length. score / ideal is then IDF-weighted coverage in 0..1:
    1 = every term present (clamped above), 0.7 = the terms carrying 70 % of the rarity mass present. A term no
    section contains (df 0) still counts, so a question about something the collection lacks scores low for every
    hit instead of its best weak hit being normalized to 1. Uses the index's own analyzer (stemmer, stopwords)."""
    r = con.execute("""WITH t AS (SELECT DISTINCT term FROM fts_main_sections.analyze_text(?))
                       SELECT sum(log((st.num_docs - coalesce(d.df, 0) + 0.5) / (coalesce(d.df, 0) + 0.5) + 1))
                       FROM t LEFT JOIN fts_main_sections.dict d ON d.term = t.term CROSS JOIN fts_main_sections.stats st""",
                    [q]).fetchone()[0]
    return float(r or 0.0)

def fuse(con, q: str, lexical: list[dict], qvec: list[float], fusion, prefix, kind, n: int) -> list[dict]:
    """Hybrid ranking over two candidate lists: the first n BM25 hits and the n nearest sections by cosine over
    every embedded section. Their union is ordered by `fused`:
      method "score":  weight * lexical  +  (1 - weight) * cosine          (weight in 0..1, result in 0..1)
                       `lexical` = bm25 / max(bm25_ideal(query), best bm25 of the query): 1 = the best hit of a
                       query the collection covers; a query whose terms no section carries stays low for every
                       hit (see bm25_ideal); 0 outside the BM25 top-n. cosine is the model's
                       value in about 0..1 for every section, used as is. weight 1 = pure BM25, 0 = pure cosine;
                       it is the knob to tune (docs/design/2026-12-28-embeddings.md).
      method "sweep":  best hit at `weight`, then best pure-lexical not yet taken, then best pure-cosine not yet
                       taken, then the rest in "score" order at `weight`; see _sweep().
      method "rrf":    1/(k + bm25_rank) + weight/(k + cosine_rank), 0 from a list the section is not in.
    Ties by (path, position). Hits carry `similarity` (cosine), `lexical` (0..1) and `fused`; `score` stays raw
    BM25 and is None for a hit the lexical side never produced. BM25 hits past the first n follow in BM25 order. Cosine floats differ by
    ~1e-4 across machines, so an order may differ there in near-ties and nothing may depend on it being identical."""
    pool, rest = lexical[:n], lexical[n:]
    cos = cosine_top(con, qvec, prefix, kind, n)
    crank = {sid: i + 1 for i, (sid, _) in enumerate(cos)}
    sims = dict(cos)
    have = {h["sid"] for h in lexical}
    extra_sids = [sid for sid, _ in cos if sid not in have]
    extras = _hits_for_sids(con, q, extra_sids)
    missing = [h["sid"] for h in lexical if h["sid"] not in sims]
    if missing:
        sims.update((sid, float(v)) for sid, v in con.execute(
            f"SELECT sid, array_cosine_similarity(v, ?::FLOAT[{len(qvec)}]) FROM embeddings WHERE sid IN (SELECT unnest(?::VARCHAR[]))",
            [qvec, missing]).fetchall())
    k, w = fusion.rrf_k, fusion.weight
    # lexical scale: the query's best score when the lexical side is strong (best hit = 1, the rest relative, no
    # clamping), the IDF ideal when it is weak (every hit stays low: the collection lacks what was asked)
    scale = max(bm25_ideal(con, q), float(pool[0]["score"] or 0.0)) if pool else 0.0
    union = pool + extras
    for i, h in enumerate(union, 1):
        sim = max(0.0, sims.get(h["sid"], 0.0))
        h["similarity"] = round(sim, 3)
        lex = float(h["score"]) / scale if i <= len(pool) and scale > 0 else 0.0
        h["lexical"] = round(lex, 3)
        if fusion.method == "rrf":
            f = (1 / (k + i) if i <= len(pool) else 0.0) + (w / (k + crank[h["sid"]]) if h["sid"] in crank and w > 0 else 0.0)
        else:
            f = w * lex + (1 - w) * sim
        h["fused"] = round(f, 6)
        h["_lex"], h["_sim"] = lex, sim
    union = [h for h in union if h["score"] is not None or h["fused"] > 0]
    union.sort(key=lambda h: (-h["fused"], h["path"], h["position"]))
    if fusion.method == "sweep":
        union = _sweep(union, fusion.weight)
    for h in union:
        h.pop("_lex", None); h.pop("_sim", None)
    for h in rest:
        h["similarity"] = round(max(0.0, sims[h["sid"]]), 3) if h["sid"] in sims else None
    return union + rest

def _sweep(union: list[dict], weight: float) -> list[dict]:
    """The returned order (decided 2026-12-28): first the best hit at `weight` (0.7 BM25 / 0.3 cosine), then the best
    pure-lexical hit not yet taken, then the best pure-cosine hit not yet taken, then the rest in `weight` order.
    The first pick is the balanced judgement, the next two hedge it from each side; the same section winning
    twice is taken once. Picked hits carry `picked_at` (1.0 = lexical, 0.0 = cosine, else the weight)."""
    picked, taken = [], set()
    for w in (weight, 1.0, 0.0):
        rest = [h for h in union if h["sid"] not in taken]
        if not rest:
            break
        best = min(rest, key=lambda h: (-(w * h["_lex"] + (1 - w) * h["_sim"]), h["path"], h["position"]))
        if w == 0.0 and best["_sim"] <= 0:
            continue
        best["picked_at"] = round(w, 2); taken.add(best["sid"]); picked.append(best)
    return picked + [h for h in union if h["sid"] not in taken]

def _hits_for_sids(con, q: str, sids: list[str]) -> list[dict]:
    """Hit dicts (same shape as _bm25's) for sections the lexical side did not return: score None."""
    if not sids:
        return []
    cur = con.execute("""SELECT f.id AS file_id, s.sid, f.path, f.scope, f.kind, f.owner, f.last_verified, f.title,
                                s.heading, s.position, s.body AS body, NULL::DOUBLE AS score
                         FROM sections s JOIN files f ON f.id = s.file_id
                         WHERE s.sid IN (SELECT unnest(?::VARCHAR[]))""", [sids])
    cols = [d[0] for d in cur.description]
    terms = content_terms(q)
    by_sid = {}
    for r in cur.fetchall():
        h = dict(zip(cols, r))
        h["coverage"] = round(coverage(terms, f"{h['title']} {h['heading']} {h['body']}"), 2)
        h["snippet"] = (h.pop("body") or "")[:400]
        by_sid[h["sid"]] = h
    return [by_sid[s] for s in sids if s in by_sid]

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
    """v2 search: one collection, no prefix/scope, best-effort paging (docs/contracts/tools.md).
    With embeddings, `total` is the lexical match count plus the cosine-only sections the fusion added."""
    hits = search(con, q, kind=kind, limit=limit, offset=offset, embedder=embedder, fusion=fusion)
    total = count(con, q, kind)
    if embedder is not None and embeddings_match(con, embedder):
        from .embed import Fusion
        f = fusion or Fusion()
        lex = {r[0] for r in con.execute("""SELECT s.sid FROM sections s JOIN files f ON f.id = s.file_id
                 WHERE fts_main_sections.match_bm25(s.sid, ?) IS NOT NULL AND f.kind <> 'overview'""", [q]).fetchall()}
        total += sum(1 for sid, _ in cosine_top(con, embedder.embed_query(q), None, kind, max(f.pool, offset + limit)) if sid not in lex)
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
