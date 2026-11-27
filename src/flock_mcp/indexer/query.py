"""Search and resolution over knowledge.duckdb. Pure SQL; used by the server, the CLI, and tests."""
import duckdb

def connect(index_path: str, read_only=True):
    con = duckdb.connect(index_path, read_only=read_only)
    try:
        con.execute("LOAD fts")
    except duckdb.Error:
        con.execute("INSTALL fts; LOAD fts")
    return con

def search(con, q: str, prefix: str | None = None, kind: str | None = None, caller_scope: str | None = None, limit=10):
    """BM25 over sections, joined with file metadata. prefix narrows; caller_scope boosts hits whose
    scope shares a longer path prefix with the caller (docs/contracts/scope.md)."""
    sql = """
    WITH scored AS (
      SELECT s.sid, s.file_id, s.heading, s.body, s.position,
             fts_main_sections.match_bm25(s.sid, ?) AS bm25
      FROM sections s
    )
    SELECT f.id AS file_id, sc.sid, f.path, f.scope, f.kind, f.owner, f.last_verified, f.title,
           sc.heading, sc.position,
           left(sc.body, 400) AS snippet,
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
    sql += " ORDER BY score DESC LIMIT ?"; params.append(limit)
    cols = [d[0] for d in con.execute(sql, params).description]
    return [dict(zip(cols, r)) for r in con.execute(sql, params).fetchall()]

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
