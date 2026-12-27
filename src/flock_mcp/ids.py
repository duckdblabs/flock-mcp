"""Stable short ids for memories: 5 chars, lowercase Crockford base32 (no i l o u)."""
import re, secrets
from pathlib import Path

ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
ITEMS_DIR = "collection"    # the items of a collection live under <repo>/collection/; fixed, not configurable
ROOT_ID = "00000"          # reserved: the root node of a collection (collection/_overview.md); never minted
ROOT_PATH = "_overview.md"  # the only file allowed to carry ROOT_ID, relative to collection/
ID_RE = re.compile(r"^[0-9a-hjkmnp-tv-z]{5}$")
FM_ID_RE = re.compile(r"""^id:\s*["']?([^\s#"']+)["']?""", re.M)
SEC_ID_RE = re.compile(r"^#{2,6}\s.*\{#([0-9a-z]{5})\}\s*$", re.M)
LINK_RE = re.compile(r"\[\[([0-9a-z]{5})\]\]")

def mint(existing):
    while True:
        cand = "".join(secrets.choice(ALPHABET) for _ in range(5))
        if cand not in existing and cand != ROOT_ID:
            return cand

def is_valid(s):
    return bool(ID_RE.match(s))

def frontmatter(text):
    """Return (frontmatter_str, body) or (None, text)."""
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, text
    return text[4:end], text[end + 5:]

def collect_ids(base):
    """Map id -> path for every memory under <base>/collection (also aliases)."""
    found = {}
    for p in sorted(Path(base, ITEMS_DIR).rglob("*.md")):
        fm, _ = frontmatter(p.read_text())
        if not fm:
            continue
        m = FM_ID_RE.search(fm)
        if m:
            found.setdefault(m.group(1), p)
        am = re.search(r"^aliases:\s*\[([^\]]*)\]", fm, re.M)
        if am:
            for a in re.split(r"[,\s]+", am.group(1).strip()):
                if a:
                    found.setdefault(a, p)
        for sm in SEC_ID_RE.finditer(_body_of(p)):
            found.setdefault(sm.group(1), p)
    return found

def _body_of(p):
    return frontmatter(p.read_text())[1]

def add_missing_ids(base):
    """Add `id:` as the first frontmatter line to memories lacking one. Returns [(path, id)]."""
    existing = collect_ids(base)
    added = []
    for p in sorted(Path(base, ITEMS_DIR).rglob("*.md")):
        text = p.read_text()
        fm, body = frontmatter(text)
        if fm is None or FM_ID_RE.search(fm):
            continue
        new = mint(set(existing))
        existing[new] = p
        p.write_text(f"---\nid: {new}\n{fm}\n---\n{body}")
        added.append((p, new))
    return added

def check(base):
    """Return list of problems: missing, invalid, duplicate ids."""
    problems, seen = [], {}
    for p in sorted(Path(base, ITEMS_DIR).rglob("*.md")):
        fm, _ = frontmatter(p.read_text())
        if fm is None:
            problems.append(f"{p}: no frontmatter"); continue
        m = FM_ID_RE.search(fm)
        if not m:
            problems.append(f"{p}: missing id"); continue
        i = m.group(1)
        if not is_valid(i):
            problems.append(f"{p}: invalid id {i!r}")
        if i == ROOT_ID and p.relative_to(Path(base, ITEMS_DIR)).as_posix() != ROOT_PATH:
            problems.append(f"{p}: id {ROOT_ID} is reserved for {ITEMS_DIR}/{ROOT_PATH}")
        if i in seen:
            problems.append(f"{p}: duplicate id {i} (also {seen[i]})")
        seen[i] = p
        body = frontmatter(p.read_text())[1]
        for sm in SEC_ID_RE.finditer(body):
            si = sm.group(1)
            if si in seen:
                problems.append(f"{p}: duplicate section id {si} (also {seen[si]})")
            seen[si] = p
    # dangling [[id]] links
    all_ids = set(seen) | set(collect_ids(base))
    for p in sorted(Path(base, ITEMS_DIR).rglob("*.md")):
        for lm in LINK_RE.finditer(p.read_text()):
            if lm.group(1) not in all_ids:
                problems.append(f"{p}: dangling link [[{lm.group(1)}]]")
    return problems


HEADING_RE = re.compile(r"^(#{2,6})\s+(.*?)\s*$", re.M)

def add_section_ids(base, min_sections=1):
    """Stamp `{#id}` on every ##..###### heading lacking one, in files with >= min_sections headings.
    Skips headings inside fenced code blocks. Returns [(path, heading, id)]."""
    existing = set(collect_ids(base))
    added = []
    for p in sorted(Path(base, ITEMS_DIR).rglob("*.md")):
        text = p.read_text()
        fm, body = frontmatter(text)
        if fm is None or p.name.startswith("_"):
            continue
        lines, out, in_fence, n_head = body.split("\n"), [], False, 0
        for ln in lines:
            if ln.startswith("```") or ln.startswith("~~~"):
                in_fence = not in_fence
            m = None if in_fence else HEADING_RE.match(ln)
            if m:
                n_head += 1
        if n_head < min_sections:
            continue
        in_fence = False
        for ln in lines:
            if ln.startswith("```") or ln.startswith("~~~"):
                in_fence = not in_fence
            m = None if in_fence else HEADING_RE.match(ln)
            if m and not re.search(r"\{#[0-9a-z]{5}\}$", ln):
                new = mint(existing); existing.add(new)
                ln = f"{m.group(1)} {m.group(2)} {{#{new}}}"
                added.append((p, m.group(2), new))
            out.append(ln)
        if added and added[-1][0] == p:
            p.write_text(f"---\n{fm}\n---\n" + "\n".join(out))
    return added
