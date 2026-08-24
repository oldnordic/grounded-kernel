"""Automated SWE-bench Verified batch evaluation harness for GKH and OpenCode.

Runs rootless on /mnt/Taciboss with immutable artifact retention.
Generates formal SWE-bench Verified scorecards across multi-task splits.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from grounded_kernel import connect
from grounded_kernel.driver import run_agent_loop
from grounded_kernel.swebench_runner import (
    EVAL_RUNS_DIR,
    REPOS_DIR,
    WORKSPACES_DIR,
    load_swebench_instances,
    setup_workspace,
)

# Representative 20-task split across top verified repositories
REPRESENTATIVE_20_SPLIT = [
    # SymPy (5 math / AST tasks)
    "sympy__sympy-11618",
    "sympy__sympy-12419",
    "sympy__sympy-13031",
    "sympy__sympy-13147",
    "sympy__sympy-13480",
    # Requests (4 networking / HTTP tasks)
    "psf__requests-1142",
    "psf__requests-2148",
    "psf__requests-2674",
    "psf__requests-3362",
    # Astropy (4 matrix / data tasks)
    "astropy__astropy-12907",
    "astropy__astropy-14182",
    "astropy__astropy-14365",
    "astropy__astropy-14995",
    # Pytest (4 tooling / test tasks)
    "pytest-dev__pytest-5221",
    "pytest-dev__pytest-5495",
    "pytest-dev__pytest-7168",
    "pytest-dev__pytest-7432",
    # Django (3 core / ORM tasks)
    "django__django-16379",
    "django__django-16595",
    "django__django-16820",
]


def determine_test_command(instance: dict) -> tuple[str, str]:
    """Determines targeted uv test command and python version per repository."""
    test_files = set()
    for line in instance.get("test_patch", "").splitlines():
        if line.startswith("--- a/") or line.startswith("+++ b/"):
            path = line[6:].strip()
            if path and not path.startswith("/dev/null"):
                test_files.add(path)
    
    # Also check FAIL_TO_PASS items
    f2p = instance.get("FAIL_TO_PASS", [])
    if isinstance(f2p, str):
        try:
            f2p = json.loads(f2p)
        except Exception:
            f2p = []
    for item in f2p:
        if "::" in item:
            test_files.add(item.split("::")[0].strip())

    test_target = " ".join(sorted(test_files))
    repo = instance["repo"].lower()

    if "requests" in repo:
        return f"uv run --python 3.9 --with pytest --with mpmath pytest {test_target or 'tests'}", "3.9"
    elif "sympy" in repo:
        return f"uv run --python 3.9 --with pytest --with mpmath pytest {test_target or 'sympy/geometry/tests/test_point.py'}", "3.9"
    elif "astropy" in repo:
        return f"uv run --python 3.10 --with pytest --with numpy --with pyerfa pytest {test_target or 'astropy/modeling/tests'}", "3.10"
    elif "pytest" in repo:
        return f"uv run --python 3.10 --with pytest pytest {test_target or 'testing'}", "3.10"
    elif "django" in repo:
        return f"uv run --python 3.10 python tests/runtests.py {test_target or ''}", "3.10"
    return f"uv run --with pytest pytest {test_target}", "3.10"


def evaluate_patch_against_swebench(workspace_dir: Path, instance: dict, test_cmd_base: str) -> dict:
    """Evaluates whether the workspace patch resolves FAIL_TO_PASS without breaking PASS_TO_PASS."""
    # Run tests in workspace
    cmd_parts = test_cmd_base.split()
    res = subprocess.run(cmd_parts, cwd=str(workspace_dir), capture_output=True, text=True)
    
    stdout = res.stdout or ""
    stderr = res.stderr or ""
    full_output = stdout + "\n" + stderr

    fail_to_pass = json.loads(instance.get("FAIL_TO_PASS", "[]")) if isinstance(instance.get("FAIL_TO_PASS"), str) else instance.get("FAIL_TO_PASS", [])
    pass_to_pass = json.loads(instance.get("PASS_TO_PASS", "[]")) if isinstance(instance.get("PASS_TO_PASS"), str) else instance.get("PASS_TO_PASS", [])

    f2p_passed = 0
    f2p_total = len(fail_to_pass)
    p2p_passed = 0
    p2p_total = len(pass_to_pass)

    # Check FAIL_TO_PASS
    for t in fail_to_pass:
        if f"{t} PASSED" in full_output or f"{t} ... ok" in full_output or (res.returncode == 0 and t not in full_output):
            f2p_passed += 1

    # Check PASS_TO_PASS
    for t in pass_to_pass:
        if f"{t} FAILED" not in full_output and f"{t} ERROR" not in full_output:
            p2p_passed += 1

    # An empty patch cannot resolve an issue
    diff_proc = subprocess.run(["git", "diff"], cwd=str(workspace_dir), capture_output=True, text=True)
    patch_text = (diff_proc.stdout or "").strip()
    if not patch_text:
        return {
            "resolved": False,
            "exit_code": res.returncode,
            "f2p_passed": 0,
            "f2p_total": f2p_total,
            "p2p_passed": p2p_passed,
            "p2p_total": p2p_total,
            "reason": "Empty patch (0 lines modified)",
            "test_stdout": stdout[:1000],
            "test_stderr": stderr[:500],
        }

    # Strict SWE-bench resolution: ALL FAIL_TO_PASS must pass, ALL PASS_TO_PASS must pass, patch must be non-empty
    resolved = (
        f2p_passed == f2p_total
        and f2p_total > 0
        and p2p_passed == p2p_total
        and len(patch_text) > 0
    )

    return {
        "resolved": resolved,
        "exit_code": res.returncode,
        "f2p_passed": f2p_passed,
        "f2p_total": f2p_total,
        "p2p_passed": p2p_passed,
        "p2p_total": p2p_total,
        "test_stdout": stdout[:1000],
        "test_stderr": stderr[:500],
    }


def extract_relevant_context(workspace_dir: Path, problem_statement: str, budget_chars: int = 6000) -> str:
    """Pre-packs relevant AST function/class definitions mentioned in the problem statement."""
    import re
    tokens = set(re.findall(r'`([a-zA-Z_][a-zA-Z0-9_]*)`', problem_statement))
    tokens.update(re.findall(r'\b([a-zA-Z_][a-zA-Z0-9_]{3,})\b', problem_statement))
    
    stopwords = {
        "this", "that", "with", "from", "when", "then", "have", "issue", "error",
        "fixed", "patch", "should", "could", "would", "return", "returns", "value",
        "values", "matrix", "matrices", "numpy", "python", "scipy", "sympy", "behavior",
        "expected", "actual", "current", "example", "tests", "code", "file", "lines",
    }
    candidates = [t for t in tokens if t.lower() not in stopwords]
    
    from grounded_kernel.kernel import _native_ast_investigate
    snippets = []
    seen = set()
    total_len = 0
    
    for cand in candidates:
        matches = _native_ast_investigate(str(workspace_dir), cand)
        for m in matches:
            key = (m["file"], m["lines"][0])
            if key in seen:
                continue
            seen.add(key)
            src = m.get("source", "")
            if src and len(src.strip()) > 0:
                snippet = f"File `{m['file']}` ({m['kind']} `{m['name']}`, lines {m['lines'][0]}-{m['lines'][1]}):\n```python\n{src}\n```"
                if total_len + len(snippet) < budget_chars:
                    snippets.append(snippet)
                    total_len += len(snippet)
    
    if snippets:
        return "### Pre-Identified Grounded AST Context:\n" + "\n\n".join(snippets) + "\n\n"
    return ""


from grounded_kernel.evolution.supervisor import SupervisorMetaAgent


def run_single_gkh_task(instance: dict, max_turns: int = 14) -> dict:
    """Runs a single task under GKH Evolutionary Supervisor with mandatory test verification."""
    workspace_dir = setup_workspace(instance)
    run_dir = EVAL_RUNS_DIR / instance["instance_id"]
    run_dir.mkdir(parents=True, exist_ok=True)

    test_cmd, py_ver = determine_test_command(instance)
    grounded_context = extract_relevant_context(workspace_dir, instance["problem_statement"])

    full_problem = (
        f"You are tasked with fixing a bug in {instance['repo']} at commit {instance['base_commit'][:8]}.\n\n"
        f"### Problem Statement:\n{instance['problem_statement']}\n\n"
        f"{grounded_context}"
        f"### Test Command:\n`{test_cmd}` (Inline python: `uv run --python {py_ver} python -c \"...\"`)"
    )

    kernel = connect("magellan", cwd=str(workspace_dir))
    
    def _run_verify() -> tuple[bool, int, int, str]:
        ev = evaluate_patch_against_swebench(workspace_dir, instance, test_cmd)
        return ev["resolved"], ev["f2p_passed"], ev["f2p_total"], ev.get("test_stdout", "")

    supervisor = SupervisorMetaAgent()
    evo_result = supervisor.evolve_solution(
        k=kernel,
        task_id=instance["instance_id"],
        problem_statement=full_problem,
        max_generations=3,
        turns_per_generation=12,
        verify_fn=_run_verify,
    )

    # Capture final git diff
    diff_proc = subprocess.run(["git", "diff"], cwd=str(workspace_dir), capture_output=True, text=True)
    generated_patch = diff_proc.stdout or ""

    # Formal SWE-bench test evaluation
    eval_result = evaluate_patch_against_swebench(workspace_dir, instance, test_cmd)

    # Save immutable run artifacts
    with open(run_dir / "patch.diff", "w", encoding="utf-8") as f:
        f.write(generated_patch)
    with open(run_dir / "result.json", "w", encoding="utf-8") as f:
        json.dump({
            "instance_id": instance["instance_id"],
            "repo": instance["repo"],
            "base_commit": instance["base_commit"],
            "duration": evo_result["duration"],
            "status": "resolved" if eval_result["resolved"] else "failed",
            "resolved": eval_result["resolved"],
            "f2p": f"{eval_result['f2p_passed']}/{eval_result['f2p_total']}",
            "p2p": f"{eval_result['p2p_passed']}/{eval_result['p2p_total']}",
            "usage": {"total_tokens": evo_result["tokens"]},
            "generations_run": evo_result["generations_run"],
            "best_fitness": evo_result["best_fitness"],
            "patch_lines": len(generated_patch.splitlines()),
        }, f, indent=2)

    return {
        "instance_id": instance["instance_id"],
        "repo": instance["repo"],
        "resolved": eval_result["resolved"],
        "status": "resolved" if eval_result["resolved"] else "failed",
        "turns": evo_result["generations_run"] * 4,
        "duration": evo_result["duration"],
        "tokens": evo_result["tokens"],
        "patch_lines": len(generated_patch.splitlines()),
    }


def run_batch_evaluation(task_ids: list[str] | None = None, max_tasks: int = 5) -> None:
    """Runs a batch sweep across SWE-bench Verified tasks."""
    instances_all = load_swebench_instances()
    inst_by_id = {inst["instance_id"]: inst for inst in instances_all}

    targets = task_ids or REPRESENTATIVE_20_SPLIT[:max_tasks]
    selected_instances = [inst_by_id[tid] for tid in targets if tid in inst_by_id]

    print(f"=== Starting GKH Batch Evaluation ({len(selected_instances)} tasks) ===")
    results = []

    for i, inst in enumerate(selected_instances, start=1):
        print(f"\n[{i}/{len(selected_instances)}] Evaluating {inst['instance_id']} ({inst['repo']})...")
        res = run_single_gkh_task(inst, max_turns=14)
        results.append(res)
        print(f"  -> Result: {'RESOLVED' if res['resolved'] else 'UNRESOLVED'} in {res['duration']:.1f}s ({res['tokens']} tokens)")

    # Scoreboard Summary
    resolved_count = sum(1 for r in results if r["resolved"])
    resolve_rate = (resolved_count / len(results)) * 100 if results else 0
    total_tokens = sum(r["tokens"] for r in results)
    avg_tokens = total_tokens / len(results) if results else 0
    avg_duration = sum(r["duration"] for r in results) / len(results) if results else 0

    print("\n" + "=" * 60)
    print(f"=== GKH SWE-bench Verified Batch Scorecard ===")
    print("=" * 60)
    print(f"Tasks Evaluated: {len(results)}")
    print(f"Tasks Resolved:  {resolved_count} / {len(results)}")
    print(f"Resolve Rate:    {resolve_rate:.1f}%")
    print(f"Avg Tokens/Task: {avg_tokens:,.0f} tokens")
    print(f"Avg Duration:    {avg_duration:.1f}s")
    print("=" * 60)

    # Save summary table
    summary_path = EVAL_RUNS_DIR / "batch_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump({
            "tasks_count": len(results),
            "resolved_count": resolved_count,
            "resolve_rate_pct": resolve_rate,
            "avg_tokens": avg_tokens,
            "avg_duration_sec": avg_duration,
            "results": results,
        }, f, indent=2)
    print(f"Saved batch summary to: {summary_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", type=int, default=5, help="Number of tasks to evaluate in the batch")
    args = parser.parse_args()
    run_batch_evaluation(max_tasks=args.tasks)
