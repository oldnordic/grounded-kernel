"""GKH GitOps Plugin (gitops).

Provides `k.git_status`, `k.git_diff`, `k.git_log`, and guarded `k.git_commit`:
- Read operations are receipted and bounded
- k.git_commit enforces:
  (a) refusal outside registered repos or campaign worktree
  (b) 'gkh: ' message prefix
  (c) banned-pattern scan on staged diff
  (d) returns post-commit log and status proof
  (e) NO push verb exists
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Any, List, Optional

from ..responses import Response
from ..registry import RepoRegistry, get_registry_path


_MANIFEST = {
    "name": "gitops",
    "purpose": "gitops receipted repository inspection and guarded mutations",
}

VERBS = {
    "git_status": "git_status(path: str = '.') -> porcelain status with branch info",
    "git_diff": "git_diff(path: str = '.', staged: bool = False) -> git diff output",
    "git_log": "git_log(path: str = '.', limit: int = 10) -> commit log history",
    "git_commit": "git_commit(path: str = '.', message: str = '', files: list = None) -> guarded commit with proof",
}


def manifest() -> Dict[str, str]:
    return dict(_MANIFEST)


BANNED_PATTERNS = [
    r"\btodo!\b",
    r"\bunimplemented!\b",
    r"(?://|#)\s*todo\b",
    r"(?://|#)\s*fixme\b",
    r"(?://|#)\s*hack\b",
    r"(?://|#)\s*xxx\b",
    r"(?://|#)\s*for\s*now\b",
    r"\bplaceholder\b",
    r"\btemporary\b",
    r"\bTODO\b",
    r"\bFIXME\b",
    r"\bHACK\b",
    r"\bXXX\b",
]


def git_status(ctx, path: str = ".", budget: int = 400) -> Response:
    """Read-only receipted git status with branch info."""
    receipts: list = []
    p = Path(path).resolve()
    res = ctx.run(["git", "status", "--porcelain", "-b"], receipts, cwd=str(p))
    payload = {
        "available": (res.returncode == 0),
        "path": str(p),
        "status": res.stdout,
    }
    if res.returncode != 0:
        payload["error"] = res.stderr or "git status failed"
    return ctx.respond(payload, receipts, budget=budget)


def git_diff(ctx, path: str = ".", staged: bool = False, budget: int = 400) -> Response:
    """Read-only receipted git diff (working tree or staged)."""
    receipts: list = []
    p = Path(path).resolve()
    cmd = ["git", "diff", "--staged"] if staged else ["git", "diff"]
    res = ctx.run(cmd, receipts, cwd=str(p))
    payload = {
        "available": (res.returncode == 0),
        "path": str(p),
        "staged": staged,
        "diff": res.stdout,
    }
    if res.returncode != 0:
        payload["error"] = res.stderr or "git diff failed"
    return ctx.respond(payload, receipts, budget=budget)


def git_log(ctx, path: str = ".", limit: int = 10, budget: int = 400) -> Response:
    """Read-only receipted git log for last N commits."""
    receipts: list = []
    p = Path(path).resolve()
    res = ctx.run(["git", "log", f"-n{limit}", "--oneline"], receipts, cwd=str(p))
    payload = {
        "available": (res.returncode == 0),
        "path": str(p),
        "limit": limit,
        "log": res.stdout,
    }
    if res.returncode != 0:
        payload["error"] = res.stderr or "git log failed"
    return ctx.respond(payload, receipts, budget=budget)


def git_commit(
    ctx,
    path: str = ".",
    message: str = "",
    files: Optional[List[str]] = None,
    budget: int = 400,
) -> Response:
    """Guarded git commit with registered-repo checks, banned pattern scan, and proof receipt."""
    receipts: list = []
    p = Path(path).resolve()

    # Guard (a): Refuse outside registered repo or campaign worktree
    reg = RepoRegistry(get_registry_path())
    registered_paths = [Path(entry.get("path", "")).resolve() for entry in reg.list_all().values() if entry.get("path")]

    is_registered = any(p == rp or rp in p.parents for rp in registered_paths)
    is_campaign_worktree = any(part == "worktrees" for part in p.parts) or ((p / ".git").is_file())

    if not is_registered and not is_campaign_worktree:
        payload = {
            "available": False,
            "error": f"Refused: path '{p}' is not a registered repository or campaign worktree.",
        }
        return ctx.respond(payload, receipts, budget=budget)

    # Stage files
    if files:
        stage_cmd = ["git", "add"] + files
    else:
        stage_cmd = ["git", "add", "-A"]
    stage_res = ctx.run(stage_cmd, receipts, cwd=str(p))
    if stage_res.returncode != 0:
        payload = {
            "available": False,
            "error": f"Failed to stage files: {stage_res.stderr or stage_res.stdout}",
        }
        return ctx.respond(payload, receipts, budget=budget)

    # Guard (c): Banned-pattern scan of staged diff
    diff_res = ctx.run(["git", "diff", "--staged"], receipts, cwd=str(p))
    staged_diff = diff_res.stdout

    for line in staged_diff.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            for pat in BANNED_PATTERNS:
                if re.search(pat, line, re.IGNORECASE):
                    payload = {
                        "available": False,
                        "error": f"Refused: staged diff contains banned pattern '{pat}' in line: {line.strip()}",
                    }
                    return ctx.respond(payload, receipts, budget=budget)

    # Guard (b): Message prefix 'gkh: '
    msg_clean = message.strip() if message else "mutation commit"
    if not msg_clean.startswith("gkh:"):
        msg_clean = f"gkh: {msg_clean}"

    # Commit execution
    commit_res = ctx.run(["git", "commit", "-m", msg_clean], receipts, cwd=str(p))
    if commit_res.returncode != 0:
        payload = {
            "available": False,
            "error": f"git commit failed: {commit_res.stderr or commit_res.stdout}",
        }
        return ctx.respond(payload, receipts, budget=budget)

    # Proof log and status
    log_res = ctx.run(["git", "log", "-1", "--format=%H %s"], receipts, cwd=str(p))
    status_res = ctx.run(["git", "status", "--porcelain"], receipts, cwd=str(p))

    commit_hash = log_res.stdout.split()[0] if log_res.stdout else ""
    payload = {
        "available": True,
        "commit_hash": commit_hash,
        "message": msg_clean,
        "proof_log": log_res.stdout.strip(),
        "proof_status": status_res.stdout.strip(),
    }
    return ctx.respond(payload, receipts, budget=budget)
