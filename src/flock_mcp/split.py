"""km split: promote `##` sections of a multi-topic file into one-topic files. Ids move with
sections (docs/contracts/split.md, ids.md). Pure text manipulation, no git."""
import re
from pathlib import Path
from . import ids

SEC_RE = re.compile(r"^##\s+(.*?)\s*(?:\{#([0-9a-z]{5})\})?\s*$")
KIND_RULES = [
    (r"\b(test|testing|ci\b|sanitizer|differential|flak|benchmark|regression)", "testing"),
    (r"\b(build|host|vcpkg|toolchain|binary|link|compile|include-graph|include_forest)", "build-env"),
    (r"\b(never|forbid|must|is ub|are ub|contract|invariant|always|-stable|by policy|guardrail)", "invariant"),
    (r"\b(branch|release|merg|pin|stacked pr|fork|mining the pr|git plumbing|follow-up)", "convention"),
]
SUBSYSTEM_RULES = [
    (r"\bparser|peg|query pipeline", "parser"), (r"\bplanner|physical-plan", "planner"),
    (r"\boptimizer|stats|pruning|late materialization|column_lifetime", "optimizer"),
    (r"\bexecution|aggregate|window|mergesorttree|radix|inlining|datachunk|task", "execution"),
    (r"\bstorage|buffer|wal\b|fsst|compression|spill|checkpoint", "storage"),
    (r"\bextension", "extensions"), (r"\bcatalog|attach|temporary|\buse\b", "catalog"),
    (r"\bci\b|test", "testing"), (r"\bbuild|host|include", "build"),
    (r"\bbranch|release|merg|pin|pr history|stacked pr|fork", "release"),
    (r"\bhttpfs|file-system|i/o|user-agent|copy .* to", "io"),
    (r"\bcli\b|logging|timepoint|duration", "cli"),
    (r"\btemporal|timestamp|double|uint64|string length|cast", "types"),
]
NOT_A_LESSON = re.compile(r"open follow-up ideas|unclaimed|todo list", re.I)

def _slug(h, limit=64):
    h = re.sub(r"`([^`]*)`", r"\1", h)
    h = re.sub(r"\(.*?\)", "", h)
    h = re.sub(r"[^A-Za-z0-9]+", "-", h).strip("-").lower()
    h = re.sub(r"-{2,}", "-", h)
    return h[:limit].rstrip("-") or "section"

def _infer(rules, text, default=None):
    t = text.lower()
    for pat, val in rules:
        if re.search(pat, t):
            return val
    return default

def _fm_get(fm, key):
    m = re.search(rf"^{key}:\s*(.*)$", fm, re.M)
    return m.group(1).strip() if m else None

def _fm_sources(fm):
    m = re.search(r"^sources:\n((?:  - .*\n?)+)", fm, re.M)
    return [l.strip()[2:] for l in m.group(1).splitlines()] if m else []

def split_file(base: Path, path: Path, only=None, stub=False, drafts_dir="inbox/drafts", subdirs=True):
    """Split `path` (under base/memories). only: set of section ids to split, or None for all.
    subdirs: place each new file in an inferred facet subdirectory (the tree is the taxonomy).
    Returns dict(written=[...], drafts=[...], overview=path)."""
    base, path = Path(base).resolve(), Path(path).resolve()
    text = path.read_text()
    fm, body = ids.frontmatter(text)
    assert fm is not None, f"{path}: no frontmatter"
    parent_id, repo, owner = _fm_get(fm, "id"), _fm_get(fm, "repo"), _fm_get(fm, "owner")
    last_verified, parent_kind = _fm_get(fm, "last_verified"), _fm_get(fm, "kind")
    parent_sources = _fm_sources(fm)
    used = set(ids.collect_ids(base))

    # cut body into intro + sections, respecting code fences
    lines, sections, cur, intro, in_fence = body.split("\n"), [], None, [], False
    for ln in lines:
        if ln.startswith("```") or ln.startswith("~~~"):
            in_fence = not in_fence
        m = None if in_fence else SEC_RE.match(ln)
        if m:
            cur = {"heading": m.group(1), "id": m.group(2), "lines": []}
            sections.append(cur)
        elif cur is None:
            intro.append(ln)
        else:
            cur["lines"].append(ln)

    written, drafts, kept = [], [], []
    for s in sections:
        sid = s["id"]
        if only is not None and sid not in only:
            kept.append(s); continue
        if sid is None:
            sid = ids.mint(used); used.add(sid)
        content = "\n".join(s["lines"]).strip("\n")
        if NOT_A_LESSON.search(s["heading"]):
            d = base / drafts_dir / f"{path.parent.name}-{_slug(s['heading'])}.md"
            d.parent.mkdir(parents=True, exist_ok=True)
            d.write_text(f"# {s['heading']}\n\nfrom: [[{parent_id}]] ({path.relative_to(base)})\n\n{content}\n")
            drafts.append(d); continue
        # lift inner headings one level
        out, fence = [], False
        for ln in content.split("\n"):
            if ln.startswith("```") or ln.startswith("~~~"):
                fence = not fence
            if not fence and re.match(r"^###{1,4}\s", ln):
                ln = ln[1:]
            out.append(ln)
        slug = _slug(s["heading"])
        sub = _infer(SUBSYSTEM_RULES, s["heading"]) if subdirs else None
        dst_dir = path.parent / sub if sub else path.parent
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / f"{slug}.md"
        i = 2
        while dst.exists():
            dst = dst_dir / f"{slug}-{i}.md"; i += 1
        kind = _infer(KIND_RULES, s["heading"], parent_kind if parent_kind != "convention" else "architecture")
        head = ["---", f"id: {sid}", f"repo: {repo}", f"topic: {dst.stem}", f"kind: {kind}"]
        head += [f"owner: {owner}", f"last_verified: {last_verified}", "sources:", f"  - memory:{parent_id}"]
        head += [f"  - {src}" for src in parent_sources]
        head += ["---", "", f"# {s['heading']}", ""]
        dst.write_text("\n".join(head) + "\n".join(out).rstrip("\n") + "\n")
        written.append((dst, sid, s["heading"]))
        if stub:
            kept.append({"heading": s["heading"], "id": sid, "lines": [f"→ see [[{sid}]]", ""]})

    # rebuild parent: intro + kept sections + index of split-out topics
    new_body = "\n".join(intro).rstrip("\n") + "\n"
    for s in kept:
        tag = f" {{#{s['id']}}}" if s["id"] else ""
        new_body += f"\n## {s['heading']}{tag}\n" + "\n".join(s["lines"]).rstrip("\n") + "\n"
    if written:
        new_body += "\n## Topics\n\n" + "".join(f"- [[{sid}]] {h}\n" for _, sid, h in written)
    all_split = only is None and not kept
    if all_split:
        fm2 = re.sub(r"^kind:.*$", "kind: overview", fm, flags=re.M)
        fm2 = re.sub(r"^topic:.*$", "topic: _overview", fm2, flags=re.M)
        new_path = path.parent / "_overview.md"
        path.unlink()
    else:
        fm2, new_path = fm, path
    new_path.write_text(f"---\n{fm2}\n---\n{new_body}")
    return {"written": written, "drafts": drafts, "overview": new_path}
