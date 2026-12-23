"""Adapter: ducklabs-flock layout. shared_knowledge/git/<o>/<r>/*.md and a kept subset of
shared_knowledge/generic/*.md. follow-ups/ are NOT knowledge and are left to flock."""
from pathlib import Path
from . import markdown_tree as mt

GENERIC_KEEP = {
    "aarch64-al2023-builder-image", "bug-repro", "code-review", "fork-merge",
    "measuring-optimizations", "submodules", "type-identity-across-images",
    "upstream-issue-state", "user-agent-coverage",
}

EXCLUDE_OWNERS = {"carlopi", "local", "lance-format", "vortex-data"}   # personal / third-party, per ducklabs-code-knowledge-base

def area_of(rel: Path):
    parts = rel.parts
    if parts[0] == "generic":
        return ("generic", "generic") if rel.stem in GENERIC_KEEP else None
    if parts[0] == "git" and len(parts) >= 4:
        if parts[1] in EXCLUDE_OWNERS:
            return None
        return (f"git/{parts[1]}/{parts[2]}", f"{parts[1]}/{parts[2]}")
    return None

def ingest(flock_clone: Path, base: Path, owner="@carlopi"):
    flock_clone = Path(flock_clone).resolve()
    src = flock_clone / "shared_memories"
    sha = mt.git_short_sha(flock_clone)
    return mt.ingest(
        src, base, area_of=area_of, owner=owner,
        sources_of=lambda rel: [f"flock:shared_knowledge/{rel}@{sha}"],
        date_of=lambda rel: mt.git_last_date(flock_clone, f"shared_knowledge/{rel}"),
    )
