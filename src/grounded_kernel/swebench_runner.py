"""Hermetic SWE-bench Verified evaluation runner for Grounded Kernel Harness (GKH).

Runs completely rootless/unprivileged using local storage on /mnt/Taciboss.
Zero OS bloat: uses uv ephemeral environments and git worktrees.
All run logs, receipts, and git patches are preserved immutably.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from grounded_kernel import connect
from grounded_kernel.driver import run_agent_loop

SWEBENCH_ROOT = Path("/mnt/Taciboss/swebench")
CACHE_DIR = SWEBENCH_ROOT / "cache"
REPOS_DIR = SWEBENCH_ROOT / "repos"
WORKSPACES_DIR = SWEBENCH_ROOT / "workspaces"
EVAL_RUNS_DIR = SWEBENCH_ROOT / "eval_runs"

for d in (CACHE_DIR, REPOS_DIR, WORKSPACES_DIR, EVAL_RUNS_DIR):
    d.mkdir(parents=True, exist_ok=True)

os.environ["HF_HOME"] = str(CACHE_DIR)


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
        subprocess.run(["git", "clone", "--bare", github_url, str(mirror_dir)], check=True)

    if workspace_dir.exists():
        subprocess.run(["git", "worktree", "remove", "--force", str(workspace_dir)], cwd=str(mirror_dir), capture_output=True)
        if workspace_dir.exists():
            import shutil
            shutil.rmtree(workspace_dir, ignore_errors=True)

    print(f"Checking out base commit {instance['base_commit'][:8]} for {instance['instance_id']}...")
    subprocess.run(
        ["git", "worktree", "add", "--force", "--detach", str(workspace_dir), instance["base_commit"]],
        cwd=str(mirror_dir),
        check=True,
    )

    return workspace_dir


def run_gkh_swebench_task(instance: dict, max_turns: int = 15, python_version: str = "3.9") -> dict:
    """Executes a single SWE-bench task using the Grounded Kernel Harness (GKH)."""
    workspace_dir = setup_workspace(instance)
    run_dir = EVAL_RUNS_DIR / instance["instance_id"]
    run_dir.mkdir(parents=True, exist_ok=True)

    test_cmd_hint = f"uv run --python {python_version} --with pytest --with mpmath pytest"

    prompt = (
        f"You are tasked with fixing a bug in {instance['repo']} at commit {instance['base_commit'][:8]}.\n\n"
        f"### Problem Statement:\n{instance['problem_statement']}\n\n"
        f"### Instructions:\n"
        f"1. Use `k.search()` and `k.read()` to investigate the codebase and identify the root cause.\n"
        f"2. Apply targeted edits using `k.patch()`.\n"
        f"3. Run reproduction tests and verification using `k.exec('{test_cmd_hint} ...')`.\n"
        f"4. Verify both standard and edge cases (e.g. different dimension points).\n"
        f"5. Once verified, output DONE."
    )

    kernel = connect("magellan", cwd=str(workspace_dir))
    start_time = time.time()
    
    loop_result = run_agent_loop(kernel, prompt, max_turns=max_turns)
    duration = time.time() - start_time

    # Capture final git diff
    diff_proc = subprocess.run(["git", "diff"], cwd=str(workspace_dir), capture_output=True, text=True)
    generated_patch = diff_proc.stdout or ""

    receipts = loop_result.get("receipts", [])
    turns_count = len(receipts)

    # Save immutable run artifacts
    with open(run_dir / "patch.diff", "w", encoding="utf-8") as f:
        f.write(generated_patch)
    with open(run_dir / "result.json", "w", encoding="utf-8") as f:
        json.dump({
            "instance_id": instance["instance_id"],
            "repo": instance["repo"],
            "base_commit": instance["base_commit"],
            "duration": duration,
            "status": loop_result.get("status", "UNKNOWN"),
            "turns": turns_count,
            "usage": loop_result.get("usage", {}),
            "patch_lines": len(generated_patch.splitlines()),
        }, f, indent=2)

    return {
        "instance_id": instance["instance_id"],
        "status": loop_result.get("status", "UNKNOWN"),
        "turns": turns_count,
        "usage": loop_result.get("usage", {}),
        "duration": duration,
        "patch_length": len(generated_patch),
        "run_dir": str(run_dir),
    }


def run_opencode_swebench_task(instance: dict, timeout_sec: int = 600, python_version: str = "3.9") -> dict:
    """Executes a single SWE-bench task using the OpenCode tool agent."""
    import sqlite3
    from grounded_kernel.opencode_eval import OPENCODE_BIN, OPENCODE_MODEL, get_opencode_session_ids, get_new_opencode_session_tokens

    repo_name = instance["repo"].replace("/", "__")
    mirror_dir = REPOS_DIR / repo_name
    workspace_dir = WORKSPACES_DIR / f"opencode_{instance['instance_id']}"
    run_dir = EVAL_RUNS_DIR / f"opencode_{instance['instance_id']}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # Setup isolated worktree
    if workspace_dir.exists():
        subprocess.run(["git", "worktree", "remove", "--force", str(workspace_dir)], cwd=str(mirror_dir), capture_output=True)
        if workspace_dir.exists():
            import shutil
            shutil.rmtree(workspace_dir, ignore_errors=True)

    subprocess.run(
        ["git", "worktree", "add", "--force", "--detach", str(workspace_dir), instance["base_commit"]],
        cwd=str(mirror_dir),
        check=True,
    )

    test_cmd_hint = f"uv run --python {python_version} --with pytest --with mpmath pytest"

    prompt = (
        f"You are tasked with fixing a bug in {instance['repo']} at commit {instance['base_commit'][:8]}.\n\n"
        f"### Problem Statement:\n{instance['problem_statement']}\n\n"
        f"### Instructions:\n"
        f"1. Investigate the codebase and identify the root cause.\n"
        f"2. Apply targeted edits.\n"
        f"3. Run reproduction tests and verification using `{test_cmd_hint} ...`.\n"
        f"4. Verify both standard and edge cases.\n"
        f"5. Once verified, finalize your response."
    )

    prior_ids = get_opencode_session_ids()
    start_time = time.time()

    cmd = [
        OPENCODE_BIN,
        "run",
        "-m",
        OPENCODE_MODEL,
        "--auto",
        "--pure",  # no external plugins: opencode-plugin-envoy re-roots the
        # session's project dir to whatever dir envoy considers current
        # (2026-08-23: all bench sessions landed in grounded-kernel, and one
        # run repointed that repo's origin to sympy and checked out a sympy
        # commit inside it). Verified by probe: --pure => session directory
        # matches the subprocess cwd.
        prompt,
    ]

    try:
        # opencode resolves its project dir from the PWD env var, NOT the
        # process cwd (verified by controlled probes 2026-08-23: subprocess
        # cwd=worktree + inherited PWD => session rooted at the caller's
        # PWD; correcting PWD => session rooted at the worktree). Without
        # this, bench sessions ran inside the orchestrator's repo and one
        # run rewrote that repo's remote/HEAD.
        run_env = {**os.environ, "PWD": str(workspace_dir)}
        proc = subprocess.run(
            cmd,
            cwd=str(workspace_dir),
            env=run_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_sec,
        )
        duration = time.time() - start_time
        status = "COMPLETED" if proc.returncode == 0 else f"EXIT_{proc.returncode}"
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
    except subprocess.TimeoutExpired as e:
        duration = time.time() - start_time
        status = "TIMEOUT"
        stdout = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")

    inp_tokens, out_tokens, total_tokens = get_new_opencode_session_tokens(prior_ids)

    # Capture final git diff
    diff_proc = subprocess.run(["git", "diff"], cwd=str(workspace_dir), capture_output=True, text=True)
    generated_patch = diff_proc.stdout or ""

    # Save immutable run artifacts
    with open(run_dir / "patch.diff", "w", encoding="utf-8") as f:
        f.write(generated_patch)
    with open(run_dir / "stdout.log", "w", encoding="utf-8") as f:
        f.write(stdout)
    with open(run_dir / "stderr.log", "w", encoding="utf-8") as f:
        f.write(stderr)
    with open(run_dir / "result.json", "w", encoding="utf-8") as f:
        json.dump({
            "instance_id": instance["instance_id"],
            "repo": instance["repo"],
            "base_commit": instance["base_commit"],
            "duration": duration,
            "status": status,
            "usage": {
                "prompt_tokens": inp_tokens,
                "completion_tokens": out_tokens,
                "total_tokens": total_tokens,
            },
            "patch_lines": len(generated_patch.splitlines()),
        }, f, indent=2)

    return {
        "instance_id": instance["instance_id"],
        "status": status,
        "usage": {
            "prompt_tokens": inp_tokens,
            "completion_tokens": out_tokens,
            "total_tokens": total_tokens,
        },
        "duration": duration,
        "patch_length": len(generated_patch),
        "run_dir": str(run_dir),
    }
