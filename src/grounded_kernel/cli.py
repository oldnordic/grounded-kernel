"""Grounded Kernel Harness (GKH) — CLI

Provides:
  - gkh run --task "<statement>" [--target <file>] [--verify-cmd "<cmd>"]
  - gkh evolve --task "<statement>" --verify-cmd "<cmd>" [--targets <files>] [--forever]
  - gkh pipeline [--spec <path>] [--verify-cmd "<cmd>"] [--targets <files>] [--repo <name>]
  - gkh queue [--status] [--once] [--tracks-dir <path>]
  - gkh registry {add,list,remove}
  - gkh qa --verify-cmd "<cmd>" --targets <files> [--spec <path>] [--receipt <path>]
  - gkh status
  - gkh inspect
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Tuple

from .errors import KernelError
from .kernel import VERBS, Kernel, connect
from .receipts import run_command
from .responses import Response
from .evolution.supervisor import SupervisorMetaAgent
from .registry import RepoRegistry, format_registry_report
from .queue import run_work_order_queue, format_queue_board, scan_tracks, compute_execution_order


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
        try:
            models_url = f"{base_url.rstrip('/')}/v1/models"
            req2 = urllib.request.Request(models_url, headers={"User-Agent": "GKH-CLI/0.2.0"})
            with urllib.request.urlopen(req2, timeout=3) as resp2:
                if resp2.status == 200:
                    return True, "Endpoint healthy via /v1/models (HTTP 200)"
        except Exception:
            pass
        # Hosted OpenAI-compatible gateways (e.g. Kimi's coding endpoint) expose
        # neither /health nor /v1/models -- only real chat completions. Probe
        # that directly rather than refusing to start a task the endpoint can
        # actually serve.
        api_key = os.environ.get("GKH_LLM_API_KEY", "")
        model = os.environ.get("GKH_LLM_MODEL", "")
        if api_key and model:
            try:
                chat_url = f"{base_url.rstrip('/')}/chat/completions"
                body = json.dumps({
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                    "temperature": 1.0,
                }).encode("utf-8")
                req3 = urllib.request.Request(
                    chat_url,
                    data=body,
                    headers={
                        "User-Agent": "GKH-CLI/0.2.0",
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {api_key}",
                    },
                )
                with urllib.request.urlopen(req3, timeout=10) as resp3:
                    if resp3.status == 200:
                        return True, "Endpoint healthy via /chat/completions probe (HTTP 200)"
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
            os.kill(old_pid, 0)
            if not force:
                print(f"⚠️ [GKH SAFETY REFUSAL] Another GKH process is running (PID {old_pid}).", file=sys.stderr)
                print(f"Lockfile: {pid_file}", file=sys.stderr)
                print("Pass --force to override if this is a stale lockfile.", file=sys.stderr)
                return False
            else:
                print(f"⚠️ Overriding existing lockfile for PID {old_pid} via --force.", file=sys.stderr)
        except (ValueError, ProcessLookupError, PermissionError):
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
        branch_r = run_command(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(cwd), timeout=10)
        log_r = run_command(["git", "log", "-n", "5", "--oneline"], cwd=str(cwd), timeout=10)
        if branch_r.returncode != 0 or log_r.returncode != 0:
            raise KernelError(
                f"git exited non-zero (rev-parse rc={branch_r.returncode}, log rc={log_r.returncode})"
            )
        branch = branch_r.stdout.strip()
        git_log = log_r.stdout.strip()
        lines.append(f"🌿 Git Branch: {branch or 'DETACHED'}")
        lines.append("📜 Recent Git Commits (Last 5):")
        for gl in git_log.splitlines():
            lines.append(f"  {gl}")
    except Exception as ex:
        lines.append(f"🌿 Git Info: Unavailable ({ex})")

    lines.append("============================================================")
    return "\n".join(lines)


def print_receipt_footer(cwd: Path, res: dict | None = None) -> None:
    """Prints standard receipt footer for auditable verification scoped to current run."""
    last = None
    if res and (res.get("last_entry") or "status" in res or "commit" in res):
        entry = res.get("last_entry") or {}
        last = {
            "commit": res.get("commit") or entry.get("commit") or "unknown",
            "status": res.get("status") or entry.get("status") or "UNKNOWN",
            "score": res.get("best_fitness") if "best_fitness" in res else (entry.get("score") if "score" in entry else res.get("score")),
            "complexity_delta": res.get("complexity_delta") if "complexity_delta" in res else entry.get("complexity_delta", 0),
            "description": res.get("description") or entry.get("description", ""),
        }
    else:
        entries = []
        tsv = cwd / "results.tsv"
        if tsv.exists():
            rows = [ln.split("\t") for ln in tsv.read_text(encoding="utf-8").splitlines() if ln.strip()]
            header = rows[0] if rows else []
            for r in rows[1:]:
                entries.append(dict(zip(header, r)))
        if entries:
            last = entries[-1]

    if last:
        print("\n--- GKH AUDIT RECEIPT ---")
        print(f"Commit:            {last.get('commit')}")
        print(f"Status:            {last.get('status')}")
        score_val = last.get('score')
        if isinstance(score_val, float):
            print(f"Score:             {score_val:.6f}")
        else:
            print(f"Score:             {score_val}")
        cd = last.get('complexity_delta')
        if isinstance(cd, int):
            print(f"Complexity Delta:  {cd:+d}")
        else:
            print(f"Complexity Delta:  {cd}")
        print(f"Description:       {last.get('description')}")
        print("-------------------------")



def run_agent_loop(
    k: Kernel,
    task_statement: str,
    max_turns: int = 10,
    target_file: str | None = None,
    wall_clock_budget: float | None = None,
    verify_cmd: str | None = None,
) -> dict:
    """Executes single agent problem-solving episode."""
    from . import driver as _driver_mod

    start_time = time.time()
    res = _driver_mod.run_agent_loop(
        k,
        task_statement=task_statement,
        max_turns=max_turns,
        verify_cmd=verify_cmd,
        wall_clock_budget=wall_clock_budget,
        target_file=target_file,
    )
    res["elapsed_seconds"] = time.time() - start_time
    return res


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parses command line arguments."""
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
    p_run.add_argument("--turns", type=int, default=None, help="Max turns for episode (default: unbounded/50 on local endpoints, 10 on cloud)")
    p_run.add_argument("--force", action="store_true", help="Force execution ignoring existing pidfile")

    # 2. gkh evolve
    p_evolve = subparsers.add_parser("evolve", help="Run autonomous evolutionary loop")
    p_evolve.add_argument("--task", required=True, help="Problem statement / optimization goal")
    p_evolve.add_argument("--target", default=None, help="Single target file being evolved")
    p_evolve.add_argument("--targets", default=None, help="Comma-separated list of candidate target files")
    p_evolve.add_argument("--verify-cmd", required=True, help="Frozen verification command")
    p_evolve.add_argument("--forever", action="store_true", help="Run in continuous forever mode")
    p_evolve.add_argument("--wall-clock", type=float, default=28800.0, help="Wall clock budget in seconds (default: 8h)")
    p_evolve.add_argument("--turns-per-gen", type=int, default=None, help="Turns per generation episode (default: 25 on local endpoints, 4 on cloud)")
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
    p_pipe.add_argument("--turns-per-gen", type=int, default=None, help="Turns per generation episode (default: 25 on local endpoints, 4 on cloud)")
    p_pipe.add_argument("--mock", action="store_true", help="Run with mock mutations for fast dry-run testing")
    p_pipe.add_argument("--cited-symbols", "--symbols", default=None, help="Comma-separated list of cited symbols to audit")
    p_pipe.add_argument("--resume", "-r", default=None, help="Resume an in-flight episode from campaign ID or checkpoint file")
    p_pipe.add_argument("--campaign-id", default=None, help="Explicit campaign ID for durable episode state checkpointing")
    p_pipe.add_argument("--force", action="store_true", help="Force execution ignoring existing pidfile")

    # 4. gkh queue
    p_queue = subparsers.add_parser("queue", help="Work-order intake queue runner for conductor tracks")
    p_queue.add_argument("--status", action="store_true", help="Print work-order queue board and exit")
    p_queue.add_argument("--once", action="store_true", help="Process only the first ready work order and exit")
    p_queue.add_argument("--tracks-dir", default=None, help="Path to conductor tracks directory (default: conductor/tracks)")
    p_queue.add_argument("--plan", default=None, help="Path to a plan directory containing ordered tracks")
    p_queue.add_argument("--dry-run", action="store_true", help="Print dependency execution order without executing")
    p_queue.add_argument("--max-iterations", type=int, default=5, help="Max iterations for mutator phase (default: 5)")
    p_queue.add_argument("--turns-per-gen", type=int, default=None, help="Turns per generation episode (default: 25 on local endpoints, 4 on cloud)")
    p_queue.add_argument("--mock", action="store_true", help="Run with mock mutations for fast dry-run testing")
    p_queue.add_argument("--force", action="store_true", help="Force execution ignoring existing pidfile")

    # 5. gkh registry
    p_reg = subparsers.add_parser("registry", help="Manage repository registry for multi-repo factory dispatch")
    p_reg_sub = p_reg.add_subparsers(dest="reg_action", help="Registry action (add, list, remove)")

    p_reg_add = p_reg_sub.add_parser("add", help="Register a new repository")
    p_reg_add.add_argument("name", help="Repository unique name/alias")
    p_reg_add.add_argument("path", help="Repository root path")
    p_reg_add.add_argument("--verify-cmd", default=None, help="Default verification command for repository")
    p_reg_add.add_argument("--kernel-patterns", default=None, help="Comma-separated kernel file globs (e.g. '*.cpp,*.cu,*.hip')")

    p_reg_sub.add_parser("list", help="List all registered repositories")

    p_reg_rm = p_reg_sub.add_parser("remove", help="Remove a repository from registry")
    p_reg_rm.add_argument("name", help="Repository name to remove")

    # 6. gkh qa
    p_qa = subparsers.add_parser("qa", help="Run independent QA audit phase on deliverable")
    p_qa.add_argument("--verify-cmd", required=True, help="Verification command to run fresh")
    p_qa.add_argument("--targets", required=True, help="Comma-separated list of deliverable target files")
    p_qa.add_argument("--spec", default="spec.md", help="Spec path for receipt")
    p_qa.add_argument("--task-id", default="manual_qa", help="Task ID for receipt")
    p_qa.add_argument("--receipt", default=None, help="Path to write QA markdown receipt")
    p_qa.add_argument("--cited-symbols", "--symbols", default=None, help="Comma-separated list of cited symbols to audit")

    # 7. gkh status
    p_status = subparsers.add_parser("status", help="Show walk-away status readout and results ledger")
    p_status.add_argument("--efficiency", action="store_true", help="Display campaign efficiency receipt and recall telemetry")
    p_status.add_argument("--campaign", default=None, help="Scope efficiency receipt to specific campaign ID")
    p_status.add_argument("--all", action="store_true", help="Scope efficiency receipt to all historical campaigns aggregate")
    p_status.add_argument("--live", action="store_true", help="Display live in-flight efficiency telemetry")

    # 8. gkh inspect
    p_inspect = subparsers.add_parser("inspect", help="Display active composed harness tree and configuration")

    # 9. gkh eval
    p_eval = subparsers.add_parser("eval", help="Run evaluation benchmark batteries")
    p_eval.add_argument("battery", choices=["efficiency-battery"], help="Evaluation battery to run")
    p_eval.add_argument("--limit", type=int, default=5, help="Number of tasks to evaluate (default: 5)")
    p_eval.add_argument("--output", default=None, help="Output JSONL path for raw results")

    # 10. gkh daemon
    p_daemon = subparsers.add_parser("daemon", help="Run distributed GKH worker daemon server")
    p_daemon.add_argument("--host", default="0.0.0.0", help="Host address to bind (default: 0.0.0.0)")
    p_daemon.add_argument("--port", type=int, default=9090, help="Port to listen on (default: 9090)")
    p_daemon.add_argument("--workspace", default=".", help="Workspace directory for in-process kernel (default: .)")
    p_daemon.add_argument("--auth-token", default=None, help="Optional Bearer auth token for access control")

    args = parser.parse_args(argv)
    if hasattr(args, "targets") and isinstance(args.targets, str):
        args.targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    elif hasattr(args, "target") and args.target:
        args.targets = [args.target.strip()]
    elif hasattr(args, "targets") and args.targets is None:
        args.targets = []
    if hasattr(args, "cited_symbols") and isinstance(args.cited_symbols, str):
        args.cited_symbols = [s.strip() for s in args.cited_symbols.split(",") if s.strip()]
    elif hasattr(args, "cited_symbols") and args.cited_symbols is None:
        args.cited_symbols = None
    return args


