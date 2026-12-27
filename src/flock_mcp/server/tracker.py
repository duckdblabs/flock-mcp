"""GitHub issue tracker adapter via the `gh` CLI (user's own login). FLOCK_MCP_DRY_RUN=1 prints
instead of mutating. Issue body contract: docs/contracts/issue.md."""
import json, os, re, subprocess, sys, datetime as dt
from pathlib import Path
from ..ids import ITEMS_DIR

DRY = os.environ.get("FLOCK_MCP_DRY_RUN") == "1"
TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")

def _gh(args, mutate=False):
    if mutate and DRY:
        print("DRY-RUN gh " + " ".join(a if " " not in a else repr(a[:60]) for a in args), file=sys.stderr)
        return ""
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout

def whoami() -> str:
    try:
        return _gh(["api", "user", "--jq", ".login"]).strip()
    except Exception:
        return os.environ.get("USER", "unknown")

def open_gaps(repo: str, limit=100) -> list[dict]:
    try:
        out = _gh(["issue", "list", "-R", repo, "--label", "undocumented", "--state", "open", "--limit", str(limit),
                   "--json", "number,title,body,assignees,createdAt,url,labels"])
    except subprocess.CalledProcessError:
        return []
    issues = json.loads(out or "[]")
    for i in issues:
        m = re.search(r"^asked:\s*(\d+)", i.get("body") or "", re.M)
        i["asked"] = int(m.group(1)) if m else 1
    return sorted(issues, key=lambda i: -i["asked"])

def tokens(s: str) -> set:
    return set(TOKEN_RE.findall((s or "").lower()))

def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0

def find_duplicate(repo: str, question: str, threshold: float) -> dict | None:
    best, best_s = None, 0.0
    for i in open_gaps(repo):
        qm = re.search(r"## Question\n+(.*?)(?:\n## |\Z)", i.get("body") or "", re.S)
        s = max(similarity(question, i["title"]), similarity(question, qm.group(1) if qm else ""))
        if s > best_s:
            best, best_s = i, s
    return best if best_s >= threshold else None

def codeowner(base_path: Path, area: str) -> str | None:
    """Longest matching prefix in CODEOWNERS for collection/<area>."""
    f = base_path / "CODEOWNERS"
    if not f.exists():
        return None
    target = f"{ITEMS_DIR}/{area}".rstrip("/") + "/"
    best, best_len = None, -1
    for ln in f.read_text().splitlines():
        ln = ln.split("#")[0].strip()
        if not ln:
            continue
        pat, *owners = ln.split()
        pat = pat.rstrip("/") + "/"
        if target.startswith(pat) and len(pat) > best_len and owners:
            best, best_len = owners[0], len(pat)
    return best

def issue_body(question, base, area, owner, looked, partial, alias, asked=1, memory=None):
    today = dt.date.today().isoformat()
    return f"""asked: {asked}
asked-public: 0
base: {base}
area: {area or ''}
owner: {owner or ''}
first-seen: {today}
closed-by:
memory: {memory or ''}

## Question
{question}

## Where the agent looked
{looked or '(not given)'}

## Partial answer
{partial or '(none)'}

## Asked again
- {today} {alias}: first ask
"""

LABELS = {"undocumented": ("A question the knowledge base could not answer", "d93f0b"),
          "needs-expert": ("Waiting for the area owner to write the topic", "fbca04")}
_labels_ready: set = set()

def ensure_labels(repo: str):
    """`gh issue create --label` fails when a label does not exist in the repo; a fresh repo has none of
    ours. `gh label create --force` creates or updates, so it is safe to run once per repo per process."""
    if repo in _labels_ready or DRY:
        return
    for name, (desc, color) in LABELS.items():
        _gh(["label", "create", name, "-R", repo, "--force", "--description", desc, "--color", color], mutate=True)
    _labels_ready.add(repo)

def create_issue(repo: str, title: str, body: str, owner: str | None) -> str:
    ensure_labels(repo)
    args = ["issue", "create", "-R", repo, "--title", title, "--body", body, "--label", ",".join(LABELS)]
    if owner:
        args += ["--assignee", owner.lstrip("@")]
    return _gh(args, mutate=True).strip() or f"(dry-run) {repo} new issue: {title}"

def bump_issue(repo: str, issue: dict, question: str, alias: str, context: str | None) -> str:
    body = issue.get("body") or ""
    n = issue.get("asked", 1) + 1
    body = re.sub(r"^asked:\s*\d+", f"asked: {n}", body, count=1, flags=re.M)
    body = body.rstrip("\n") + f"\n- {dt.date.today().isoformat()} {alias}: {question[:120]}\n"
    _gh(["issue", "edit", "-R", repo, str(issue["number"]), "--body", body], mutate=True)
    _gh(["issue", "comment", "-R", repo, str(issue["number"]), "--body",
         f"Asked again by @{alias}: {question}" + (f"\n\nContext: {context}" if context else "")], mutate=True)
    return f"{issue.get('url', '#' + str(issue['number']))} (asked: {n})"
