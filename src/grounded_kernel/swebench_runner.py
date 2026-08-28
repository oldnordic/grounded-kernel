"""Hermetic SWE-bench Verified evaluation runner for Grounded Kernel Harness (GKH).

Runs completely rootless/unprivileged using local storage on /mnt/Taciboss.
Zero OS bloat: uses uv ephemeral environments and git worktrees.
All run logs, receipts, and git patches are preserved immutably.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from grounded_kernel.receipts import run_command

SWEBENCH_ROOT = Path("/mnt/Taciboss/swebench")
CACHE_DIR = SWEBENCH_ROOT / "cache"
REPOS_DIR = SWEBENCH_ROOT / "repos"
WORKSPACES_DIR = SWEBENCH_ROOT / "workspaces"
EVAL_RUNS_DIR = SWEBENCH_ROOT / "eval_runs"

for d in (CACHE_DIR, REPOS_DIR, WORKSPACES_DIR, EVAL_RUNS_DIR):
    d.mkdir(parents=True, exist_ok=True)

os.environ["HF_HOME"] = str(CACHE_DIR)


def _run_checked(argv: list[str], cwd: str, timeout: int):
    """check=True semantics on top of the receipts layer: run via run_command,
    then raise CalledProcessError on non-zero exit exactly as subprocess.run
    with check=True did."""
    receipt = run_command(argv, cwd=cwd, timeout=timeout)
    if receipt.returncode != 0:
        raise subprocess.CalledProcessError(
            receipt.returncode, list(receipt.argv), output=receipt.stdout, stderr=receipt.stderr
        )
    return receipt


def load_swebench_instances(repo_filter: str | None = None) -> list[dict]:
    """Loads SWE-bench Verified instances from the cached Hugging Face dataset."""
    from datasets import load_dataset

    ds = load_dataset("princeton-nlp/SWE-bench_Verified", split="test")
    instances = []
    for item in ds:
        if repo_filter and repo_filter.lower() not in item["repo"].lower():
            continue
        instances.append(dict(item))
    return instances


def setup_workspace(instance: dict) -> Path:
    """Clones or caches the base git repository and creates an isolated workspace worktree."""
    repo_name = instance["repo"].replace("/", "__")
    mirror_dir = REPOS_DIR / repo_name
    workspace_dir = WORKSPACES_DIR / instance["instance_id"]

    if not mirror_dir.exists():
        github_url = f"https://github.com/{instance['repo']}.git"
        print(f"Cloning mirror for {instance['repo']} -> {mirror_dir}...")
        _run_checked(["git", "clone", "--bare", github_url, str(mirror_dir)], cwd=os.getcwd(), timeout=3600)

    if workspace_dir.exists():
        run_command(["git", "worktree", "remove", "--force", str(workspace_dir)], cwd=str(mirror_dir), timeout=60)
        if workspace_dir.exists():
            import shutil
            shutil.rmtree(workspace_dir, ignore_errors=True)

    print(f"Checking out base commit {instance['base_commit'][:8]} for {instance['instance_id']}...")
    _run_checked(
        ["git", "worktree", "add", "--force", "--detach", str(workspace_dir), instance["base_commit"]],
        cwd=str(mirror_dir),
        timeout=600,
    )

    return workspace_dir


