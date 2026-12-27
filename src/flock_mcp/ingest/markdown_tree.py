"""Generic: walk a tree of markdown, write each file into <base>/collection/<area>/<stem>.md
with contract frontmatter (id, repo, topic, kind, owner, last_verified, sources)."""
import re, subprocess
from pathlib import Path
from .. import ids

def git_last_date(repo: Path, rel: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%as", "--", rel],
                         capture_output=True, text=True).stdout.strip()
    return out or "1970-01-01"

def git_short_sha(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip() or "unknown"

DEFAULT_KIND_RULES = [
    (r"convention|overview|readme", "convention"),
    (r"ci|flak|test|repro|benchmark|measur|coverage", "testing"),
    (r"build|link|binary|image|toolchain|vcpkg|registry|submodule|fork|startup", "build-env"),
    (r"invariant|\bub\b|identity|collision|monotonic|rtti|review|issue-state", "invariant"),
]

def kind_from_stem(stem: str, rules=DEFAULT_KIND_RULES, default="architecture") -> str:
    for pat, kind in rules:
        if re.search(pat, stem):
            return kind
    return default

def ingest(src: Path, base: Path, area_of, owner: str, keep=lambda rel: True,
           kind_of=kind_from_stem, sources_of=None, date_of=None, stamp_sections=True):
    """area_of(rel: Path) -> (area_path: str, label: str) or None to skip. label is unused in
    frontmatter (the path is the scope) but handy for adapters/logging.
    Returns (n_written, [skipped])."""
    src, base = Path(src).resolve(), Path(base).resolve()
    used = set(ids.collect_ids(base)) if (base / ids.ITEMS_DIR).exists() else set()
    n, skipped = 0, []
    for f in sorted(src.rglob("*.md")):
        rel = f.relative_to(src)
        if not keep(rel):
            continue
        mapped = area_of(rel)
        if mapped is None:
            continue
        area, repo_key = mapped
        text = f.read_text()
        if text.startswith("---\n"):
            skipped.append(f"{rel}: already has frontmatter"); continue
        new_id = ids.mint(used); used.add(new_id)
        date = date_of(rel) if date_of else "1970-01-01"
        sources = sources_of(rel) if sources_of else [f"file:{rel}"]
        fm = ["---", f"id: {new_id}", f"topic: {f.stem}",
              f"kind: {kind_of(f.stem)}", f'owner: "{owner}"', f"last_verified: {date}", "sources:"]
        fm += [f"  - {s}" for s in sources]
        fm += ["---", ""]
        dst = base / ids.ITEMS_DIR / area / f.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text("\n".join(fm) + text)
        n += 1
    if stamp_sections:
        ids.add_section_ids(base)
    return n, skipped
