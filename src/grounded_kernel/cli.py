"""Command-line interface for the Grounded Kernel Harness (GKH).

Exposes:
- gkh run: Single agent episode (directed fix / verification)
- gkh evolve: Autonomous overnight evolutionary loop (Autoresearch mechanics)
- gkh status: Walk-away status readout (results.tsv tail, git log, keep/discard counts)
"""

import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

from grounded_kernel.driver import run_agent_loop
from grounded_kernel.evolution.learning_log import append_results_tsv
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.kernel import Kernel, connect


def check_llm_health(base_url: Optional[str] = None) -> Tuple[bool, str]:
    """Health-checks the configured LLM endpoint.
    Returns (is_healthy, message).
    """
    target_url = base_url or os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
    # Normalize url to probe health or models endpoint
    probe_url = target_url.rstrip("/")
    if probe_url.endswith("/v1"):
        probe_url = f"{probe_url}/models"
    else:
        probe_url = f"{probe_url}/health"

    try:
        req = urllib.request.Request(probe_url, headers={"User-Agent": "GKH-HealthCheck/1.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            if resp.status in (200, 204):
                return True, f"LLM endpoint is healthy: {target_url}"
    except Exception as ex:
        pass

    msg = (
        f"❌ [GKH HEALTH ERROR] LLM endpoint unreachable at '{target_url}'.\n\n"
        "To run GKH locally with zero cloud quota, start your local llama-server:\n"
        "  llama-server -m <path-to-gguf> --port 8080 -ngl 99 -c 8192\n\n"
        "Or configure GKH_LLM_BASE_URL to an active endpoint:\n"
        "  export GKH_LLM_BASE_URL=\"http://127.0.0.1:8080/v1\"\n"
    )
    return False, msg


def acquire_pid_lock(pid_file: Path, force: bool = False) -> bool:
    """Acquires a process lockfile to prevent concurrent GPU/CPU execution collisions."""
    if pid_file.exists():
        try:
            old_pid = int(pid_file.read_text(encoding="utf-8").strip())
            # Check if process is still alive
            os.kill(old_pid, 0)
            if not force:
                print(f"⚠️ [GKH SAFETY REFUSAL] Another GKH process is running (PID {old_pid}).")
                print(f"Lockfile: {pid_file}")
                print("Pass --force to override if this is a stale lockfile.")
                return False
        except (OSError, ValueError):
            # Process is not running or stale file
            pass

    try:
        pid_file.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except Exception as ex:
        print(f"⚠️ Failed to write PID lockfile {pid_file}: {ex}")
        return False


def release_pid_lock(pid_file: Path) -> None:
    """Releases the process lockfile."""
    try:
        if pid_file.exists():
            pid_file.unlink()
    except Exception:
        pass


def format_status_report(cwd: Path) -> str:
    """Generates the walk-away status readout from results.tsv, git log, and runtime signals."""
    tsv_file = cwd / "results.tsv"
    stop_file = cwd / ".stop_evolution"
    pid_file = cwd / ".gkh.pid"

    lines = []
    lines.append("============================================================")
    lines.append("=== GKH AUTORESEARCH STATUS ===")
    lines.append("============================================================")

    # 1. Process & Signal status
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            lines.append(f"🟢 Active Execution: RUNNING (PID {pid})")
        except Exception:
            lines.append("⚪ Active Execution: IDLE (Stale PID file detected)")
    else:
        lines.append("⚪ Active Execution: IDLE")

    if stop_file.exists():
        lines.append(f"🛑 Stop Condition: .stop_evolution PRESENT (loop halted)")
    else:
        lines.append(f"🟢 Stop Condition: READY (no stop file)")

    lines.append("")

    # 2. Results.tsv ledger
    if tsv_file.exists():
        tsv_lines = [l.strip() for l in tsv_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        if len(tsv_lines) <= 1:
            lines.append("📊 Results Ledger (results.tsv): Empty (Header only)")
        else:
            header = tsv_lines[0]
            records = tsv_lines[1:]
            
            keep_count = sum(1 for r in records if "\tkeep\t" in r or "\tkeep" in r)
            discard_count = sum(1 for r in records if "\tdiscard\t" in r or "\tdiscard" in r)
            base_count = sum(1 for r in records if "\tbase\t" in r or "\tbase" in r)
            
            lines.append(f"📊 Results Ledger: {len(records)} total entries (Keep: {keep_count}, Discard: {discard_count}, Base: {base_count})")
            lines.append("--- Last 20 Generations ---")
            lines.append(f"{'COMMIT':<10} {'SCORE':<10} {'STATUS':<10} {'DELTA':<8} {'DESCRIPTION'}")
            lines.append("-" * 65)
            
            for row in records[-20:]:
                parts = row.split("\t")
                if len(parts) >= 5:
                    c, s, st, d, desc = parts[0], parts[1], parts[2], parts[3], parts[4]
                    lines.append(f"{c:<10} {s:<10} {st:<10} {d:<8} {desc}")
                else:
                    lines.append(row)
    else:
        lines.append("📊 Results Ledger (results.tsv): Not found (No runs executed yet)")

    lines.append("")

    # 3. Git status
    try:
        branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=cwd, text=True).strip()
        git_log = subprocess.check_output(["git", "log", "-n", "5", "--oneline"], cwd=cwd, text=True).strip()
        lines.append(f"🌿 Git Branch: {branch or 'DETACHED'}")
        lines.append("📜 Recent Git Commits (Last 5):")
        for gl in git_log.splitlines():
            lines.append(f"  {gl}")
    except Exception as ex:
        lines.append(f"🌿 Git Info: Unavailable ({ex})")

    lines.append("============================================================")
    return "\n".join(lines)


def print_receipt_footer(cwd: Path) -> None:
    """Prints standard receipt footer for auditable verification."""
    supervisor = SupervisorMetaAgent()
    head = supervisor.git_get_head_commit(cwd)
    print("\n------------------------------------------------------------")
    print(f"📍 Working Directory: {cwd}")
    print(f"📜 Git HEAD Commit:  {head}")
    print(f"📊 Results Ledger:   {cwd / 'results.tsv'}")
    print("------------------------------------------------------------")


def format_inspect_report(k) -> str:
    """Renders visual ASCII/Unicode tree of the composed Grounded Kernel."""
    tree = k.inspect_tree().payload
    lines = []
    lines.append("============================================================")
    lines.append("=== GKH COMPOSED SYSTEM TREE ===")
    lines.append("============================================================")
    lines.append(f"Project:       {tree.get('project')} (cwd: {tree.get('cwd')})")
    lines.append(f"Git Head:      {tree.get('git_head') or '(none)'}")
    llm = tree.get("llm_endpoint", {})
    lines.append(f"LLM Endpoint:  {llm.get('base_url')} [Model: {llm.get('model')}]")
    lines.append("")

    plugins = tree.get("plugins", {})
    lines.append(f"📦 Mounted Plugins ({len(plugins)}):")
    plugin_items = list(plugins.items())
    for i, (p_name, p_desc) in enumerate(plugin_items):
        prefix = "└── " if i == len(plugin_items) - 1 else "├── "
        lines.append(f"  {prefix}{p_name}: {p_desc}")
    lines.append("")

    verbs = tree.get("verbs", [])
    lines.append(f"🛠️ Core Verbs ({len(verbs)}):")
    lines.append(f"  {', '.join(verbs[:12])}...")
    lines.append("")

    dynamic = tree.get("dynamic_plugins", [])
    lines.append(f"🧬 Dynamic Synthesized Plugins ({len(dynamic)}):")
    if dynamic:
        for d in dynamic:
            lines.append(f"  ├── {d}")
    else:
        lines.append("  (none)")
    lines.append("============================================================")
    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gkh",
        description="Grounded Kernel Harness (GKH) — Autonomous Self-Evolution CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # 1. gkh run
    p_run = subparsers.add_parser("run", help="Run a single agent episode")
    p_run.add_argument("--task", required=True, help="Task problem statement")
    p_run.add_argument("--target", default=None, help="Target file for single-file scope")
    p_run.add_argument("--wall-clock", type=float, default=None, help="Wall-clock timeout in seconds")
    p_run.add_argument("--verify-cmd", default=None, help="Verification command to evaluate solution")
    p_run.add_argument("--turns", type=int, default=10, help="Max turns for episode (default: 10)")
    p_run.add_argument("--force", action="store_true", help="Force execution ignoring existing pidfile")

    # 2. gkh evolve
    p_evolve = subparsers.add_parser("evolve", help="Run autonomous evolutionary loop")
    p_evolve.add_argument("--task", required=True, help="Problem statement / optimization goal")
    p_evolve.add_argument("--target", default=None, help="Single target file being evolved")
    p_evolve.add_argument("--targets", default=None, help="Comma-separated list of candidate target files")
    p_evolve.add_argument("--verify-cmd", required=True, help="Frozen verification command")
    p_evolve.add_argument("--forever", action="store_true", help="Run in continuous forever mode")
    p_evolve.add_argument("--wall-clock", type=float, default=28800.0, help="Wall clock budget in seconds (default: 8h)")
    p_evolve.add_argument("--turns-per-gen", type=int, default=4, help="Turns per generation episode (default: 4)")
    p_evolve.add_argument("--max-stagnation-per-target", type=int, default=3, help="Max stagnant attempts before rotating target (default: 3)")
    p_evolve.add_argument("--max-iterations", type=int, default=None, help="Total iteration limit for campaign")
    p_evolve.add_argument("--force", action="store_true", help="Force execution ignoring existing pidfile")

    # 3. gkh status
    p_status = subparsers.add_parser("status", help="Show walk-away status readout and results ledger")

    # 4. gkh inspect
    p_inspect = subparsers.add_parser("inspect", help="Display active composed harness tree and configuration")

    # Post-process targets in namespace
    args = parser.parse_args(argv)
    if args.command == "evolve":
        if args.targets:
            args.targets = [t.strip() for t in args.targets.split(",") if t.strip()]
        elif args.target:
            args.targets = [args.target.strip()]
        else:
            args.targets = []
    return args


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    cwd = Path.cwd()
    pid_file = cwd / ".gkh.pid"

    if args.command == "status":
        print(format_status_report(cwd))
        return 0

    if args.command == "inspect":
        ath_db = Path.home() / ".atheneum" / "atheneum.db"
        k = connect(cwd.name, cwd=str(cwd), atheneum_db=str(ath_db), timeout=10, gate_timeout=10)
        print(format_inspect_report(k))
        return 0

    # For run and evolve: Health check LLM endpoint first
    healthy, health_msg = check_llm_health()
    if not healthy:
        print(health_msg, file=sys.stderr)
        return 1

    # Acquire PID lock
    if not acquire_pid_lock(pid_file, force=getattr(args, "force", False)):
        return 1

    try:
        # Initialize Kernel
        ath_db = Path.home() / ".atheneum" / "atheneum.db"
        k = connect(cwd.name, cwd=str(cwd), atheneum_db=str(ath_db), timeout=60, gate_timeout=60)

        if args.command == "run":
            print(f"🚀 [GKH RUN] Starting single episode for task: {args.task}")
            res = run_agent_loop(
                k=k,
                task_statement=args.task,
                max_turns=args.turns,
                target_file=args.target,
                wall_clock_budget=args.wall_clock,
                verify_cmd=args.verify_cmd,
            )
            print(f"\n🏁 [GKH RUN VERDICT] Status: {res.get('status')}")
            print_receipt_footer(cwd)
            return 0 if res.get("status") == "DONE" else 1

        elif args.command == "evolve":
            supervisor = SupervisorMetaAgent()

            # Construct frozen verify_fn wrapper around verify-cmd
            def verify_fn() -> Tuple[bool, int, int, str]:
                v_resp = k.exec(args.verify_cmd, budget=1200)
                rc = v_resp.payload.get("returncode", -1)
                stdout = v_resp.payload.get("stdout", "")
                stderr = v_resp.payload.get("stderr", "")
                passed = (rc == 0)
                out = stdout if stdout else stderr
                return passed, 1 if passed else 0, 1, out

            target_files = getattr(args, "targets", [])
            primary_target = target_files[0] if target_files else None

            if args.forever:
                print(f"🧬 [GKH EVOLVE] Starting FOREVER autonomous evolutionary campaign")
                res = supervisor.evolve_solution_forever(
                    k=k,
                    task_id=f"gkh_{int(time.time())}",
                    problem_statement=args.task,
                    turns_per_generation=args.turns_per_gen,
                    verify_fn=verify_fn,
                    target_file=primary_target,
                    target_files=target_files,
                    max_stagnation_per_target=args.max_stagnation_per_target,
                    max_total_iterations=args.max_iterations,
                    verify_cmd=args.verify_cmd,
                )
            else:
                max_gens = args.max_iterations or int(args.wall_clock / (args.turns_per_gen * 15))
                print(f"🧬 [GKH EVOLVE] Starting bounded evolutionary campaign (Iterations: {max_gens})")
                res = supervisor.evolve_solution(
                    k=k,
                    task_id=f"gkh_{int(time.time())}",
                    problem_statement=args.task,
                    max_generations=max_gens,
                    turns_per_generation=args.turns_per_gen,
                    verify_fn=verify_fn,
                    target_file=primary_target,
                    verify_cmd=args.verify_cmd,
                )

            print(f"\n🏁 [GKH EVOLVE VERDICT] Generations: {res.get('generations_run')}, Best Fitness: {res.get('best_fitness'):.4f}")
            print_receipt_footer(cwd)
            return 0

    finally:
        release_pid_lock(pid_file)

    return 0


if __name__ == "__main__":
    sys.exit(main())
