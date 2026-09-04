"""GKH Evolutionary Supervisor (Meta-Agent).

Orchestrates multi-generation evolutionary problem solving over SWE-bench tasks.
Manages lineage branching, post-mortem reflection, novelty filtering, and skill synthesis.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from grounded_kernel.driver import is_test_or_gate_path, run_agent_loop
from grounded_kernel.errors import KernelError
from grounded_kernel.events import RecallEvent
from grounded_kernel.kernel import Kernel
from grounded_kernel.llm import is_local_endpoint, resolve_llm_config
from grounded_kernel.evolution.fitness import AutoresearchContract, MultiObjectiveFitness
from grounded_kernel.evolution.learning_log import CandidateEvaluation, EpisodeOrganism, EvolutionaryLog, LearningLogView, ParetoTracker, append_results_tsv, diff_file_paths, parse_test_counts, strip_harness_artifact_hunks, target_paths_match
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.mutator import HyperloomHardwareCritic
from grounded_kernel.evolution.novelty import NoveltyJudge
from grounded_kernel.evolution.divergence import touches_kernel_files, run_divergence_check_workflow, DEFAULT_MAX_ABS_DIFF_THRESHOLD
from grounded_kernel.evolution.reviewer import review_candidate_artifacts
from grounded_kernel.evolution.export import export_campaign_training_data
from grounded_kernel.evaluation import build_campaign_evaluation, write_campaign_evaluation
from grounded_kernel.receipts import run_command


def _ts() -> str:
    """Timestamp prefix for supervisor log lines — same rationale as
    driver._ts(): diagnose a hang from the log alone."""
    return time.strftime("%H:%M:%S")


_SPEC_REF_RE = re.compile(r"according to spec (\S+)")
_SPEC_INLINE_CAP = 3000


def _inline_spec_section(problem_statement: str, workspace_root: str | None) -> str:
    """Render the referenced spec file's content as a prompt section.

    Extracts the spec path from the problem statement's fixed pipeline
    phrasing ("Implement changes according to spec <path>"), resolves it
    absolute-then-workspace-relative, and inlines the content capped at
    _SPEC_INLINE_CAP chars with an explicit truncation marker. Returns ""
    when no spec is referenced or the file is missing/unreadable — the
    path-only form is the honest degradation.
    """
    m = _SPEC_REF_RE.search(problem_statement or "")
    if not m:
        return ""
    spec_path = Path(m.group(1))
    candidates = [spec_path] if spec_path.is_absolute() else (
        [Path(workspace_root) / spec_path] if workspace_root else [spec_path]
    )
    for cand in candidates:
        try:
            if cand.is_file():
                content = cand.read_text(encoding="utf-8", errors="replace")
                if len(content) > _SPEC_INLINE_CAP:
                    content = content[:_SPEC_INLINE_CAP] + "\n... [spec truncated]"
                return (
                    f"## SPEC CONTENT (inline from `{m.group(1)}`):\n"
                    f"```markdown\n{content}\n```"
                )
        except OSError:
            continue
    return ""


TURN_ESCALATION_CAP = 40


def git_diff_including_untracked(
    cwd: Path | str,
    targets: Optional[list[str]] = None,
    scope_contract: dict[str, Any] | None = None,
) -> str:
    """git diff that also covers NEW (untracked) files via intent-to-add.

    Plain `git diff` is blind to untracked files — which are exactly the
    deliverables of a generation. Harness artifacts (conductor/ metadata,
    results.tsv, transcripts/, qa receipts) are EXCLUDED: the queue's own
    status writes would otherwise make every diff non-empty and defeat
    starvation detection (run-7 evidence: escalation never fired).
    Database files (*.db, *.db-shm, *.db-wal) and .gkh/ are EXCLUDED too:
    binary DB content in a patch makes the elitism `git apply` fail
    (phase38-test evidence: atheneum.db embedded in candidate diffs).
    Python/JS/Rust build-and-test artifacts (__pycache__/, *.pyc,
    .pytest_cache/, node_modules/, target/) are EXCLUDED likewise: running
    the gate inside the workspace drops bytecode next to the fix, whose
    binary patches break the elitism `git apply` and whose `test_*.pyc`
    names false-positive the gate-gaming guard (2026-09-02 live evidence:
    a legitimate Python fix was refused on both generations, then the
    campaign ended ELITISM_RESTORE_FAILED).
    Harness telemetry written into the workspace cwd during episodes
    (data/harness_health/, data/traces/, data/episodes/) is excluded the
    same way: gkh-rust phase2d (2026-09-02) died at elitism restore with
    "data/harness_health/default_session.jsonl: No such file or directory".

    When `targets` is given the diff is SCOPED to those declared campaign
    target paths: stray untracked files elsewhere in the workspace (the
    2026-09-02 calc.py immortality loop — swept in by `git add -N .` and
    re-created by every elitism restore) can no longer enter the candidate
    patch. When `targets` is None the whole tree is diffed: SWE-bench-style
    episodes declare no targets and their deliverable paths are unknown up
    front, so scoping would amputate the actual fix.
    """
    pathspec = list(targets) if targets else ["."]
    try:
        run_command(["git", "add", "-N", "."], cwd=str(cwd), timeout=15)
        excludes = [
            ":(exclude)conductor/",
            ":(exclude)results.tsv",
            ":(exclude)transcripts/",
            ":(exclude)handoff_manifest.json",
            ":(exclude)*qa_receipt*",
            ":(exclude)*.db",
            ":(exclude)*.db-shm",
            ":(exclude)*.db-wal",
            ":(exclude).gkh/",
            ":(exclude)__pycache__/",
            ":(exclude)*.pyc",
            ":(exclude).pytest_cache/",
            ":(exclude)node_modules/",
            ":(exclude)target/",
            ":(exclude)data/harness_health/",
            ":(exclude)data/traces/",
            ":(exclude)data/episodes/",
        ]
        if scope_contract:
            for path in scope_contract.get("baseline_untracked", []):
                if isinstance(path, str) and path.strip():
                    excludes.append(f":(exclude){path.strip()}")
        out = run_command(
            ["git", "diff", "--", *pathspec, *excludes],
            cwd=str(cwd), timeout=15)
        # Unstage the intent-to-add marks — they were only needed for the diff;
        # leaving them in the index breaks later checkout/clean/apply cycles.
        run_command(["git", "reset"], cwd=str(cwd), timeout=15)
        return out.stdout
    except Exception:
        return ""


class DarwinianSelectionPolicy:
    """Implements strict Darwinian selection with instant git rollbacks and stagnation rotation."""

    def __init__(
        self,
        workspace: str,
        targets: list[str],
        max_stagnation_per_target: int = 3,
        baseline_metric: float = 0.0,
        direction: str = "higher",
    ):
        self.workspace = workspace
        self.targets = list(targets or ["src/"])
        self.max_stagnation_per_target = max_stagnation_per_target
        self.baseline_metric = baseline_metric
        self.champion_metric = baseline_metric
        self.direction = direction
        self.active_target_idx = 0
        self.stagnation_counts: dict[str, int] = {t: 0 for t in self.targets}

    @property
    def active_target(self) -> str:
        if not self.targets:
            return "src/"
        return self.targets[self.active_target_idx % len(self.targets)]

    def evaluate_candidate(
        self,
        target: str,
        metric: float | None,
        gate_passed: bool,
        diff: str | None = None,
    ) -> dict[str, Any]:
        """Evaluates candidate mutation against selection pressure."""
        stagnation_rotated = False

        is_improvement = False
        if gate_passed and metric is not None:
            if self.direction == "higher" and metric > self.champion_metric:
                is_improvement = True
            elif self.direction == "lower" and metric < self.champion_metric:
                is_improvement = True

        if is_improvement and metric is not None:
            self.champion_metric = metric
            self.stagnation_counts[target] = 0
            return {
                "status": "KEEP",
                "metric": metric,
                "champion_metric": self.champion_metric,
                "stagnation_rotated": False,
            }

        # Candidate rejected: instant clean rollback to prevent dirty working tree
        run_command(["git", "checkout", "--", target], cwd=self.workspace, timeout=15)
        self.stagnation_counts[target] = self.stagnation_counts.get(target, 0) + 1

        if self.stagnation_counts[target] >= self.max_stagnation_per_target:
            if len(self.targets) > 1:
                self.active_target_idx = (self.active_target_idx + 1) % len(self.targets)
                stagnation_rotated = True
                self.stagnation_counts[self.active_target] = 0

        return {
            "status": "DISCARD",
            "metric": metric,
            "champion_metric": self.champion_metric,
            "stagnation_rotated": stagnation_rotated,
            "active_target": self.active_target,
        }


def diff_touches_gate_files(diff: str, verify_cmd: str) -> bool:
    """True when a diff deletes or modifies any verification-gate or test file.

    Gate protection must audit the ACTUAL diff, not just declared targets:
    a worker that deletes a failing test makes the gate vacuously green —
    a keep recorded on that gate is false (gkh-rust phase1a run-3 evidence).
    """
    if not diff.strip():
        return False
    import shlex
    try:
        cmd_tokens = set(shlex.split(verify_cmd or ""))
    except ValueError:
        cmd_tokens = set()
    for line in diff.splitlines():
        if not line.startswith("diff --git "):
            continue
        for raw in line.split()[2:]:  # a/<path> b/<path>
            p = raw.removeprefix("a/").removeprefix("b/")
            name = p.rsplit("/", 1)[-1]
            if is_test_or_gate_path(p):
                return True
            if p in cmd_tokens or name in cmd_tokens:
                return True
    return False


def next_turn_budget(
    *, resolved: bool, had_diff: bool, turns_used: int, current: int, cap: int = TURN_ESCALATION_CAP
) -> tuple[int, bool]:
    """Adaptive turn budget: escalate (2x, capped) when a generation starves.

    Starvation = not resolved AND produced no diff AND exhausted the full turn
    budget — the budget itself was the blocker. Success, real work (any diff),
    or an early exit (unused budget) must NOT escalate: the budget is a
    ceiling, not a quota, and an early DONE costs nothing.
    """
    starved = (not resolved) and (not had_diff) and (turns_used >= current)
    if starved and current < cap:
        return min(current * 2, cap), True
    return current, False


def _extract_failure_reflection(test_output: str, tests_passed: int, total_tests: int) -> str:
    """Extract a concrete failure summary (failing test name, exception class, error message) from test output.

    Test counts are PARSED from the output itself (cargo multi-binary sums,
    unittest 'Ran N ... FAILED (failures=M)'/OK) via parse_test_counts; the
    tests_passed/total_tests arguments are only a fallback for callers whose
    verify_fn already produced real counts. When the output is unparseable
    and no real counts were supplied, the reflection says 'test counts
    unavailable' — never an invented 0/1 (2026-09-02 live evidence:
    "Tests failed (0/1): test result: ok. 1 passed" recorded in a campaign
    whose cargo run had actually compiled and partially passed).
    """
    parsed = parse_test_counts(test_output)
    if parsed is not None:
        counts_label = f"({parsed[0]}/{parsed[1]})"
    elif total_tests > 1 or tests_passed > 0:
        # Caller supplied real counts from verify_fn; output lacked a
        # recognizable summary line.
        counts_label = f"({tests_passed}/{total_tests})"
    else:
        counts_label = "(test counts unavailable)"
    if not test_output or not test_output.strip():
        return f"Tests failed {counts_label}. No test output captured."

    lines = [line.strip() for line in test_output.strip().splitlines() if line.strip()]
    failing_test = ""
    exception_line = ""

    # Look for failing test names (pytest or unittest style)
    for line in lines:
        if line.startswith("FAILED ") or line.startswith("ERROR "):
            failing_test = line
            break
        elif line.startswith("FAIL: ") or line.startswith("ERROR: "):
            failing_test = line
            break

    # Look for exception lines
    exc_pattern = re.compile(
        r"^(?:E\s+)?([A-Z][A-Za-z0-9_]*(?:Error|Exception|Warning|Interrupt|Exit|Fault|Failure))(?::\s*(.*))?$"
    )
    for line in reversed(lines):
        m = exc_pattern.match(line)
        if m:
            exception_line = line.lstrip("E ").strip()
            break

    if failing_test and exception_line:
        if exception_line in failing_test:
            return f"Tests failed {counts_label}: {failing_test}"
        return f"Tests failed {counts_label}: {failing_test} -> {exception_line}"
    elif failing_test:
        return f"Tests failed {counts_label}: {failing_test}"
    elif exception_line:
        return f"Tests failed {counts_label}: {exception_line}"

    for line in lines:
        lower = line.lower()
        if "error" in lower or "fail" in lower or "exception" in lower:
            return f"Tests failed {counts_label}: {line[:120]}"

    return f"Tests failed {counts_label}. Extracted error output: {lines[-1][:120]}"


def _extract_recipe_from_history(messages: list[dict[str, Any]], available_verbs: set[str]) -> list[dict[str, Any]]:
    """Extract real verb invocations and arguments from worker conversation history."""
    recipe: list[dict[str, Any]] = []
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content", "")
        code_blocks: list[str] = []
        if "```python" in content:
            parts = content.split("```python")
            for p in parts[1:]:
                code = p.split("```")[0].strip()
                if code:
                    code_blocks.append(code)
        elif "```" in content:
            parts = content.split("```")
            for i in range(1, len(parts), 2):
                code = parts[i].strip()
                if code:
                    code_blocks.append(code)

        for code in code_blocks:
            try:
                tree = ast.parse(code)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        if (
                            isinstance(node.func, ast.Attribute)
                            and isinstance(node.func.value, ast.Name)
                            and node.func.value.id == "k"
                        ):
                            verb = node.func.attr
                            if verb in available_verbs:
                                args_dict: dict[str, Any] = {}
                                for idx, arg in enumerate(node.args):
                                    try:
                                        args_dict[f"arg_{idx}"] = ast.literal_eval(arg)
                                    except Exception:
                                        pass
                                for kw in node.keywords:
                                    if kw.arg:
                                        try:
                                            args_dict[kw.arg] = ast.literal_eval(kw.value)
                                        except Exception:
                                            pass
                                # Map positional arguments to standard keyword arguments
                                if verb == "patch":
                                    if "arg_0" in args_dict:
                                        args_dict["path"] = args_dict.pop("arg_0")
                                    if "arg_1" in args_dict:
                                        args_dict["target"] = args_dict.pop("arg_1")
                                    if "arg_2" in args_dict:
                                        args_dict["replacement"] = args_dict.pop("arg_2")
                                elif verb in ("exec", "run"):
                                    if "arg_0" in args_dict:
                                        args_dict["cmd"] = args_dict.pop("arg_0")
                                    elif "command" in args_dict:
                                        args_dict["cmd"] = args_dict.pop("command")
                                elif verb in ("read", "write"):
                                    if "arg_0" in args_dict:
                                        args_dict["path"] = args_dict.pop("arg_0")
                                    if verb == "write" and "arg_1" in args_dict:
                                        args_dict["content"] = args_dict.pop("arg_1")
                                elif verb in ("search", "find", "investigate", "context"):
                                    if "arg_0" in args_dict:
                                        key = "symbol" if verb in ("investigate", "context") else "pattern"
                                        args_dict[key] = args_dict.pop("arg_0")

                                cleaned_args = {k: v for k, v in args_dict.items() if not k.startswith("arg_")}
                                recipe.append({"verb": verb, "args": cleaned_args})
            except Exception:
                pass
    return recipe


def _extract_discoveries_from_worker(
    messages: list[dict[str, Any]],
    diff: str = "",
) -> tuple[list[str], list[str]]:
    """Extracts discovered file paths and successful search/context queries from worker run."""
    paths: list[str] = []
    queries: list[str] = []

    # 1. Extract from git diff if any files were touched
    if diff:
        for line in diff.splitlines():
            if line.startswith("--- a/") and not line.startswith("--- a//dev/null"):
                p = line[6:].strip()
                if p:
                    paths.append(p)
            elif line.startswith("+++ b/") and not line.startswith("+++ b//dev/null"):
                p = line[6:].strip()
                if p:
                    paths.append(p)

    # 2. Extract from messages
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content", "")
        if role == "assistant":
            code_blocks: list[str] = []
            if "```python" in content:
                parts = content.split("```python")
                for p in parts[1:]:
                    code = p.split("```")[0].strip()
                    if code:
                        code_blocks.append(code)
            elif "```" in content:
                parts = content.split("```")
                for i in range(1, len(parts), 2):
                    code = parts[i].strip()
                    if code:
                        code_blocks.append(code)

            for code in code_blocks:
                try:
                    tree = ast.parse(code)
                    for node in ast.walk(tree):
                        if (
                            isinstance(node, ast.Call)
                            and isinstance(node.func, ast.Attribute)
                            and isinstance(node.func.value, ast.Name)
                            and node.func.value.id == "k"
                        ):
                            verb = node.func.attr
                            if verb in ("read", "patch", "write") and node.args:
                                try:
                                    p = ast.literal_eval(node.args[0])
                                    if isinstance(p, str) and p.strip():
                                        paths.append(p.strip())
                                except Exception:
                                    pass
                            elif verb in ("context", "investigate", "find") and node.args:
                                try:
                                    sym = ast.literal_eval(node.args[0])
                                    if isinstance(sym, str) and sym.strip():
                                        queries.append(f"`k.{verb}('{sym.strip()}')`")
                                except Exception:
                                    pass
                            elif verb == "search" and node.args:
                                try:
                                    pat = ast.literal_eval(node.args[0])
                                    if isinstance(pat, str) and pat.strip():
                                        queries.append(f"`k.search('{pat.strip()}')`")
                                except Exception:
                                    pass
                except Exception:
                    pass
        elif role == "user":
            data = None
            if isinstance(content, str):
                c = content.strip()
                if c.startswith("{") and c.endswith("}"):
                    try:
                        data = json.loads(c)
                    except Exception:
                        pass
                else:
                    start_idx = c.find("{")
                    end_idx = c.rfind("}")
                    if start_idx != -1 and end_idx > start_idx:
                        try:
                            data = json.loads(c[start_idx : end_idx + 1])
                        except Exception:
                            pass
            if isinstance(data, dict):
                p = data.get("path")
                found = data.get("found", True)
                if p and found and isinstance(p, str) and p.strip():
                    paths.append(p.strip())

                sym = data.get("symbol")
                pat = data.get("pattern")
                if sym:
                    res_path = data.get("path")
                    q_str = f"`k.context('{sym}')`" + (f" -> `{res_path}`" if res_path else "")
                    queries.append(q_str)
                elif pat:
                    cnt = data.get("match_count") or (len(data.get("matches", [])) if "matches" in data else None)
                    if cnt is not None and cnt > 0:
                        queries.append(f"`k.search('{pat}')` -> {cnt} matches")

    dedup_paths = list(dict.fromkeys(paths))
    dedup_queries = list(dict.fromkeys(queries))
    return dedup_paths, dedup_queries


class SupervisorMetaAgent:
    """Evolutionary Supervisor orchestrating clean-context subagent worker episodes."""

    def __init__(
        self,
        learning_log: Optional[EvolutionaryLog] = None,
        log_store: Optional[LogStore] = None,
        novelty_judge: Optional[NoveltyJudge] = None,
    ) -> None:
        self.learning_log = learning_log or EvolutionaryLog()
        self.log_store = log_store or LogStore()
        self.novelty_judge = novelty_judge or NoveltyJudge()
        self.log_view = LearningLogView(self.learning_log)

    @staticmethod
    def _attach_campaign_evaluation(
        *,
        k: Kernel,
        result: dict[str, Any],
        task_id: str,
        problem_statement: str,
        terminal_status: str,
        started_at: float,
        verify_cmd: str | None = None,
        final_root_cause: str | None = None,
        guardrails: dict[str, Any] | None = None,
        training_export_path: Path | str | None = None,
    ) -> dict[str, Any]:
        try:
            training_export = None
            if training_export_path:
                p = Path(training_export_path)
                if p.exists():
                    training_export = {
                        "path": str(p),
                        "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                    }
            evaluation = build_campaign_evaluation(
                campaign_id=task_id,
                task_statement=problem_statement,
                terminal_status=terminal_status,
                started_at=datetime.fromtimestamp(started_at, timezone.utc).isoformat(),
                finished_at=datetime.now(timezone.utc).isoformat(),
                initial_diagnosis=None,
                final_root_cause=final_root_cause,
                verification_receipts=[],
                verify_cmd=verify_cmd,
                guardrails=guardrails or {},
                training_export=training_export,
            )
            path = write_campaign_evaluation(Path(k._cwd).resolve(), evaluation)
            result["evaluation_path"] = str(path)
            result["evaluation"] = {
                "campaign_id": evaluation.campaign_id,
                "terminal_status": evaluation.terminal_status,
                "diagnosis_correct": evaluation.diagnosis_correct,
                "final_root_cause": evaluation.final_root_cause,
                "guardrails": evaluation.guardrails,
            }
        except Exception as exc:
            result["evaluation_error"] = f"{type(exc).__name__}: {exc}"
        return result

    @staticmethod
    def git_get_head_commit(cwd: Path | str) -> Optional[str]:
        """Returns the current HEAD commit hash, or None when git fails.

        Callers must propagate None honestly (e.g. "unknown" in the ledger);
        a fabricated sentinel hash is not acceptable provenance.
        """
        try:
            res = run_command(["git", "rev-parse", "HEAD"], cwd=str(cwd), timeout=10)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            pass
        return None

    @staticmethod
    def git_commit_candidate(cwd: Path | str, message: str) -> Optional[str]:
        """Stages all working directory changes and creates a git commit for the candidate."""
        try:
            run_command(["git", "add", "-A"], cwd=str(cwd), timeout=10)
            res = run_command(["git", "commit", "-m", message], cwd=str(cwd), timeout=10)
            if res.returncode == 0:
                return SupervisorMetaAgent.git_get_head_commit(cwd)
        except Exception:
            pass
        return None

    @staticmethod
    def git_rollback_candidate(cwd: Path | str, baseline_commit: str) -> bool:
        """Executes git reset --hard to baseline commit and git clean -fd to remove scratch files."""
        try:
            res_reset = run_command(["git", "reset", "--hard", baseline_commit], cwd=str(cwd), timeout=15)
            res_clean = run_command(["git", "clean", "-fd"], cwd=str(cwd), timeout=15)
            return res_reset.returncode == 0 and res_clean.returncode == 0
        except Exception:
            return False

    def evolve_solution(
        self,
        k: Kernel,
        task_id: str,
        problem_statement: str,
        max_generations: int = 3,
        turns_per_generation: Optional[int] = None,
        verify_fn: Optional[Callable[[], tuple[bool, int, int, str]]] = None,
        target_file: Optional[str] = None,
        target_files: Optional[list[str]] = None,
        max_stagnation_per_target: int = 3,
        verify_cmd: Optional[str] = None,
        tsv_path: Optional[Path | str] = None,
        initial_max_tokens: Optional[int] = None,
        scope_contract: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Runs iterative evolutionary generations to solve the problem statement.

        Bounded mode addresses the primary target only: target_files[0] (or
        target_file). Rotation across the rest of the list is a forever-mode
        feature (evolve_solution_forever); extra targets here are logged, not
        silently dropped. max_stagnation_per_target is accepted for CLI
        signature parity with forever mode.

        initial_max_tokens seeds the per-generation LLM budget (e.g. restored
        from a prior campaign's checkpoint, C5) so a task that already learned
        it needs a bigger budget does not re-learn it from GKH_LLM_MAX_TOKENS
        on every generation - see current_max_tokens below, escalated the same
        way current_turns already is.
        """
        if turns_per_generation is None:
            turns_per_generation = 25 if is_local_endpoint() else 4
        if target_file is None and target_files:
            target_file = target_files[0]
        if target_files and len(target_files) > 1:
            print(f"ℹ️ [SUPERVISOR] Bounded campaign targets primary file '{target_file}'; "
                  f"{len(target_files) - 1} additional target(s) rotate only in --forever mode.")
        _ = max_stagnation_per_target
        current_parent_id: Optional[str] = None
        best_organism: Optional[EpisodeOrganism] = None
        total_tokens = 0
        start_time = time.time()
        gen = -1  # generations_run reports 0 if max_generations=0 (loop body never runs)
        accumulated_paths: list[str] = []
        accumulated_queries: list[str] = []
        current_turns = turns_per_generation
        current_max_tokens = initial_max_tokens
        last_turns_used = 0
        last_had_diff = False
        tsv_file = Path(tsv_path) if tsv_path else (Path(k._cwd) / "results.tsv")
        last_entry: Optional[dict[str, Any]] = None
        campaign_infra_error: Optional[dict[str, Any]] = None

        autoresearch_contract = AutoresearchContract(
            workspace=str(k._cwd),
            verify_cmd=verify_cmd or "cargo test",
            tsv_path=str(tsv_file),
        )
        darwinian_policy = DarwinianSelectionPolicy(
            workspace=str(k._cwd),
            targets=target_files or ([target_file] if target_file else ["src/"]),
            max_stagnation_per_target=max_stagnation_per_target,
        )
        pareto_tracker = ParetoTracker()

        print(f"\n============================================================")
        print(f"=== [SUPERVISOR] Starting Evolutionary Run for {task_id} ===")
        print(f"============================================================")

        for gen in range(max_generations):
            print(f"\n--- [{_ts()}] [SUPERVISOR] Generation {gen + 1}/{max_generations} (Parent: {current_parent_id or 'ROOT'}) ---")

            # 1. Gather evolutionary context and past lineage — scoped to
            # this campaign's targets so cross-repo lineages (e.g. toy
            # calc.py campaigns in a shared DB) cannot leak in.
            lineage_context = self.log_view.render_context(
                task_id,
                current_parent_id,
                campaign_targets=target_files or ([target_file] if target_file else None),
            )

            # Accumulate discovered file paths + successful search/context queries from prior generations
            extra_lineage = []
            if accumulated_paths:
                dedup_paths = list(dict.fromkeys(accumulated_paths))[:10]
                extra_lineage.append(f"### [PRIOR DISCOVERED TARGET FILES]:\n" + "\n".join(f"- `{p}`" for p in dedup_paths))
            if accumulated_queries:
                dedup_queries = list(dict.fromkeys(accumulated_queries))[:10]
                extra_lineage.append(f"### [PRIOR SUCCESSFUL QUERIES & CONTEXT]:\n" + "\n".join(f"- {q}" for q in dedup_queries))

            if extra_lineage:
                extra_str = "\n\n".join(extra_lineage)
                if lineage_context:
                    lineage_context = f"{lineage_context}\n\n{extra_str}"
                else:
                    lineage_context = extra_str

            # Retrieve available stored skills
            skills_context = ""
            try:
                if hasattr(k, "list_skills"):
                    s_resp = k.list_skills()
                    payload = getattr(s_resp, "payload", {}) if s_resp else {}
                    if payload.get("available") and payload.get("skills"):
                        skills_list = payload.get("skills", [])
                        verified = [s for s in skills_list if s.get("status") == "verified"]
                        to_show = (verified if verified else skills_list)[:3]
                        if to_show:
                            lines = ["### [STORED SKILLS AVAILABLE]:"]
                            for s in to_show:
                                status_str = f" ({s.get('status')})" if s.get("status") else ""
                                lines.append(f"- `k.run_skill('{s.get('name')}')`{status_str}")
                            skills_context = "\n".join(lines)
            except Exception:
                pass

            # Generation boundary: reset read-refusal counters. The kernel is
            # shared across generations, so without this the counts accumulate
            # and the refusal law starts lying ("already read 10 times THIS
            # generation" — it was 10 across 5 generations), blocking every
            # legitimate re-read from iteration 2 onward (run-5 evidence).
            if hasattr(k, "_read_counts"):
                k._read_counts.clear()
            if hasattr(k, "_read_first_turn"):
                k._read_first_turn.clear()

            # 2. Formulate generation prompt brief
            gen_prompt = self._build_generation_prompt(
                problem_statement,
                gen + 1,
                max_generations,
                current_turns,
                lineage_context,
                workspace_root=str(k._cwd),
                skills_context=skills_context,
                verify_cmd=verify_cmd,
                target_file=target_file,
            )

            # 3. Dispatch worker subagent with clean context
            gen_recall_calls = 0
            gen_recall_tokens = 0
            gen_driver_recall_calls = 0
            gen_model_recall_calls = 0
            gen_recall_empty_calls = 0
            gen_driver_recall_empty_calls = 0
            gen_model_recall_empty_calls = 0
            gen_route_telemetry: dict[str, dict[str, int]] = {}

            def _on_recall(ev: RecallEvent):
                nonlocal gen_recall_calls, gen_recall_tokens, gen_driver_recall_calls, gen_model_recall_calls, gen_recall_empty_calls, gen_driver_recall_empty_calls, gen_model_recall_empty_calls, gen_route_telemetry
                gen_recall_calls += 1
                tokens = getattr(ev, "tokens_injected", 0)
                gen_recall_tokens += tokens
                origin = getattr(ev, "origin", "model")
                if origin == "driver":
                    gen_driver_recall_calls += 1
                else:
                    gen_model_recall_calls += 1
                status = getattr(ev, "status", "injected")
                if status == "returned_nothing":
                    gen_recall_empty_calls += 1
                    if origin == "driver":
                        gen_driver_recall_empty_calls += 1
                    else:
                        gen_model_recall_empty_calls += 1

                route = getattr(ev, "route", "search+thread")
                if route not in gen_route_telemetry:
                    gen_route_telemetry[route] = {"calls": 0, "tokens": 0, "empty": 0}
                gen_route_telemetry[route]["calls"] += 1
                gen_route_telemetry[route]["tokens"] += tokens
                if status == "returned_nothing":
                    gen_route_telemetry[route]["empty"] += 1

            unsub_recall = None
            if hasattr(k, "event_bus") and k.event_bus is not None:
                unsub_recall = k.event_bus.subscribe(RecallEvent, _on_recall)

            try:
                worker_result = run_agent_loop(
                    k=k,
                    task_statement=gen_prompt,
                    max_turns=current_turns,
                    max_tokens=current_max_tokens,
                    guided=True,
                    phase="EVOLVE_WORKER",
                )
            finally:
                if unsub_recall:
                    unsub_recall()
            current_max_tokens = worker_result.get("max_tokens", current_max_tokens)

            # Persist per-generation transcript (FR1)
            try:
                from ..driver import persist_generation_transcript
                persist_generation_transcript(
                    workspace_root=k._cwd,
                    campaign_id=task_id,
                    generation=gen + 1,
                    messages=worker_result.get("messages", []),
                    compaction_events=worker_result.get("compaction_events", []),
                    gcot_interventions=worker_result.get("gcot_interventions", []),
                )
            except Exception as ex:
                print(f"⚠️ [SUPERVISOR] Failed to persist generation transcript: {ex}")

            total_tokens += worker_result.get("usage", {}).get("total_tokens", 0)

            # 4. Extract diff and test results (untracked files included —
            # new deliverables ARE the candidate). Scoped to the campaign's
            # declared targets when present: stray workspace files (the
            # 2026-09-02 calc.py immortality loop) must not enter the patch.
            candidate_diff = ""
            try:
                candidate_diff = git_diff_including_untracked(
                    k._cwd,
                    targets=target_files or ([target_file] if target_file else None),
                    scope_contract=scope_contract,
                )
            except Exception as e:
                print(f"⚠️ [SUPERVISOR] git diff failed: {e}")

            # Check for reproduction script in workspace
            repro_code = ""
            repro_passed = False
            for repro_path in ("test_bug.py", "repro.py", "reproduce_issue.py"):
                rp = Path(k._cwd) / repro_path
                if rp.exists():
                    repro_code = rp.read_text(encoding="utf-8", errors="replace")
                    try:
                        # Don't let the supervisor's own repro run drop
                        # __pycache__/*.pyc into the candidate workspace —
                        # second layer under the diff-hygiene exclusions.
                        repro_env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
                        repro_receipt = run_command(["python3", str(rp)], cwd=k._cwd, timeout=15, env=repro_env)
                        repro_passed = (repro_receipt.returncode == 0)
                        if repro_receipt.timed_out:
                            print(f"⚠️ [SUPERVISOR] reproduction script timed out after 15s")
                    except KernelError as e:
                        print(f"⚠️ [SUPERVISOR] reproduction script failed to run: {e}")
                    break

            # Extract discoveries from worker run and accumulate for subsequent generations
            gen_paths, gen_queries = _extract_discoveries_from_worker(
                worker_result.get("messages", []), candidate_diff
            )
            accumulated_paths.extend(gen_paths)
            accumulated_queries.extend(gen_queries)

            # Check for infrastructure / transport failure (e.g. n_ctx limit exceeded, HTTP 400/500, stream drop)
            if worker_result.get("status") in ("INFRA_ERROR", "infra_error", "llm_error") or bool(worker_result.get("error")):
                infra_err = worker_result.get("error") or {"error": "Unknown LLM infrastructure failure"}
                campaign_infra_error = infra_err
                print(f"❌ [{_ts()}] [SUPERVISOR] Generation {gen + 1} aborted due to LLM infrastructure failure: {infra_err}")

                org = EpisodeOrganism(
                    parent_id=current_parent_id,
                    task_id=task_id,
                    iteration=gen + 1,
                    strategy_summary=f"Generation {gen + 1} aborted (infrastructure error: {infra_err})",
                    reproduction_code=repro_code,
                    reproduction_passed=False,
                    target_files=list(dict.fromkeys(gen_paths))[:10],
                    patch_diff=candidate_diff,
                    test_output=f"INFRASTRUCTURE ERROR: LLM endpoint failed with {infra_err}",
                    fitness=0.0,
                    status="infra_error",
                    reflection=f"Infrastructure failure: {infra_err}",
                    tokens_used=worker_result.get("usage", {}).get("total_tokens", 0),
                    prompt_tokens=worker_result.get("usage", {}).get("prompt_tokens", 0),
                    completion_tokens=worker_result.get("usage", {}).get("completion_tokens", 0),
                    recall_calls=gen_recall_calls,
                    recall_tokens_injected=gen_recall_tokens,
                    driver_recall_calls=gen_driver_recall_calls,
                    model_recall_calls=gen_model_recall_calls,
                    recall_empty_calls=gen_recall_empty_calls,
                    driver_recall_empty_calls=gen_driver_recall_empty_calls,
                    model_recall_empty_calls=gen_model_recall_empty_calls,
                    mandates_injected=worker_result.get("mandates_injected", 0),
                    amnesia_steers=worker_result.get("amnesia_steers", 0),
                    route_telemetry=json.dumps(gen_route_telemetry),
                    gcot_interventions=json.dumps(worker_result.get("gcot_interventions", [])),
                    tool_mode=worker_result.get("tool_mode", "codeblock"),
                )
                head_commit = self.git_get_head_commit(k._cwd)
                desc = f"Gen {gen + 1}: Infrastructure error: {str(infra_err)[:60]}"
                append_results_tsv(tsv_file, head_commit, 0.0, "infra_error", 0, desc)
                last_entry = {
                    "commit": head_commit,
                    "score": 0.0,
                    "status": "infra_error",
                    "complexity_delta": 0,
                    "description": desc,
                }
                self.learning_log.add_organism(org)
                break

            # 5. Run verification if provided — but NEVER trust a gate that the
            # diff itself weakened. Gate-gaming check: if the candidate diff
            # deletes/modifies any test/gate file, the keep is refused outright.
            resolved = False
            tests_passed = 0
            total_tests = 1
            test_output = ""
            gate_violation = diff_touches_gate_files(candidate_diff, verify_cmd or "")
            if gate_violation:
                test_output = "GATE VIOLATION: candidate diff deletes or modifies test/gate files — keep refused (gate would be vacuous)."
                print(f"🚫 [{_ts()}] [SUPERVISOR] Gate-gaming detected: diff touches test/gate files. Keep refused.")
            elif verify_fn:
                try:
                    resolved, tests_passed, total_tests, test_output = verify_fn()
                except Exception as e:
                    test_output = f"Verification error: {e}"

            # 6. Novelty & Stagnation Check
            pop = self.learning_log.get_task_population(task_id)
            failed_diffs = [o.patch_diff for o in pop if o.patch_diff and o.fitness < 0.8]
            stagnant, sim, matched_snippet = self.novelty_judge.is_stagnant(candidate_diff, failed_diffs)

            # 7. Create Organism record
            org = EpisodeOrganism(
                parent_id=current_parent_id,
                task_id=task_id,
                iteration=gen + 1,
                strategy_summary=f"Generation {gen + 1} attempt",
                reproduction_code=repro_code,
                reproduction_passed=repro_passed,
                target_files=list(dict.fromkeys(gen_paths))[:10],
                patch_diff=candidate_diff,
                # Keep the TAIL: cargo/unittest summary lines (which
                # parse_test_counts and compute_fitness read) sit at the
                # end of the output — head-truncation would amputate them.
                test_output=test_output[-1000:],
                tokens_used=worker_result.get("usage", {}).get("total_tokens", 0),
                prompt_tokens=worker_result.get("usage", {}).get("prompt_tokens", 0),
                completion_tokens=worker_result.get("usage", {}).get("completion_tokens", 0),
                recall_calls=gen_recall_calls,
                recall_tokens_injected=gen_recall_tokens,
                driver_recall_calls=gen_driver_recall_calls,
                model_recall_calls=gen_model_recall_calls,
                recall_empty_calls=gen_recall_empty_calls,
                driver_recall_empty_calls=gen_driver_recall_empty_calls,
                model_recall_empty_calls=gen_model_recall_empty_calls,
                mandates_injected=worker_result.get("mandates_injected", 0),
                amnesia_steers=worker_result.get("amnesia_steers", 0),
                route_telemetry=json.dumps(gen_route_telemetry),
                gcot_interventions=json.dumps(worker_result.get("gcot_interventions", [])),
                tool_mode=worker_result.get("tool_mode", "codeblock"),
            )
            org.compute_fitness(tests_passed, total_tests)
            if test_output:
                m_fit = re.search(r"FITNESS(?:_TOK_S)?=([\d\.]+)", test_output)
                if m_fit:
                    try:
                        org.fitness = float(m_fit.group(1))
                    except ValueError:
                        pass
                # Speed measurement discipline (Requirement 4):
                # Check for 3-run minimum wall-clock reporting e.g. SPEED_RUNS=[r1, r2, r3] or RUN_SPEEDS=[...]
                m_runs = re.search(r"(?:SPEED_RUNS|RUN_SPEEDS|TOK_S_RUNS)=\[([0-9.,\s]+)\]", test_output)
                if m_runs:
                    try:
                        runs = [float(x.strip()) for x in m_runs.group(1).split(",") if x.strip()]
                        if len(runs) >= 3:
                            print(f"⏱️ [{_ts()}] [SUPERVISOR] Verified 3-run wall-clock measurements: {runs} (median={sorted(runs)[len(runs)//2]})")
                        else:
                            print(f"⚠️ [{_ts()}] [SUPERVISOR] Speed measurement has fewer than 3 runs: {runs}")
                    except Exception:
                        pass

            # Evaluate against Hyperloom hardware critic
            critic_ok, critic_reason = HyperloomHardwareCritic.evaluate_critic(candidate_diff)
            if not critic_ok:
                print(f"⚠️ [{_ts()}] [SUPERVISOR] Hyperloom hardware critic refusal: {critic_reason}")

            # Evaluate numeric divergence gate for kernel-touching candidates
            divergence_passed = True
            divergence_reason = ""
            if resolved and not gate_violation and critic_ok:
                is_kernel = touches_kernel_files(
                    targets=gen_paths,
                    diff=candidate_diff,
                    kernel_patterns=getattr(self, "_active_kernel_patterns", None),
                )
                if is_kernel:
                    div_res = run_divergence_check_workflow(
                        workspace=k._cwd,
                        targets=gen_paths,
                        diff=candidate_diff,
                        kernel_patterns=getattr(self, "_active_kernel_patterns", None),
                        model_path=getattr(self, "_active_divergence_model", None),
                        max_abs_threshold=getattr(self, "_active_divergence_threshold", DEFAULT_MAX_ABS_DIFF_THRESHOLD) or DEFAULT_MAX_ABS_DIFF_THRESHOLD,
                    )
                    divergence_passed = div_res.passed
                    divergence_reason = div_res.reason
                    if div_res.coverage_status == "NOT_INDEPENDENTLY_VERIFIED":
                        print(f"ℹ️ [{_ts()}] [SUPERVISOR] Divergence gate: {div_res.reason}")
                    elif not divergence_passed:
                        print(f"🚫 [{_ts()}] [SUPERVISOR] Divergence gate rejection: {div_res.reason}")
                        test_output = f"{test_output}\nNUMERIC DIVERGENCE GATE REJECTION: {div_res.reason}".strip()

            # Evaluate blind external LLM reviewer gate
            reviewer_passed = True
            reviewer_reason = ""
            rev_url, rev_key, rev_model = resolve_llm_config(phase="REVIEWER")
            has_llm = bool(rev_url and rev_key and rev_model)
            if resolved and not gate_violation and critic_ok and divergence_passed:
                if not has_llm:
                    print(f"ℹ️ [{_ts()}] [SUPERVISOR] Blind reviewer gate: LLM reviewer credentials unconfigured; verification skipped")
                else:
                    rev_res = review_candidate_artifacts(
                        claimed_verdict=org.strategy_summary or "Tests passed! Solution verified.",
                        test_output=test_output,
                        patch_diff=candidate_diff,
                    )
                    if rev_res.unreachable:
                        reviewer_passed = True
                        reviewer_reason = "; ".join(rev_res.discrepancies) or rev_res.reasoning
                        print(f"ℹ️ [{_ts()}] [SUPERVISOR] Blind reviewer gate: LLM endpoint unreachable ({reviewer_reason}); verification skipped")
                    else:
                        reviewer_passed = rev_res.passed
                        reviewer_reason = "; ".join(rev_res.discrepancies) or rev_res.reasoning
                        if not reviewer_passed:
                            print(f"🚫 [{_ts()}] [SUPERVISOR] Blind reviewer gate rejection: {reviewer_reason}")
                            test_output = f"{test_output}\nBLIND REVIEWER GATE REJECTION: {reviewer_reason}".strip()

            # Darwinian selection and Autoresearch contract logging
            diff_sha = hashlib.sha256(candidate_diff.encode()).hexdigest()[:8] if candidate_diff else "none"
            darwinian_res = darwinian_policy.evaluate_candidate(
                target=darwinian_policy.active_target,
                metric=org.fitness,
                gate_passed=resolved and not gate_violation and critic_ok and divergence_passed and reviewer_passed,
                diff=candidate_diff,
            )
            autoresearch_contract.log_result(
                iteration=gen + 1,
                target=darwinian_policy.active_target,
                diff_sha=diff_sha,
                metric=org.fitness,
                status=darwinian_res["status"],
                verdict="PASS" if (resolved and not gate_violation and critic_ok and divergence_passed and reviewer_passed) else "FAIL",
            )
            pareto_tracker.add_candidate(CandidateEvaluation(
                candidate_id=org.id,
                speedup=org.fitness,
                parent_id=current_parent_id,
                diff_sha=diff_sha,
            ))

            if resolved and not gate_violation and critic_ok and divergence_passed and reviewer_passed:
                org.status = "resolved"
                org.strategy_summary = f"Generation {gen + 1} succeeded"
                org.reflection = "Tests passed! Solution verified."
                self.learning_log.add_organism(org)
                best_organism = org
                print(f"🎉 [{_ts()}] [SUPERVISOR] Task {task_id} RESOLVED on Generation {gen + 1} (Fitness: {org.fitness})!")

                # Synthesize and register reusable skill from actual winning actions
                try:
                    available_verbs = set(k.verbs.keys()) if hasattr(k, "verbs") else {"patch", "exec"}
                    extracted_recipe = _extract_recipe_from_history(worker_result.get("messages", []), available_verbs)
                    if extracted_recipe:
                        skill_name = f"solve_{task_id.replace('-', '_')}"
                        k.learn_skill(
                            name=skill_name,
                            recipe=extracted_recipe,
                            receipts=worker_result.get("receipts", []),
                        )
                        if hasattr(k, "verify_skill"):
                            k.verify_skill(skill_name)
                except Exception as e:
                    print(f"⚠️ [SUPERVISOR] skill registration failed: {e}")

                # Compute complexity delta and append results.tsv
                diff_lines = candidate_diff.splitlines()
                plus = sum(1 for l in diff_lines if l.startswith("+") and not l.startswith("+++"))
                minus = sum(1 for l in diff_lines if l.startswith("-") and not l.startswith("---"))
                complexity_delta = plus - minus
                head_commit = self.git_get_head_commit(k._cwd)
                desc = f"Gen {gen + 1}: {org.strategy_summary[:60]}"
                append_results_tsv(tsv_file, head_commit, org.fitness, "keep", complexity_delta, desc)
                last_entry = {
                    "commit": head_commit,
                    "score": org.fitness,
                    "status": "keep",
                    "complexity_delta": complexity_delta,
                    "description": desc,
                }
                break

            elif stagnant:
                org.status = "stagnant"
                org.reflection = f"Patch is {sim*100:.1f}% similar to failed previous attempt. Rejected."
                print(f"⚠️ [SUPERVISOR] Stagnant patch detected ({sim*100:.1f}% similarity). Mutating strategy.")
            elif worker_result.get("status") == "stalled_repetition":
                org.status = "stalled_repetition"
                org.reflection = worker_result.get("terminal_diagnostic") or "Stalled on 3 duplicate code executions (Circuit breaker)."
                print(f"🛑 [{_ts()}] [SUPERVISOR] Generation {gen + 1} stalled (Circuit breaker). Terminal diagnostic: {org.reflection[:120]}...")
            elif worker_result.get("status") == "TRUNCATION_LOOP":
                org.status = "truncation_loop"
                org.reflection = worker_result.get("terminal_diagnostic") or "Truncation loop: 3 consecutive token-cap turns with no code execution."
                print(f"🛑 [{_ts()}] [SUPERVISOR] Generation {gen + 1} terminated on truncation loop (token-cap spiral without code execution).")
            else:
                org.status = "failed"
                org.reflection = worker_result.get("terminal_diagnostic") or _extract_failure_reflection(test_output, tests_passed, total_tests)
                print(f"❌ [{_ts()}] [SUPERVISOR] Generation {gen + 1} failed. (Fitness: {org.fitness})")

            # Self-evolution (LLM-based reflective mutation) deliberately does
            # NOT run inline during live task delivery (design change,
            # 2026-08-28): it used to call ReflectiveMutator.mutate_skill_recipe
            # on every single failed/stagnant generation - a full extra LLM
            # turn per retry, whose output only ever fed org.strategy_summary
            # (a log field), with zero effect on the actual next attempt (the
            # next generation runs the same run_agent_loop worker episode
            # regardless of what the mutator said). Real trace-grounded
            # reflective mutation still exists (ReflectiveMutator, k.evolve_skill,
            # k.evolve_plugin) and still works - it's just never auto-fired
            # mid-campaign now. It belongs post-delivery, once a task is
            # actually approved, as a deliberate consolidation pass (k.dream),
            # not mixed into every retry of work still in flight.
            org.strategy_summary = org.reflection or "No usable reflection captured"

            # Compute complexity delta and append results.tsv
            diff_lines = candidate_diff.splitlines()
            plus = sum(1 for l in diff_lines if l.startswith("+") and not l.startswith("+++"))
            minus = sum(1 for l in diff_lines if l.startswith("-") and not l.startswith("---"))
            complexity_delta = plus - minus
            head_commit = self.git_get_head_commit(k._cwd)
            row_status = "keep" if resolved else "discard"
            desc = f"Gen {gen + 1}: {org.strategy_summary[:60]}"
            append_results_tsv(tsv_file, head_commit, org.fitness, row_status, complexity_delta, desc)
            last_entry = {
                "commit": head_commit,
                "score": org.fitness,
                "status": row_status,
                "complexity_delta": complexity_delta,
                "description": desc,
            }

            self.learning_log.add_organism(org)
            if best_organism is None or org.fitness > best_organism.fitness:
                best_organism = org
                current_parent_id = org.id

            if resolved:
                break

            # Adaptive turn budget: escalate when the generation starved
            # (unresolved, no diff produced, full budget exhausted).
            turns_used = sum(1 for m in worker_result.get("messages", []) if m.get("role") == "assistant")
            last_turns_used = turns_used
            last_had_diff = bool(candidate_diff.strip())
            current_turns, escalated = next_turn_budget(
                resolved=False,
                had_diff=last_had_diff,
                turns_used=turns_used,
                current=current_turns,
            )
            if escalated:
                print(f"📈 [{_ts()}] [SUPERVISOR] Turn-starvation detected (0 diffs in {turns_used} turns). Escalating turn budget to {current_turns}.")

            # Index traces in FTS
            for i, r in enumerate(worker_result.get("receipts", [])):
                self.log_store.insert_trace(
                    session_id=f"{task_id}_gen_{gen+1}",
                    task_id=task_id,
                    turn=i,
                    command=" ".join(getattr(r, "argv", [])),
                    stdout_sample=getattr(r, "stdout", "")[:1000],
                    stderr_sample=getattr(r, "stderr", "")[:1000],
                    diff_sample=candidate_diff[:1000],
                )

        # Restore best organism's patch to physical workspace on disk (Elitism workspace restoration)
        if best_organism is not None and best_organism.patch_diff:
            restore_error: Optional[str] = None
            campaign_targets = target_files or ([target_file] if target_file else None)
            # Apply-time sanitization (2026-09-02 immortality-loop forensics):
            # legacy DB rows carry patch bodies creating stray files
            # (calc.py) or harness telemetry; `git clean -fd` + raw `git
            # apply` re-created them at every campaign end. Strip artifact
            # hunks with the same helper used at record/render time, then
            # require the surviving patch to touch at least one campaign
            # target — a patch that touches none is not this campaign's work.
            patch_to_apply = strip_harness_artifact_hunks(best_organism.patch_diff)
            # git apply needs the trailing newline intact — test emptiness on
            # the stripped form but apply the verbatim text.
            if not patch_to_apply.strip():
                restore_error = (
                    "best organism's patch contained only harness telemetry artifacts — "
                    "nothing to restore"
                )
            elif campaign_targets:
                touched = diff_file_paths(patch_to_apply)
                if not any(target_paths_match(p, t) for p in touched for t in campaign_targets):
                    restore_error = (
                        f"elitism restore refused: best organism's patch touches no campaign "
                        f"target (touched: {touched}, targets: {campaign_targets})"
                    )
            try:
                run_command(["git", "checkout", "."], cwd=k._cwd, timeout=15)
                run_command(["git", "clean", "-fd"], cwd=k._cwd, timeout=15)
                if restore_error is None:
                    apply_receipt = run_command(
                        ["git", "apply", "-"],
                        cwd=k._cwd,
                        timeout=15,
                        input_text=patch_to_apply,
                    )
                    if apply_receipt.returncode != 0:
                        restore_error = apply_receipt.stderr
                else:
                    print(f"🚫 [{_ts()}] [SUPERVISOR] {restore_error}")
            except KernelError as e:
                restore_error = str(e)
            if restore_error is not None:
                # The workspace was just reset and the best patch did not
                # land: any status computed earlier no longer matches the
                # files on disk. Stop loudly instead of reporting a result
                # measured against a different workspace.
                print(f"❌ [SUPERVISOR] Elitism restore failed, refusing to report against a mismatched workspace: {restore_error}")
                training_export_path = None
                try:
                    training_export_path = export_campaign_training_data(
                        campaign_id=task_id,
                        db_path=getattr(self.learning_log, "db_path", None),
                        tsv_path=tsv_file,
                        terminal_status="ELITISM_RESTORE_FAILED",
                    )
                except Exception as e:
                    print(f"⚠️ [SUPERVISOR] Campaign training-corpus export failed: {e}")
                result = {
                    "task_id": task_id,
                    "status": "ELITISM_RESTORE_FAILED",
                    "resolved": False,
                    "generations_run": gen + 1,
                    "best_fitness": best_organism.fitness,
                    "duration": time.time() - start_time,
                    "tokens": total_tokens,
                    "patch_diff": best_organism.patch_diff,
                    "turns_used": last_turns_used,
                    "starved": False,
                    "restore_error": restore_error,
                    "max_tokens": current_max_tokens,
                }
                return self._attach_campaign_evaluation(
                    k=k,
                    result=result,
                    task_id=task_id,
                    problem_statement=problem_statement,
                    terminal_status="ELITISM_RESTORE_FAILED",
                    started_at=start_time,
                    verify_cmd=verify_cmd,
                    final_root_cause=restore_error,
                    guardrails={"elitism_restore": {"status": "failed", "reason": restore_error}},
                    training_export_path=training_export_path,
                )

        duration = time.time() - start_time
        resolved_flag = best_organism.status == "resolved" if best_organism else False
        if campaign_infra_error is not None:
            campaign_status = "INFRA_ERROR"
        elif resolved_flag:
            campaign_status = "RESOLVED"
        else:
            campaign_status = "UNRESOLVED"

        # Curation & ML training corpus export (spec.md Requirement 7 / Phase 6)
        training_export_path = None
        try:
            training_export_path = export_campaign_training_data(
                campaign_id=task_id,
                db_path=getattr(self.learning_log, "db_path", None),
                tsv_path=tsv_file,
                terminal_status=campaign_status,
            )
        except Exception as e:
            print(f"⚠️ [SUPERVISOR] Campaign training-corpus export failed: {e}")

        res_dict = {
            "task_id": task_id,
            "status": campaign_status,
            "resolved": resolved_flag,
            "generations_run": gen + 1,
            "best_fitness": best_organism.fitness if best_organism else 0.0,
            "duration": duration,
            "tokens": total_tokens,
            "patch_diff": best_organism.patch_diff if best_organism else "",
            "turns_used": last_turns_used,
            "starved": (not resolved_flag) and (not last_had_diff) and (last_turns_used >= current_turns) and (campaign_infra_error is None),
            "commit": (last_entry or {}).get("commit", "unknown"),
            "complexity_delta": (last_entry or {}).get("complexity_delta", 0),
            "description": (last_entry or {}).get("description", ""),
            "last_entry": last_entry,
            "max_tokens": current_max_tokens,
        }
        if campaign_infra_error is not None:
            res_dict["error"] = campaign_infra_error
        return self._attach_campaign_evaluation(
            k=k,
            result=res_dict,
            task_id=task_id,
            problem_statement=problem_statement,
            terminal_status=campaign_status,
            started_at=start_time,
            verify_cmd=verify_cmd,
            final_root_cause=(best_organism.reflection if best_organism and best_organism.reflection else None),
            guardrails={
                "campaign_status": campaign_status,
                "resolved": resolved_flag,
                "infra_error": campaign_infra_error,
                "generations_run": gen + 1,
            },
            training_export_path=training_export_path,
        )


    def evolve_solution_forever(
        self,
        k: Kernel,
        task_id: str,
        problem_statement: str,
        turns_per_generation: Optional[int] = None,
        verify_fn: Optional[Callable[[], tuple[bool, int, int, str]]] = None,
        stop_file: str = ".stop_evolution",
        max_stagnation_depth: int = 5,
        target_file: Optional[str] = None,
        target_files: Optional[list[str]] = None,
        max_stagnation_per_target: int = 3,
        max_total_iterations: Optional[int] = None,
        verify_cmd: Optional[str] = None,
        tsv_path: Optional[Path | str] = None,
        initial_max_tokens: Optional[int] = None,
        scope_contract: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Runs an open-ended, continuous evolution loop with target rotation and iteration bounds.
        Implements Karpathy autoresearch mechanics with stagnation backoff and multi-target rotation.
        NEVER pauses to ask the user whether to continue.

        initial_max_tokens (C5) seeds current_max_tokens, carried forward across
        outer iterations the same way current_turns already is - so a budget a
        prior campaign (or process) already escalated to isn't relearned from
        scratch on the next iteration or resume.
        """
        if turns_per_generation is None:
            turns_per_generation = 25 if is_local_endpoint() else 4
        start_time = time.time()
        gen = 0
        total_tokens = 0
        current_parent_id: Optional[str] = None
        best_organism: Optional[EpisodeOrganism] = None
        stagnation_depth = 0
        stopped_by_signal = False
        stopped_by_infra_error = False
        infra_error_details = None
        resolved_any = False
        tsv_file = Path(tsv_path) if tsv_path else (Path(k._cwd) / "results.tsv")

        # Multi-target setup
        candidate_targets = target_files or ([target_file] if target_file else [])
        target_idx = 0
        target_stagnation_count = 0
        target_history: list[str] = []
        current_turns = turns_per_generation
        current_max_tokens = initial_max_tokens

        print(f"\n============================================================")
        print(f"=== [SUPERVISOR] Starting FOREVER Evolution for {task_id} ===")
        if candidate_targets:
            print(f"=== Candidate Targets: {', '.join(candidate_targets)} (Stagnation threshold: {max_stagnation_per_target}) ===")
        if max_total_iterations:
            print(f"=== Campaign Iteration Ceiling: {max_total_iterations} iterations ===")
        print(f"=== Stop condition: touch {stop_file} or send SIGINT/SIGTERM ===")
        print(f"============================================================")

        try:
            while True:
                # Check stop file
                if (Path(k._cwd) / stop_file).exists():
                    print(f"🛑 [{_ts()}] [SUPERVISOR] Stop file '{stop_file}' detected. Terminating forever loop.")
                    stopped_by_signal = True
                    break

                if max_total_iterations is not None and gen >= max_total_iterations:
                    print(f"🏁 [{_ts()}] [SUPERVISOR FOREVER] Reached maximum campaign iteration limit ({max_total_iterations}). Terminating.")
                    break

                gen += 1
                current_target = candidate_targets[target_idx % len(candidate_targets)] if candidate_targets else None
                if current_target:
                    target_history.append(current_target)

                target_info = f", Target: {current_target}" if current_target else ""
                print(f"\n--- [{_ts()}] [SUPERVISOR FOREVER] Iteration {gen} (Parent: {current_parent_id or 'ROOT'}, Stagnation Depth: {stagnation_depth}{target_info}) ---")

                baseline_commit = self.git_get_head_commit(k._cwd)

                # Run one generation
                res = self.evolve_solution(
                    k=k,
                    task_id=f"{task_id}_iter_{gen}",
                    problem_statement=problem_statement,
                    max_generations=1,
                    turns_per_generation=current_turns,
                    verify_fn=verify_fn,
                    target_file=current_target,
                    verify_cmd=verify_cmd,
                    initial_max_tokens=current_max_tokens,
                    scope_contract=scope_contract,
                )
                total_tokens += res.get("tokens", 0)
                current_max_tokens = res.get("max_tokens", current_max_tokens)

                # Adaptive turn budget: escalate between iterations when the
                # generation starved (unresolved, no diff, full budget used).
                current_turns, escalated = next_turn_budget(
                    resolved=bool(res.get("resolved")),
                    had_diff=bool((res.get("patch_diff") or "").strip()),
                    turns_used=res.get("turns_used", current_turns),
                    current=current_turns,
                )
                if escalated:
                    print(f"📈 [{_ts()}] [SUPERVISOR FOREVER] Turn-starvation in iteration {gen}. Escalating turn budget to {current_turns}.")

                # Check if solved or improved
                pop = self.learning_log.get_task_population(f"{task_id}_iter_{gen}")
                latest_org = pop[-1] if pop else None

                if res.get("status") == "INFRA_ERROR":
                    print(f"🛑 [{_ts()}] [SUPERVISOR FOREVER] Iteration {gen} hit infrastructure error: {res.get('error')}. Halting forever campaign.")
                    stopped_by_infra_error = True
                    infra_error_details = res.get("error")
                    break

                if res.get("resolved"):
                    resolved_any = True
                    print(f"🎉 [{_ts()}] [SUPERVISOR FOREVER] Iteration {gen} resolved/advanced successfully!")
                    fit_score = latest_org.fitness if latest_org else res.get("best_fitness", 1.0)
                    # Persist the keep as a git commit — otherwise the next
                    # iteration's baseline is still pre-keep HEAD and any later
                    # discard wipes the kept work (phase1b run-3 evidence:
                    # response.rs resolved twice, deleted by the next rollback).
                    kept_head = self.git_commit_candidate(k._cwd, f"gkh: keep iteration {gen} (fitness {fit_score:.4f})")
                    append_results_tsv(
                        tsv_path=tsv_file,
                        commit=kept_head or self.git_get_head_commit(k._cwd),
                        score=fit_score,
                        status="keep",
                        complexity_delta=0,
                        description=f"Iteration {gen} resolved task (fitness: {fit_score:.4f})",
                    )
                    if latest_org:
                        best_organism = latest_org
                        current_parent_id = latest_org.id
                    stagnation_depth = 0
                    target_stagnation_count = 0
                    continue

                # Stagnation tracking & Backtracking
                pop = self.learning_log.get_task_population(f"{task_id}_iter_{gen}")
                latest_org = pop[-1] if pop else None
                if latest_org and latest_org.status == "stagnant":
                    stagnation_depth += 1
                    target_stagnation_count += 1
                    append_results_tsv(
                        tsv_path=tsv_file,
                        commit=baseline_commit,
                        score=latest_org.fitness,
                        status="discard",
                        complexity_delta=0,
                        description=f"Iteration {gen} stagnant mutation",
                    )
                    if stagnation_depth >= max_stagnation_depth:
                        print(f"🔄 [{_ts()}] [SUPERVISOR FOREVER] Stagnation limit ({max_stagnation_depth}) hit. Backtracking lineage to ROOT.")
                        current_parent_id = None
                        stagnation_depth = 0
                else:
                    stagnation_depth = 0
                    if latest_org and latest_org.fitness > 0.0 and (best_organism is None or latest_org.fitness > best_organism.fitness):
                        best_organism = latest_org
                        current_parent_id = latest_org.id
                        target_stagnation_count = 0
                        append_results_tsv(
                            tsv_path=tsv_file,
                            commit=self.git_get_head_commit(k._cwd),
                            score=latest_org.fitness,
                            status="keep",
                            complexity_delta=0,
                            description=f"Iteration {gen} fitness improvement ({latest_org.fitness})",
                        )
                    elif latest_org:
                        target_stagnation_count += 1
                        append_results_tsv(
                            tsv_path=tsv_file,
                            commit=baseline_commit,
                            score=latest_org.fitness,
                            status="discard",
                            complexity_delta=0,
                            description=f"Iteration {gen} discarded (no improvement)",
                        )

                # Target file rotation check
                if candidate_targets and target_stagnation_count >= max_stagnation_per_target:
                    prev_target = current_target
                    target_idx = (target_idx + 1) % len(candidate_targets)
                    new_target = candidate_targets[target_idx % len(candidate_targets)]
                    target_stagnation_count = 0
                    print(f"🔄 [{_ts()}] [SUPERVISOR FOREVER] Target '{prev_target}' stagnant ({max_stagnation_per_target} attempts). Rotating focus to '{new_target}'.")

        except KeyboardInterrupt:
            print(f"\n⚠️ [{_ts()}] [SUPERVISOR FOREVER] Received KeyboardInterrupt. Gracefully halting.")
            stopped_by_signal = True

        duration = time.time() - start_time
        if resolved_any:
            campaign_status = "RESOLVED"
        elif stopped_by_infra_error:
            campaign_status = "INFRA_ERROR"
        elif stopped_by_signal:
            campaign_status = "STOPPED_BY_SIGNAL"
        else:
            campaign_status = "ITERATION_LIMIT"

        # Curation & ML training corpus export (spec.md Requirement 7 / Phase 6)
        training_export_path = None
        try:
            training_export_path = export_campaign_training_data(
                campaign_id=task_id,
                db_path=getattr(self.learning_log, "db_path", None),
                tsv_path=tsv_file,
                terminal_status=campaign_status,
            )
        except Exception as e:
            print(f"⚠️ [SUPERVISOR FOREVER] Campaign training-corpus export failed: {e}")

        res_forever = {
            "task_id": task_id,
            "status": campaign_status,
            "generations_run": gen,
            "iterations_run": gen,
            "target_history": target_history,
            "best_fitness": best_organism.fitness if best_organism else 0.0,
            "duration": duration,
            "tokens": total_tokens,
            "stopped_by_signal": stopped_by_signal,
            "patch_diff": best_organism.patch_diff if best_organism else "",
            "max_tokens": current_max_tokens,
        }
        if stopped_by_infra_error and infra_error_details is not None:
            res_forever["error"] = infra_error_details
        return self._attach_campaign_evaluation(
            k=k,
            result=res_forever,
            task_id=task_id,
            problem_statement=problem_statement,
            terminal_status=campaign_status,
            started_at=start_time,
            verify_cmd=verify_cmd,
            final_root_cause=infra_error_details if stopped_by_infra_error else None,
            guardrails={
                "campaign_status": campaign_status,
                "stopped_by_signal": stopped_by_signal,
                "stopped_by_infra_error": stopped_by_infra_error,
                "iterations_run": gen,
                "target_history": target_history,
            },
            training_export_path=training_export_path,
        )


    def _build_generation_prompt(
        self,
        problem_statement: str,
        generation: int,
        max_generations: int,
        turns_per_gen: int,
        lineage_context: str,
        workspace_root: str | None = None,
        skills_context: str = "",
        verify_cmd: str | None = None,
        target_file: str | None = None,
    ) -> str:
        parts = [
            f"# EVOLUTIONARY EPISODE (Generation {generation}/{max_generations})",
            f"You have a strict budget of {turns_per_gen} turns for this episode.",
            "The budget is a ceiling, not a quota: when the gate passes, end with DONE immediately.",
            "Batch independent `k.read()` calls into ONE code block — a single turn can read several files.",
            # Pruned 2026-09-02 (mandate reduction pass): "files are modified ONLY
            # via k.write/k.patch, other fences are PROSE" - mechanically enforced
            # by the unconditional bare-def interceptor (driver.py:1789 raises with
            # k.patch guidance) and by extraction only executing ```python blocks.
            "Call `k.status()` before reasoning through anything a plugin might already certify (e.g. arithmetic, "
            "recall). It lists every loaded plugin and its verbs — invoke one via `k.plugin(NAME).VERB(...)`. "
            "Never compute or assert something inline that a plugin verb already covers.",
            "",
        ]
        if workspace_root:
            # Pruned 2026-09-02: "Never prefix commands with cd /home/user..." -
            # k.exec already runs with the episode cwd (kernel.py:457), and a
            # stray cd to a nonexistent path fails with an honest bash error
            # receipt, no side effects. The affirmative form below suffices.
            parts.extend([
                f"## WORKSPACE: `k.exec()` already runs with cwd={workspace_root!r}. "
                "Run commands directly, no `cd` needed.",
                "",
            ])
        if target_file:
            parts.extend([
                f"## TARGET FOCUS FILE: `{target_file}`",
                f"Your mutations for this generation should focus on `{target_file}`.",
                "",
            ])

        if verify_cmd:
            parts.extend([
                "## EPISODE EXECUTION MANDATE:",
                f"1. Turns 1-2: Read target lines in `{target_file or 'target file'}` via `k.read()` or search AST symbols.",
                f"2. Turns 3-5: Formulate and apply AST patch via `k.patch('{target_file or 'file'}', target='...', replacement='...')`.",
                f"3. Turns 6+: Execute verification via `k.exec('{verify_cmd}')`, confirm gate pass, and end with `DONE`.",
                "",
                "## PROBLEM STATEMENT:",
                problem_statement,
            ])
        else:
            parts.extend([
                "## EPISODE EXECUTION MANDATE:",
                "1. Turns 1-2: Inspect relevant symbols via `k.context()` or `k.read()`.",
                "2. Turns 3-4: Apply precise fix directly via `k.patch()` or `k.write()`.",
                "3. Turns 5+: Verify solution and finish with `DONE`.",
                "",
                "## PROBLEM STATEMENT:",
                problem_statement,
            ])
        # Inline the referenced spec's content (2026-09-02 d1 campaign
        # forensics: the prompt named conductor/tracks/.../spec.md but the
        # live model never opened it — 40 source reads, zero spec reads).
        # The path reference stays in the problem statement; the content is
        # appended, capped, with an explicit truncation marker. A missing or
        # unreadable spec degrades to the path-only form — nothing fabricated.
        spec_section = _inline_spec_section(problem_statement, workspace_root)
        if spec_section:
            parts.extend(["", spec_section])
        if lineage_context:
            parts.extend(["", "## LINEAGE MEMORY & LESSONS LEARNED:", lineage_context])
        if skills_context:
            parts.extend(["", "## REUSABLE SKILLS:", skills_context])
        return "\n".join(parts)
