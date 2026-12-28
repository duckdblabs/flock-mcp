"""km index build: collection/**/*.md -> knowledge.duckdb (files, sections, links, ids, FTS).

Schema (docs/contracts/memory.md, ids.md):
  meta(key, value)
  files(id, path, scope, topic, kind, owner, last_verified, sources[], aliases[], title, n_lines)
  sections(sid, file_id, section_id, slug, heading, body, position, embedding FLOAT[] NULL)
  links(from_id, to_id, resolved)
  ids(id, kind, file_id)            -- one namespace: file | section | alias | retired
  FTS index on sections(heading, body)
"""
import datetime as dt, re, subprocess, sys, tomllib
from pathlib import Path
import duckdb, yaml
from .. import ids as idmod

SEC_RE = re.compile(r"^(#{2,6})\s+(.*?)\s*(?:\{#([0-9a-z]{5})\})?\s*$")
REQUIRED = ("id", "topic", "kind", "owner", "last_verified")
PROFILES_DIR = Path(__file__).resolve().parents[1] / "profiles"  # shipped inside the package

def load_base_config(base: Path) -> dict:
    return tomllib.loads((base / "config.toml").read_text())

def load_profile(name: str) -> dict:
    return tomllib.loads((PROFILES_DIR / f"{name}.toml").read_text())["profile"]

def _slug(h):
    h = re.sub(r"`([^`]*)`", r"\1", h)
    return re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9]+", "-", h)).strip("-").lower()[:80] or "section"

def parse_memory(path: Path, root: Path, kinds, problems):
    text = path.read_text()
    fm_s, body = idmod.frontmatter(text)
    rel = str(path.relative_to(root))
    if fm_s is None:
        problems.append(f"{rel}: no frontmatter"); return None
    try:
        fm = yaml.safe_load(fm_s) or {}
    except yaml.YAMLError as e:
        problems.append(f"{rel}: bad yaml: {e}"); return None
    for k in REQUIRED:
        if k not in fm:
            problems.append(f"{rel}: missing {k}")
    if fm.get("kind") not in kinds:
        problems.append(f"{rel}: kind {fm.get('kind')!r} not in profile kinds {sorted(kinds)}")
    if fm.get("topic") != path.stem:
        problems.append(f"{rel}: topic {fm.get('topic')!r} != filename stem")
    if isinstance(fm.get("id"), int):          # YAML reads an unquoted 00000 as the integer 0
        fm["id"] = f"{fm['id']:05d}"
    if not idmod.is_valid(str(fm.get("id", ""))):
        problems.append(f"{rel}: invalid id {fm.get('id')!r}")
    # title + sections
    title, intro, sections, cur, in_fence = None, [], [], None, False
    for ln in body.split("\n"):
        if ln.startswith("```") or ln.startswith("~~~"):
            in_fence = not in_fence
        if not in_fence and title is None and ln.startswith("# "):
            title = ln[2:].strip(); continue
        m = None if in_fence else SEC_RE.match(ln)
        if m:
            cur = {"section_id": m.group(3), "heading": m.group(2), "slug": _slug(m.group(2)), "lines": []}
            sections.append(cur)
        elif cur is None:
            intro.append(ln)
        else:
            cur["lines"].append(ln)
    lv = fm.get("last_verified")
    if isinstance(lv, (dt.date, dt.datetime)):
        lv = lv.isoformat()[:10]
    return {
        "id": str(fm["id"]) if "id" in fm else None, "path": rel, "scope": str(Path(rel).parent),
        "topic": fm.get("topic"), "kind": fm.get("kind"), "owner": str(fm.get("owner", "")),
        "last_verified": str(lv) if lv else None,
        "sources": [str(s) for s in (fm.get("sources") or [])],
        "aliases": [str(a) for a in (fm.get("aliases") or [])],
        "title": title or fm.get("topic"), "n_lines": text.count("\n") + 1,
        "intro": "\n".join(intro).strip(), "sections": sections,
        "links": sorted(set(idmod.LINK_RE.findall(text))),
    }

