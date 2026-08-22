"""GKH Evolutionary Supervisor (Meta-Agent).

Orchestrates multi-generation evolutionary problem solving over SWE-bench tasks.
Manages lineage branching, post-mortem reflection, novelty filtering, and skill synthesis.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Optional

from grounded_kernel.driver import run_agent_loop
from grounded_kernel.kernel import Kernel
from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, LearningLogView
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge


def _ts() -> str:
    """Timestamp prefix for supervisor log lines — same rationale as
    driver._ts(): diagnose a hang from the log alone."""
    return time.strftime("%H:%M:%S")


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

    def evolve_solution(
        self,
        k: Kernel,
        task_id: str,
        problem_statement: str,
        max_generations: int = 3,
        turns_per_generation: int = 4,
        verify_fn: Optional[Callable[[], tuple[bool, int, int, str]]] = None,
    ) -> dict[str, Any]:
        """Runs iterative evolutionary generations to solve the problem statement."""
        current_parent_id: Optional[str] = None
        best_organism: Optional[EpisodeOrganism] = None
        total_tokens = 0
        start_time = time.time()
        gen = -1  # generations_run reports 0 if max_generations=0 (loop body never runs)

        print(f"\n============================================================")
        print(f"=== [SUPERVISOR] Starting Evolutionary Run for {task_id} ===")
        print(f"============================================================")

        for gen in range(max_generations):
            print(f"\n--- [{_ts()}] [SUPERVISOR] Generation {gen + 1}/{max_generations} (Parent: {current_parent_id or 'ROOT'}) ---")

            # 1. Gather evolutionary context and past lineage
            lineage_context = self.log_view.render_context(task_id, current_parent_id)
            
            # 2. Formulate generation prompt brief
            gen_prompt = self._build_generation_prompt(
                problem_statement,
                gen + 1,
                max_generations,
                turns_per_generation,
                lineage_context,
                workspace_root=str(k._cwd),
            )

            # 3. Dispatch worker subagent with clean context
            worker_result = run_agent_loop(
                k=k,
                task_statement=gen_prompt,
                max_turns=turns_per_generation,
                guided=True,
            )
            total_tokens += worker_result.get("usage", {}).get("total_tokens", 0)

            # 4. Extract diff and test results
            candidate_diff = ""
            try:
                diff_proc = subprocess.run(["git", "diff"], cwd=k._cwd, capture_output=True, text=True, timeout=15)
                candidate_diff = diff_proc.stdout
            except (subprocess.SubprocessError, FileNotFoundError, OSError) as e:
                print(f"⚠️ [SUPERVISOR] git diff failed: {e}")

            # Check for reproduction script in workspace
            repro_code = ""
            repro_passed = False
            for repro_path in ("test_bug.py", "repro.py", "reproduce_issue.py"):
                rp = Path(k._cwd) / repro_path
                if rp.exists():
                    repro_code = rp.read_text(encoding="utf-8", errors="replace")
                    try:
                        repro_run = subprocess.run(["python3", str(rp)], cwd=k._cwd, capture_output=True, text=True, timeout=15)
                        repro_passed = (repro_run.returncode == 0)
                    except (subprocess.SubprocessError, FileNotFoundError, OSError) as e:
                        print(f"⚠️ [SUPERVISOR] reproduction script failed to run: {e}")
                    break

            # 5. Run verification if provided
            resolved = False
            tests_passed = 0
            total_tests = 1
            test_output = ""
            if verify_fn:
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
                patch_diff=candidate_diff,
                test_output=test_output[:1000],
                tokens_used=worker_result.get("usage", {}).get("total_tokens", 0),
            )
            org.compute_fitness(tests_passed, total_tests)

            if resolved:
                org.status = "resolved"
                org.reflection = "Tests passed! Solution verified."
                self.learning_log.add_organism(org)
                best_organism = org
                print(f"🎉 [{_ts()}] [SUPERVISOR] Task {task_id} RESOLVED on Generation {gen + 1} (Fitness: {org.fitness})!")
                
                # Synthesize and register reusable skill
                try:
                    k.learn_skill(
                        name=f"solve_{task_id.replace('-', '_')}",
                        recipe=[
                            {"verb": "patch", "note": f"apply verified fix for {task_id}"},
                            {"verb": "exec", "note": "run verification suite"},
                        ],
                        receipts=worker_result.get("receipts", []),
                    )
                except Exception as e:
                    print(f"⚠️ [SUPERVISOR] skill registration failed: {e}")
                break

            elif stagnant:
                org.status = "stagnant"
                org.reflection = f"Patch is {sim*100:.1f}% similar to failed previous attempt. Rejected."
                print(f"⚠️ [SUPERVISOR] Stagnant patch detected ({sim*100:.1f}% similarity). Mutating strategy.")
            else:
                org.status = "failed"
                org.reflection = f"Tests failed ({tests_passed}/{total_tests}). Reviewing test errors for mutation."
                print(f"❌ [{_ts()}] [SUPERVISOR] Generation {gen + 1} failed. (Fitness: {org.fitness})")

            self.learning_log.add_organism(org)
            if best_organism is None or org.fitness > best_organism.fitness:
                best_organism = org
                current_parent_id = org.id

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

        duration = time.time() - start_time
        return {
            "task_id": task_id,
            "resolved": best_organism.status == "resolved" if best_organism else False,
            "generations_run": gen + 1,
            "best_fitness": best_organism.fitness if best_organism else 0.0,
            "duration": duration,
            "tokens": total_tokens,
            "patch_diff": best_organism.patch_diff if best_organism else "",
        }

    def _build_generation_prompt(
        self,
        problem_statement: str,
        generation: int,
        max_generations: int,
        turns_per_gen: int,
        lineage_context: str,
        workspace_root: str | None = None,
    ) -> str:
        parts = [
            f"# EVOLUTIONARY EPISODE (Generation {generation}/{max_generations})",
            f"You have a strict budget of {turns_per_gen} turns for this episode.",
            "",
        ]
        if workspace_root:
            parts.extend([
                f"## WORKSPACE: `k.exec()` already runs with cwd={workspace_root!r}. "
                "Never prefix commands with `cd /home/user` or any other path from the "
                "problem statement's own example text — that path does not exist here. "
                "Run commands directly (e.g. `k.exec('uv run --python 3.9 python test_bug.py')`), "
                "no `cd` needed.",
                "",
            ])
        parts.extend([
            "## 3-PHASE EPISODE MANDATE:",
            "1. Turn 0-1: Locate AST symbol via `k.context()` and confirm reproduction script via `k.exec('python3 test_bug.py')`.",
            "2. Turn 2: Apply precise fix directly via `k.patch(path, target='...', replacement='...')`.",
            "3. Turn 3: Verify tests via `k.exec('pytest ...')` and end with `DONE`.",
            "",
            "## PROBLEM STATEMENT:",
            problem_statement,
        ])
        if lineage_context:
            parts.extend(["", "## LINEAGE MEMORY & LESSONS LEARNED:", lineage_context])
        return "\n".join(parts)
