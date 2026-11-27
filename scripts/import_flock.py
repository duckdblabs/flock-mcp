#!/usr/bin/env python3
"""Import ducklabs-flock shared_memories/ and follow-ups/ into a knowledge base repo.

  python3 -I scripts/import_flock.py <flock-clone> <base-repo> [--owner @alias]

Memories get the frontmatter from docs/contracts/memory.md. `kind` is inferred from the
filename and must be reviewed; `last_verified` is the file's last commit date in flock.
Follow-ups are copied verbatim to inbox/follow-ups/ to become issues later.
"""
import re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from flock_mcp import ids

GENERIC_KEEP = {
    "aarch64-al2023-builder-image", "bug-repro", "code-review", "fork-merge",
    "measuring-optimizations", "submodules", "type-identity-across-images",
    "upstream-issue-state", "user-agent-coverage",
}
KIND_RULES = [
    (r"convention", "convention"),
    (r"ci|flak|test|repro|benchmark|measur|coverage", "testing"),
    (r"build|link|binary|image|toolchain|vcpkg|registry|submodule|fork|startup", "build-env"),
    (r"invariant|ub|identity|collision|monotonic|rtti|review|issue-state", "invariant"),
]

def infer_kind(stem):
    for pat, kind in KIND_RULES:
        if re.search(pat, stem):
            return kind
    return "architecture"

def last_commit_date(repo, rel):
    out = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%as", "--", rel],
                         capture_output=True, text=True).stdout.strip()
    return out or "1970-01-01"

def head_sha(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip()

def main():
    args = sys.argv[1:]
    owner = "@carlopi"
    if "--owner" in args:
        i = args.index("--owner"); owner = args[i + 1]; del args[i:i + 2]
    flock, base = Path(args[0]).resolve(), Path(args[1]).resolve()
    sha = head_sha(flock)
    n_mem = n_fu = 0
    used = set(ids.collect_ids(base)) if (base / 'memories').exists() else set()
    for src in sorted((flock / "shared_memories").rglob("*.md")):
        rel = src.relative_to(flock)
        parts = rel.parts[1:]  # drop shared_memories/
        if parts[0] == "generic":
            if src.stem not in GENERIC_KEEP:
                continue
            repo_key = "generic"
        elif parts[0] == "git" and len(parts) >= 4:
            repo_key = f"{parts[1]}/{parts[2]}"
        else:
            continue
        body = src.read_text()
        if body.startswith("---\n"):
            print(f"skip (has frontmatter): {rel}"); continue
        new_id = ids.mint(used); used.add(new_id)
        fm = "\n".join([
            "---",
            f"id: {new_id}",
            f"repo: {repo_key}",
            f"topic: {src.stem}",
            f"kind: {infer_kind(src.stem)}",
            f"owner: \"{owner}\"",
            f"last_verified: {last_commit_date(flock, str(rel))}",
            "sources:",
            f"  - flock:{rel}@{sha}",
            "---", "",
        ])
        dst = base / "memories" / Path(*parts)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(fm + body)
        n_mem += 1
    for src in sorted((flock / "follow-ups" / "git").rglob("*.md")):
        rel = src.relative_to(flock / "follow-ups")
        dst = base / "inbox" / "follow-ups" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst); n_fu += 1
    print(f"imported {n_mem} memories, {n_fu} follow-ups from flock@{sha}")

if __name__ == "__main__":
    main()