def _tree_hash(base: Path) -> str:
    import hashlib
    h = hashlib.sha1()
    for p in sorted((base / idmod.ITEMS_DIR).rglob("*.md")):
        st = p.stat(); h.update(f"{p.relative_to(base)}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return h.hexdigest()[:7]

def git_sha(base: Path) -> str:
    """The index staleness key. HEAD's short sha; with `+<hash>` of the collection tree when the working
    tree is dirty, and `wt-<hash>` when there is no commit yet, so local edits and fresh scaffolds re-index."""
    r = subprocess.run(["git", "-C", str(base), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    head = r.stdout.strip()
    if not head:
        return "wt-" + _tree_hash(base)
    dirty = subprocess.run(["git", "-C", str(base), "status", "--porcelain", "--", idmod.ITEMS_DIR], capture_output=True, text=True).stdout.strip()
    return head + ("+" + _tree_hash(base) if dirty else "")

def build(base: Path, out: Path, strict=True, embedder=None):
    """embedder (indexer/embed.py) is optional: with one, sections.embedding is filled and meta records the
    model; without, the column stays NULL and search is plain BM25."""
    base = Path(base).resolve()
    cfg = load_base_config(base)
    profile = load_profile(cfg["base"]["profile"])
    kinds = set(profile["kinds"])
    root = base / idmod.ITEMS_DIR
    problems, mems = [], []
    for p in sorted(root.rglob("*.md")):
        m = parse_memory(p, root, kinds, problems)
        if m:
            mems.append(m)
    retired = {}
    rt = root / "_retired.toml"
    if rt.exists():
        retired = tomllib.loads(rt.read_text())
    # id namespace
    ns = {}
    def claim(i, kind, fid, where):
        if i in ns:
            problems.append(f"{where}: duplicate id {i} (also {ns[i]})")
        ns[i] = (kind, fid)
    for m in mems:
        if m["id"]:
            claim(m["id"], "file", m["id"], m["path"])
    for m in mems:
        for a in m["aliases"]:
            claim(a, "alias", m["id"], m["path"])
        for s in m["sections"]:
            if s["section_id"]:
                claim(s["section_id"], "section", m["id"], m["path"])
    for i, v in retired.items():
        claim(i, "retired", v.get("see"), "_retired.toml")
    for m in mems:
        for l in m["links"]:
            if l not in ns:
                problems.append(f"{m['path']}: dangling link [[{l}]]")
    if problems and strict:
        print("\n".join(problems), file=sys.stderr)
        raise SystemExit(f"{len(problems)} problem(s); not building")

    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    con = duckdb.connect(str(out))
    con.execute("CREATE TABLE meta(key VARCHAR, value VARCHAR)")
    con.executemany("INSERT INTO meta VALUES (?, ?)", [
        ("base", cfg["base"]["name"]), ("profile", cfg["base"]["profile"]),
        ("visibility", cfg["base"].get("visibility", "private")), ("knowledge_sha", git_sha(base)),
        ("built_at", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")),
        ("schema", "1"), ("n_files", str(len(mems))),
    ])
    con.execute("""CREATE TABLE files(id VARCHAR PRIMARY KEY, path VARCHAR, scope VARCHAR, topic VARCHAR,
        kind VARCHAR, owner VARCHAR, last_verified DATE, sources VARCHAR[], aliases VARCHAR[],
        title VARCHAR, n_lines INTEGER)""")
    con.execute("""CREATE TABLE sections(sid VARCHAR PRIMARY KEY, file_id VARCHAR, section_id VARCHAR,
        slug VARCHAR, heading VARCHAR, body VARCHAR, position INTEGER, embedding FLOAT[])""")
    con.execute("CREATE TABLE links(from_id VARCHAR, to_id VARCHAR, resolved BOOLEAN)")
    con.execute("CREATE TABLE ids(id VARCHAR PRIMARY KEY, kind VARCHAR, file_id VARCHAR)")
    def many(sql, rows):   # executemany refuses an empty list; a fresh collection has no links yet
        if rows:
            con.executemany(sql, rows)
    many("INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
        (m["id"], m["path"], m["scope"], m["topic"], m["kind"], m["owner"], m["last_verified"],
         m["sources"], m["aliases"], m["title"], m["n_lines"]) for m in mems])
    rows = []
    for m in mems:
        # position 0 = title + intro, addressed by the file id
        rows.append((m["id"], m["id"], None, "", m["title"], m["intro"], 0, None))
        for i, s in enumerate(m["sections"], 1):
            sid = s["section_id"] or f"{m['id']}#{s['slug']}"
            rows.append((sid, m["id"], s["section_id"], s["slug"], s["heading"],
                         "\n".join(s["lines"]).strip(), i, None))
    many("INSERT INTO sections VALUES (?,?,?,?,?,?,?,?)", rows)
    many("INSERT INTO links VALUES (?,?,?)", [(m["id"], l, l in ns) for m in mems for l in m["links"]])
    many("INSERT INTO ids VALUES (?,?,?)", [(i, k, f) for i, (k, f) in ns.items()])
    try:
        con.execute("LOAD fts")
    except duckdb.Error:
        con.execute("INSTALL fts; LOAD fts")
    con.execute("PRAGMA create_fts_index('sections', 'sid', 'heading', 'body', stemmer='english', overwrite=1)")
    embedded = 0
    if embedder is not None:
        from .embed import embed_sections
        embedded = embed_sections(con, embedder)
    con.close()
    return {"files": len(mems), "sections": len(rows), "ids": len(ns), "problems": problems, "out": str(out),
            "embedded": embedded}
