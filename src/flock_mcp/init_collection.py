"""flock-mcp init <path>: scaffold a collection (docs/contracts/config.md, tools.md).

Writes config.toml, CODEOWNERS, collection/_overview.md (the root node, id 00000), the index workflow and a
.mcp.json that serves the checkout itself; runs `git init` when the path is not a repo. Never overwrites
an existing file. Knowledge itself is not shipped: the overview is the only memory, and it is empty.
"""
import datetime as dt, json, subprocess
from pathlib import Path
from . import ids

FILES = {
"config.toml": '''# Collection config, read by flock-mcp. Contract: flock-mcp/docs/contracts/config.md
[base]
name        = "{name}"
profile     = "{profile}"                # engineering | sql | your own in flock-mcp/profiles/
visibility  = "{visibility}"             # private | public
repo        = "{repo}"                   # where reports become issues; must match the clone source
description = "{description}"
index_url   = "release:index-latest/memories.duckdb"

[scope]
repos = []                               # hint only: checkouts of these map to collection/git/<owner>/<repo>/

[thresholds]
miss_score     = 3.0      # BM25 floor; below is a miss (calibrated on a judged replay, 2026-11-27)
min_coverage   = 0.5      # top hit must contain this share of the question's content terms
dedupe_sim     = 0.5      # token overlap with an open undocumented issue to count as the same question
cluster_people = 2
cluster_asks   = 3
escalate_asked = 5
escalate_days  = 14

[people]
lead   = "{lead}"
owners = "CODEOWNERS"

[redact]
patterns = ["AKIA[0-9A-Z]{{16}}", "ghp_[A-Za-z0-9]{{30,}}", "(?i)bearer [a-z0-9._-]+"]

[gaps]
# mode = "live"   # default for a local checkout is "queue": review reports with `flock-mcp gaps`
''',
"CODEOWNERS": '''# path prefix -> who answers `undocumented` issues for it
collection/                               {lead}
''',
"collection/_overview.md": '''---
id: "{root}"
topic: _overview
kind: overview
owner: "{lead}"
last_verified: {today}
sources: []
---
# {name}

{description}

Start here. Link the few overviews a newcomer should read first, as `[[id]]`:

- (none yet)
''',
".github/workflows/index.yml": '''name: index
on:
  push: {{ branches: [main], paths: [collection/**] }}
  workflow_dispatch:
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pipx run --spec git+https://github.com/duckdblabs/flock-mcp flock-mcp index build . --out index/memories.duckdb
      - uses: softprops/action-gh-release@v2
        with: {{ tag_name: index-latest, files: index/memories.duckdb }}
''',
".mcp.json": None,   # json, written below
".gitignore": "index/\n",
}

def init(path: Path, name: str | None = None, profile="engineering", visibility="private", repo: str | None = None,
         description: str | None = None, lead: str | None = None) -> list[str]:
    path = Path(path).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    name = name or path.name
    if lead is None:
        r = subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True)
        lead = "@" + r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "@CHANGE-ME"
    if repo is None:
        r = subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"], capture_output=True, text=True)
        import re
        m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\\.git)?/?$", r.stdout.strip()) if r.returncode == 0 else None
        repo = f"{m.group(1)}/{m.group(2)}" if m else f"CHANGE-ME-org/{name}"
    vals = dict(name=name, profile=profile, visibility=visibility, repo=repo, lead=lead, root=ids.ROOT_ID,
                description=description or f"{name}: curated knowledge served by flock-mcp", today=dt.date.today().isoformat())
    written = []
    for rel, tmpl in FILES.items():
        dst = path / rel
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel == ".mcp.json":
            content = json.dumps({"mcpServers": {"knowledge": {"command": "uvx", "args": [
                "--from", "git+https://github.com/duckdblabs/flock-mcp", "flock-mcp", "--collection", f"{name}=."]}}}, indent=2) + "\n"
        else:
            content = tmpl.format(**vals)
        dst.write_text(content)
        written.append(rel)
    if not (path / ".git").exists():
        subprocess.run(["git", "init", "-q", str(path)], check=False)
        written.append(".git")
    return written
