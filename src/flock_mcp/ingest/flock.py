"""Adapter: ducklabs-flock layout. shared_memories/git/<o>/<r>/*.md, shared_memories/generic/*.md,
shared_memories/harness/*.md. follow-ups/ are NOT knowledge and are left to flock.

Two selections, so one flock tree feeds two collections:
  team      git owners of the team's code (everything not personal/third-party) + the engineering generic/ set
  personal  the personal and third-party owners, the fleet-ops generic/ set, harness/
"""
from pathlib import Path
from . import markdown_tree as mt

GENERIC_TEAM = {
    "aarch64-al2023-builder-image", "bug-repro", "code-review", "fork-merge",
    "measuring-optimizations", "submodules", "type-identity-across-images",
    "upstream-issue-state", "user-agent-coverage",
}

PERSONAL_OWNERS = {"carlopi", "local", "lance-format", "vortex-data", "boto"}   # personal / third-party

def area_of(rel: Path, select: str = "team"):
    parts = rel.parts
    if parts[0] == "generic":
        team = rel.stem in GENERIC_TEAM
        return ("generic", "generic") if team == (select == "team") else None
    if parts[0] == "harness":
        return ("harness", "harness") if select == "personal" else None
    if parts[0] == "git" and len(parts) >= 4:
        personal = parts[1] in PERSONAL_OWNERS
        if personal != (select == "personal"):
            return None
        return (f"git/{parts[1]}/{parts[2]}", f"{parts[1]}/{parts[2]}")
    return None

def ingest(flock_clone: Path, base: Path, owner="@carlopi", select: str = "team"):
    flock_clone = Path(flock_clone).resolve()
    src = flock_clone / "shared_memories"
    sha = mt.git_short_sha(flock_clone)
    return mt.ingest(
        src, base, area_of=lambda rel: area_of(rel, select), owner=owner,
        sources_of=lambda rel: [f"flock:shared_memories/{rel}@{sha}"],
        date_of=lambda rel: mt.git_last_date(flock_clone, f"shared_memories/{rel}"),
    )