def main(argv: list[str] | None = None) -> int:
    """Main CLI entrypoint."""
    args = parse_args(argv)
    cwd = Path.cwd()
    pid_file = cwd / ".gkh.pid"

    # Daemon command (no pid_file or LLM endpoint check required)
    if args.command == "daemon":
        from .daemon import GKHServer
        print(f"🛰️ [GKH DAEMON] Starting distributed worker daemon on {args.host}:{args.port}")
        print(f"📁 Workspace: {Path(args.workspace).resolve()}")
        server = GKHServer(
            host=args.host,
            port=args.port,
            workspace=args.workspace,
            auth_token=args.auth_token,
        )
        try:
            print(f"✅ GKH Daemon listening at http://{args.host}:{server.server_port}/v1/rpc (Press Ctrl+C to terminate)")
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n🛑 Shutting down GKH Daemon...")
        finally:
            server.shutdown()
        return 0

    # Registry commands
    if args.command == "registry":
        reg = RepoRegistry()
        action = getattr(args, "reg_action", "list") or "list"
        if action == "add":
            target_p = Path(args.path).expanduser().resolve()
            if not target_p.exists():
                print(f"❌ [GKH REGISTRY ERROR] Cannot register repository '{args.name}': path '{target_p}' does not exist.", file=sys.stderr)
                return 1

            k = connect(cwd.name, cwd=str(cwd), timeout=10)
            map_res = k.map_repo(str(target_p))
            map_data = map_res.payload if hasattr(map_res, "payload") else {}

            suggested = map_data.get("verify_cmd_suggested", "UNKNOWN")
            langs = ", ".join(f"{l['lang']} ({int(l['share']*100)}%)" for l in map_data.get("languages", []))
            manifests = ", ".join(f"{k}:{v}" for k, v in map_data.get("manifests", {}).items())

            print(f"🗺️ [GKH REPOMAP] Target: {target_p}")
            if langs:
                print(f"   Languages:        {langs}")
            if manifests:
                print(f"   Manifests:        {manifests}")
            print(f"   Detected Test:    {map_data.get('test_cmd', 'UNKNOWN')}")
            print(f"   Suggested Verify: {suggested}")

            verify_cmd = args.verify_cmd
            if not verify_cmd:
                if suggested != "UNKNOWN":
                    print(f"💡 Auto-selected suggested verify command: `{suggested}`")
                    verify_cmd = suggested
                else:
                    verify_cmd = "cargo test --lib"
            else:
                print(f"   Explicit Verify:  `{verify_cmd}`")

            kernel_pats_suggested_str = map_data.get("kernel_patterns_suggested")
            if kernel_pats_suggested_str:
                print(f"   Suggested Kernels:{kernel_pats_suggested_str}")

            if args.kernel_patterns:
                kernel_pats = [p.strip() for p in args.kernel_patterns.split(",") if p.strip()]
                print(f"   Explicit Kernels: {','.join(kernel_pats)}")
            elif kernel_pats_suggested_str:
                print(f"💡 Auto-selected suggested kernel patterns: `{kernel_pats_suggested_str}`")
                kernel_pats = [p.strip() for p in kernel_pats_suggested_str.split(",") if p.strip()]
            else:
                kernel_pats = None

            entry = reg.add(args.name, target_p, verify_cmd=verify_cmd, kernel_patterns=kernel_pats)
            print(f"✅ Registered repository '{args.name}' -> {entry['path']} (verify: `{entry['verify_cmd']}`)")
            return 0
        elif action == "remove":
            if reg.remove(args.name):
                print(f"✅ Removed repository '{args.name}' from registry.")
                return 0
            else:
                print(f"❌ Repository '{args.name}' not found in registry.", file=sys.stderr)
                return 1
        else:  # list
            print(format_registry_report(reg))
            return 0

    # Queue commands
    if args.command == "queue":
        tracks_dir = Path(args.plan) if getattr(args, "plan", None) else (Path(args.tracks_dir) if args.tracks_dir else cwd / "conductor" / "tracks")
        if getattr(args, "status", False):
            print(format_queue_board(tracks_dir))
            return 0

        if getattr(args, "dry_run", False):
            tracks = scan_tracks(tracks_dir)
            ordered_metas, cycles = compute_execution_order([m for _, m in tracks])
            print("============================================================")
            print(f"=== GKH DRY-RUN EXECUTION ORDER: {tracks_dir.name} ===")
            print("============================================================")
            if cycles:
                print(f"⚠️ Dependency cycles detected: {cycles}")
            for idx, meta in enumerate(ordered_metas, 1):
                deps_str = f" (depends on: {meta.depends_on})" if meta.depends_on else ""
                print(f"{idx}. [{meta.track_type.upper()}] {meta.slug}{deps_str}")
            print("============================================================")
            return 0

        if not acquire_pid_lock(pid_file, force=args.force):
            return 1

        if not getattr(args, "mock", False):
            base_url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080")
            healthy, msg = check_llm_health(base_url)
            if not healthy:
                print(f"❌ [GKH HEALTH REFUSAL] LLM endpoint unreachable at {base_url} ({msg})", file=sys.stderr)
                release_pid_lock(pid_file)
                return 1

        try:
            print(f"🏭 [GKH QUEUE] Starting work-order intake queue for {tracks_dir}")
            results, plan_receipt = run_work_order_queue(
                tracks_dir=tracks_dir,
                once=args.once,
                max_iterations=args.max_iterations,
                skip_mutations_for_mock=getattr(args, "mock", False),
                plan_name=Path(args.plan).name if getattr(args, "plan", None) else None,
                turns_per_generation=args.turns_per_gen,
            )
            print(f"\n{format_queue_board(tracks_dir)}")
            print(f"\n{plan_receipt.format_markdown()}")
            return 0 if plan_receipt.all_passed else 1
        finally:
            release_pid_lock(pid_file)

    # Status command
    if args.command == "status":
        if getattr(args, "efficiency", False):
            from .efficiency import compute_efficiency_receipt, format_efficiency_report
            receipt = compute_efficiency_receipt(
                cwd=cwd,
                campaign_id=getattr(args, "campaign", None),
                all_campaigns=getattr(args, "all", False),
            )
            print(format_efficiency_report(receipt, live=getattr(args, "live", False)))
            return 0
        print(format_status_report(cwd))
        return 0

    # Eval command
    if args.command == "eval":
        if args.battery == "efficiency-battery":
            from .opencode_eval import evaluate_efficiency_battery, print_comparative_scoreboard
            k = connect(cwd.name, cwd=str(cwd), timeout=60)
            print("🧪 [GKH EVAL] Running frozen 5-task efficiency battery...")
            eval_res = evaluate_efficiency_battery(k=k, limit=args.limit)
            print_comparative_scoreboard(eval_res["results"])
            if args.output:
                with open(args.output, "w", encoding="utf-8") as f:
                    for r in eval_res["results"]:
                        f.write(json.dumps(r) + "\n")
                print(f"Results saved to {args.output}")
            return 0

    # Inspect command
    if args.command == "inspect":
        ath_db = Path.home() / ".atheneum" / "atheneum.db"
        k = connect(cwd.name, cwd=str(cwd), atheneum_db=str(ath_db) if ath_db.exists() else None)
        resp = k.status(budget=1000)
        print(json.dumps(resp.payload, indent=2))
        return 0

    # QA command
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
        qa_res = run_qa_phase(manifest, cited_symbols=getattr(args, "cited_symbols", None))
        print(f"🏁 [GKH QA VERDICT] Verdict: {qa_res.verdict.value} (Gate Exit: {qa_res.gate_exit_code})")
        print(f"📄 QA Receipt: {qa_res.receipt_path}")
        return 0 if qa_res.verdict == QAVerdict.PASS else 1

    # Pipeline command
    if args.command == "pipeline":
        # Resolve target repo from registry if specified
        target_cwd = cwd
        verify_cmd = args.verify_cmd
        if getattr(args, "repo", None):
            reg = RepoRegistry()
            try:
                repo_info = reg.get(args.repo)
                target_cwd = Path(repo_info["path"])
                if not verify_cmd:
                    verify_cmd = repo_info.get("verify_cmd", "cargo test --lib")
            except KeyError as ex:
                print(f"❌ [GKH REGISTRY ERROR] {ex}", file=sys.stderr)
                return 1

        pid_file = target_cwd / ".gkh.pid"
        if not acquire_pid_lock(pid_file, force=args.force):
            return 1

        # Check LLM health unless mock is requested
        if not getattr(args, "mock", False):
            base_url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080")
            healthy, msg = check_llm_health(base_url)
            if not healthy:
                print(f"❌ [GKH HEALTH REFUSAL] LLM endpoint unreachable at {base_url} ({msg})", file=sys.stderr)
                release_pid_lock(pid_file)
                return 1

        try:
            from grounded_kernel.pipeline import run_gkh_pipeline

            spec_file = args.spec or "spec.md"
            verify_cmd = verify_cmd or "cargo test --lib"
            if args.resume:
                print(f"🏭 [GKH FACTORY PIPELINE] Resuming factory run from checkpoint: {args.resume} (cwd: {target_cwd})")
            else:
                print(f"🏭 [GKH FACTORY PIPELINE] Starting 4-phase factory run for spec: {spec_file} (cwd: {target_cwd})")

            manifest = run_gkh_pipeline(
                spec_path=spec_file,
                verify_cmd=verify_cmd,
                targets=args.targets,
                task_id=f"gkh_pipe_{int(time.time())}",
                task_text=args.task,
                cwd=str(target_cwd),
                max_iterations=args.max_iterations,
                turns_per_generation=args.turns_per_gen,
                skip_mutations_for_mock=getattr(args, "mock", False),
                cited_symbols=getattr(args, "cited_symbols", None),
                resume_from=args.resume,
                campaign_id=getattr(args, "campaign_id", None),
            )
            print(f"\n🏁 [GKH PIPELINE VERDICT] Status: {manifest.status} (QA Verdict: {manifest.qa_verdict})")
            print(f"📄 Final Manifest: {target_cwd / 'handoff_manifest.json'}")
            print(f"🛡️ QA Receipt:     {manifest.receipt_path}")
            print_receipt_footer(target_cwd)
            return 0 if manifest.status == "DONE" else 1
        finally:
            release_pid_lock(pid_file)

    # Acquire PID Lock for run/evolve
    if not acquire_pid_lock(pid_file, force=args.force):
        return 1

    # Check LLM Health before initiating run/evolve
    base_url = os.environ.get("GKH_LLM_BASE_URL", "http://127.0.0.1:8080")
    healthy, msg = check_llm_health(base_url)
    if not healthy:
        print(f"❌ [GKH HEALTH REFUSAL] LLM endpoint unreachable at {base_url} ({msg})", file=sys.stderr)
        release_pid_lock(pid_file)
        return 1

    try:
        # Initialize Kernel
        ath_db = Path.home() / ".atheneum" / "atheneum.db"
        k = connect(cwd.name, cwd=str(cwd), atheneum_db=str(ath_db) if ath_db.exists() else None, timeout=60, gate_timeout=900)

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
            print_receipt_footer(cwd, res=res)
            return 0 if res.get("status") == "DONE" else 1

        if args.command == "evolve":
            supervisor = SupervisorMetaAgent()

            def verify_fn() -> Tuple[bool, int, int, str]:
                # The verification gate is a build+test+bench pipeline — it
                # takes minutes. Kernel.exec's 30s default timeout killed every
                # campaign generation's gate run (found 2026-08-30: "Tests
                # failed (0/1). No test output captured" on every attempt).
                # Use the kernel's gate timeout, which exists for exactly this.
                v_resp = k.exec(args.verify_cmd, timeout=k._gate_timeout, budget=1200)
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

            print(f"\n🏁 [GKH EVOLVE VERDICT] Status: {res['status']}")
            print_receipt_footer(cwd, res=res)
            return 0 if res["status"] == "RESOLVED" else 1


    finally:
        release_pid_lock(pid_file)

    return 0


if __name__ == "__main__":
    sys.exit(main())
