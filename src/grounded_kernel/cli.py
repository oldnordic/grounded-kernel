"""Grounded Kernel Harness (GKH) CLI.

Provides commands:
  gkh run       - Run a single agent episode with sandbox execution & receipts
  gkh evolve    - Run autonomous evolutionary loop with target rotation & limits
  gkh pipeline  - Run 4-phase factory pipeline (Director -> Investigator -> Mutator -> QA)
  gkh qa        - Run independent QA audit phase with teeth proof
  gkh status    - Show walk-away status readout and results ledger
  gkh inspect   - Display active composed harness tree and configuration
"""

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

import urllib.request
import urllib.error

from grounded_kernel.driver import run_agent_loop
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.kernel import connect


def check_llm_health(base_url: str = "http://127.0.0.1:8080") -> Tuple[bool, str]:
    """Checks if the local LLM endpoint (e.g. llama-server) is responding."""
    health_url = f"{base_url.rstrip('/')}/health"
    try:
        req = urllib.request.Request(health_url, headers={"User-Agent": "GKH-CLI/0.2.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            if resp.status == 200:
                return True, "Endpoint healthy (HTTP 200)"
            return False, f"Endpoint returned HTTP {resp.status}.\nTo start: llama-server --model <path> or set GKH_LLM_BASE_URL"
    except urllib.error.URLError as ex:
        # Fallback probe to /v1/models or root
        try:
            models_url = f"{base_url.rstrip('/')}/v1/models"
            req2 = urllib.request.Request(models_url, headers={"User-Agent": "GKH-CLI/0.2.0"})
            with urllib.request.urlopen(req2, timeout=3) as resp2:
                if resp2.status == 200:
                    return True, "Endpoint healthy via /v1/models (HTTP 200)"
        except Exception:
            pass
        return False, f"LLM endpoint unreachable at {base_url} ({ex.reason if hasattr(ex, 'reason') else ex}).\nTo start: llama-server --model <path> or set GKH_LLM_BASE_URL"
    except Exception as ex:
        return False, f"LLM endpoint health check error ({ex}).\nTo start: llama-server --model <path> or set GKH_LLM_BASE_URL"


def acquire_pid_lock(pid_file: Path, force: bool = False) -> bool:
    """Acquires a single-instance PID lockfile."""
    if pid_file.exists():
        try:
            old_pid = int(pid_file.read_text(encoding="utf-8").strip())
            # Check if process is still running
            os.kill(old_pid, 0)
            if not force:
                print(f"⚠️ [GKH SAFETY REFUSAL] Another GKH process is running (PID {old_pid}).", file=sys.stderr)
                print(f"Lockfile: {pid_file}", file=sys.stderr)
                print("Pass --force to override if this is a stale lockfile.", file=sys.stderr)
                return False
            else:
                print(f"⚠️ Overriding existing lockfile for PID {old_pid} via --force.", file=sys.stderr)
        except (ValueError, ProcessLookupError, PermissionError):
            # Process is dead or invalid file -> safe to acquire
            pass

    try:
        pid_file.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except Exception as ex:
        print(f"❌ Failed to write PID lockfile: {ex}", file=sys.stderr)
        return False


def release_pid_lock(pid_file: Path) -> None:
    """Releases the single-instance PID lockfile."""
    try:
        if pid_file.exists():
            pid_file.unlink()
    except Exception:
        pass


def format_status_report(cwd: Path) -> str:
    """Renders formatted walk-away status readout and results ledger."""
    lines = []
    lines.append("============================================================")
    lines.append("=== GKH AUTORESEARCH STATUS & EVOLUTION LEDGER ===")
    lines.append("============================================================")

    # 1. Process & Lock status
    pid_file = cwd / ".gkh.pid"
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            lines.append(f"🟢 Active GKH Process: PID {pid} (RUNNING)")
        except Exception:
            lines.append("🟡 GKH Lockfile: Present (Unreadable)")
    else:
        lines.append("⚪ Active GKH Process: None (IDLE)")

    # 2. Results TSV Ledger
    tsv_file = cwd / "results.tsv"
    if tsv_file.exists():
        try:
            entries = tsv_file.read_text(encoding="utf-8").strip().splitlines()
            header = entries[0] if entries else ""
            data_rows = entries[1:] if len(entries) > 1 else []
            keep_count = sum(1 for r in data_rows if "\tkeep\t" in r or r.endswith("\tkeep"))
            discard_count = sum(1 for r in data_rows if "\tdiscard\t" in r or r.endswith("\tdiscard"))
            base_count = sum(1 for r in data_rows if "\tbase\t" in r or r.endswith("\tbase"))
            lines.append(f"\n📊 Results Ledger ({tsv_file.name}): {len(data_rows)} recorded generations")
            lines.append(f"Summary: Keep: {keep_count} | Discard: {discard_count} | Base: {base_count}")
            lines.append("------------------------------------------------------------")
            lines.append(f"Header: {header}")
            lines.append("Recent Generations (Last 5):")
            for row in data_rows[-5:]:
                lines.append(f"  {row}")
        except Exception as ex:
            lines.append(f"⚠️ Results Ledger: Error reading ({ex})")
    else:
        lines.append(f"\n📊 Results Ledger: No results.tsv found in {cwd}")

    # 3. Evolution State
    state_file = cwd / ".evolution_state.json"
    if state_file.exists():
        try:
            lines.append(f"\n🧬 Evolution Checkpoint: Present ({state_file.name})")
        except Exception:
            pass

    # 4. Stop File
    stop_file = cwd / ".stop_evolution"
    if stop_file.exists():
        lines.append("\n🛑 Stop Signal: ACTIVE (.stop_evolution detected)")

    # 5. Git Status
    lines.append("\n------------------------------------------------------------")
    try:
        branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, text=True).strip()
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
        description="Grounded Kernel Harness (GKH) — Autonomous Software Factory & Evolution CLI",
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

    # 3. gkh pipeline
    p_pipe = subparsers.add_parser("pipeline", help="Run 4-phase factory pipeline (Director -> Investigator -> Mutator -> QA)")
    p_pipe.add_argument("--spec", default=None, help="Path to conductor track spec.md")
    p_pipe.add_argument("--task", default=None, help="Task description if spec does not exist")
    p_pipe.add_argument("--repo", default=None, help="Target repository name in registry")
    p_pipe.add_argument("--targets", default=None, help="Comma-separated list of candidate target files")
    p_pipe.add_argument("--verify-cmd", default=None, help="Verification command to evaluate solution")
    p_pipe.add_argument("--max-iterations", type=int, default=5, help="Max iterations for mutator phase (default: 5)")
    p_pipe.add_argument("--mock", action="store_true", help="Run with mock mutations for fast dry-run testing")
    p_pipe.add_argument("--force", action="store_true", help="Force execution ignoring existing pidfile")

    # 4. gkh qa
    p_qa = subparsers.add_parser("qa", help="Run independent QA audit phase on deliverable")
    p_qa.add_argument("--verify-cmd", required=True, help="Verification command to run fresh")
    p_qa.add_argument("--targets", required=True, help="Comma-separated list of deliverable target files")
    p_qa.add_argument("--spec", default="spec.md", help="Spec path for receipt")
    p_qa.add_argument("--task-id", default="manual_qa", help="Task ID for receipt")
    p_qa.add_argument("--receipt", default=None, help="Path to write QA markdown receipt")

    # 5. gkh status
    p_status = subparsers.add_parser("status", help="Show walk-away status readout and results ledger")

    # 6. gkh inspect
    p_inspect = subparsers.add_parser("inspect", help="Display active composed harness tree and configuration")

    # Post-process targets in namespace
    args = parser.parse_args(argv)
    if hasattr(args, "targets") and isinstance(args.targets, str):
        args.targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    elif hasattr(args, "target") and args.target:
        args.targets = [args.target.strip()]
    elif hasattr(args, "targets") and args.targets is None:
        args.targets = []
    return args


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    cwd = Path.cwd()
    pid_file = cwd / ".gkh.pid"

    # Status does not acquire lock or check LLM
    if args.command == "status":
        print(format_status_report(cwd))
        return 0

    # Inspect requires kernel connection but no lock
    if args.command == "inspect":
        ath_db = Path.home() / ".atheneum" / "atheneum.db"
        k = connect(cwd.name, cwd=str(cwd), atheneum_db=str(ath_db), timeout=10, gate_timeout=10)
        print(format_inspect_report(k))
        return 0

    # QA phase is read-only independent audit (no lock required)
    if args.command == "qa":
        from grounded_kernel.pipeline import HandoffManifest
        from grounded_kernel.qa import run_qa_phase, QAVerdict

        manifest = HandoffManifest(
            task_id=args.task_id,
            spec_path=args.spec,
            verify_cmd=args.verify_cmd,
            targets=args.targets,
            cwd=str(cwd),
            receipt_path=args.receipt or str(cwd / f"qa_receipt_{args.task_id}.md"),
        )
        print(f"🛡️ [GKH QA] Running independent audit for task: {args.task_id}")
        qa_res = run_qa_phase(manifest)
        print(f"🏁 [GKH QA VERDICT] Verdict: {qa_res.verdict.value} (Gate Exit: {qa_res.gate_exit_code})")
        print(f"📄 QA Receipt: {qa_res.receipt_path}")
        return 0 if qa_res.verdict == QAVerdict.PASS else 1

    # Pipeline command
    if args.command == "pipeline":
        if not acquire_pid_lock(pid_file, force=args.force):
            return 1

        # Check LLM health unless mock is requested
        if not getattr(args, "mock", False):
            healthy, msg = check_llm_health()
            if not healthy:
                print(f"❌ [GKH HEALTH REFUSAL] LLM endpoint unreachable at http://127.0.0.1:8080 ({msg})", file=sys.stderr)
                release_pid_lock(pid_file)
                return 1

        try:
            from grounded_kernel.pipeline import run_gkh_pipeline

            spec_file = args.spec or "spec.md"
            verify_cmd = args.verify_cmd or "cargo test --lib"
            print(f"🏭 [GKH FACTORY PIPELINE] Starting 4-phase factory run for spec: {spec_file}")

            manifest = run_gkh_pipeline(
                spec_path=spec_file,
                verify_cmd=verify_cmd,
                targets=args.targets,
                task_id=f"gkh_pipe_{int(time.time())}",
                task_text=args.task,
                cwd=str(cwd),
                max_iterations=args.max_iterations,
                skip_mutations_for_mock=getattr(args, "mock", False),
            )
            print(f"\n🏁 [GKH PIPELINE VERDICT] Status: {manifest.status} (QA Verdict: {manifest.qa_verdict})")
            print(f"📄 Final Manifest: {cwd / 'handoff_manifest.json'}")
            print(f"🛡️ QA Receipt:     {manifest.receipt_path}")
            print_receipt_footer(cwd)
            return 0 if manifest.status == "DONE" else 1
        finally:
            release_pid_lock(pid_file)

    # Acquire PID Lock for run/evolve
    if not acquire_pid_lock(pid_file, force=args.force):
        return 1

    # Check LLM Health before initiating run/evolve
    healthy, msg = check_llm_health()
    if not healthy:
        print(f"❌ [GKH HEALTH REFUSAL] LLM endpoint unreachable at http://127.0.0.1:8080 ({msg})", file=sys.stderr)
        release_pid_lock(pid_file)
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
                    target_files=target_files,
                    max_stagnation_per_target=args.max_stagnation_per_target,
                    verify_cmd=args.verify_cmd,
                )

            print(f"\n🏁 [GKH EVOLVE VERDICT] Status: {res.get('status', 'COMPLETED')}")
            print_receipt_footer(cwd)
            return 0 if res.get("status") in ("ACCEPTED", "COMPLETED") else 1

    finally:
        release_pid_lock(pid_file)

    return 0


if __name__ == "__main__":
    sys.exit(main())
