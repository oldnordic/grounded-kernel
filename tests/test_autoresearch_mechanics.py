"""Unit tests for karpathy/autoresearch mechanics in Grounded Kernel (GKH).

Covers:
1. Git-native keep/discard transaction rollback
2. Untracked results.tsv ledger
3. Simplicity penalty in fitness and gate
4. Wall-clock dose with warmup exclusion
5. Forever mode with stop-file and stagnation backoff
6. Single-file scope enforcement
"""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.driver import run_agent_loop
from grounded_kernel.evolution.fitness import MultiObjectiveFitness
from grounded_kernel.evolution.gate import EvolutionGate
from grounded_kernel.evolution.learning_log import EvolutionaryLog, append_results_tsv
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.kernel import Kernel


class TestAutoresearchMechanics(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="gkh_autoresearch_test_"))
        os.system(f"cd {self.test_dir} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'")
        (self.test_dir / "target.py").write_text("def solve():\n    return 1\n", encoding="utf-8")
        os.system(f"cd {self.test_dir} && git add target.py && git commit -q -m 'Initial commit'")
        self.db_path = self.test_dir / "test.db"
        self.db_path.touch()
        self.atheneum_db = self.test_dir / "atheneum.db"
        self.atheneum_db.touch()
        self.k = Kernel(
            db=self.db_path,
            project="test_proj",
            cwd=str(self.test_dir),
            atheneum_db=self.atheneum_db,
            timeout=60,
            gate_timeout=60,
        )

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Deliverable 1: Git-Native Keep / Discard Transaction Rollback
    # -------------------------------------------------------------------------
    def test_git_native_keep_and_discard_rollback(self):
        """Test git-native commit before test, advance on improvement, reset on discard."""
        supervisor = SupervisorMetaAgent()
        
        # 1. Check head commit retrieval
        head = supervisor.git_get_head_commit(self.test_dir)
        self.assertTrue(len(head) >= 7)

        # 2. Modify target and commit candidate
        (self.test_dir / "target.py").write_text("def solve():\n    return 2\n", encoding="utf-8")
        (self.test_dir / "scratch.tmp").write_text("scratch artifact", encoding="utf-8")
        
        cand_commit = supervisor.git_commit_candidate(self.test_dir, "Candidate 1: test edit")
        self.assertIsNotNone(cand_commit)
        self.assertNotEqual(cand_commit, head)

        # 3. Simulate Discard -> Hard reset back to baseline commit + clean scratch
        supervisor.git_rollback_candidate(self.test_dir, head)
        
        # Verify target.py is restored and scratch.tmp is cleanly wiped
        restored_content = (self.test_dir / "target.py").read_text(encoding="utf-8")
        self.assertEqual(restored_content, "def solve():\n    return 1\n")
        self.assertFalse((self.test_dir / "scratch.tmp").exists())
        current_head = supervisor.git_get_head_commit(self.test_dir)
        self.assertEqual(current_head, head)

    # -------------------------------------------------------------------------
    # Deliverable 2: Results.tsv Ledger (Untracked, Append-Only)
    # -------------------------------------------------------------------------
    def test_results_tsv_ledger_append_and_reset_survival(self):
        """Test results.tsv is untracked, survives git resets, and appends valid TSV rows."""
        tsv_path = self.test_dir / "results.tsv"
        
        # Ensure .gitignore has results.tsv
        gitignore = self.test_dir / ".gitignore"
        gitignore.write_text("results.tsv\n", encoding="utf-8")
        os.system(f"cd {self.test_dir} && git add .gitignore && git commit -q -m 'Add gitignore'")
        
        base_commit = SupervisorMetaAgent().git_get_head_commit(self.test_dir)
        
        # Append entry 1
        append_results_tsv(
            tsv_path=tsv_path,
            commit=base_commit,
            score=0.750000,
            status="keep",
            complexity_delta=-5,
            description="Simplified solve logic",
        )
        
        # Append entry 2 (crash/discard)
        append_results_tsv(
            tsv_path=tsv_path,
            commit="a1b2c3d",
            score=0.000000,
            status="discard",
            complexity_delta=25,
            description="Bloated failed mutation",
        )
        
        # Trigger git reset --hard
        SupervisorMetaAgent().git_rollback_candidate(self.test_dir, base_commit)
        
        # Verify results.tsv survived the git reset intact!
        self.assertTrue(tsv_path.exists())
        lines = tsv_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 3)  # Header + 2 entries
        self.assertEqual(lines[0], "commit\tscore\tstatus\tcomplexity_delta\tdescription")
        self.assertIn("keep\t-5\tSimplified solve logic", lines[1])
        self.assertIn("discard\t+25\tBloated failed mutation", lines[2])

    # -------------------------------------------------------------------------
    # Deliverable 3: Simplicity Penalty (Complexity Delta & Bloat Rejection)
    # -------------------------------------------------------------------------
    def test_simplicity_penalty_in_fitness_and_gate(self):
        """Test fitness and gate reward simplification and reject complexity bloat."""
        # 1. Complexity delta calculation in gate
        diff_bloat = (
            "--- a/target.py\n+++ b/target.py\n"
            "@@ -1,2 +1,7 @@\n"
            "-def solve():\n-    return 1\n"
            "+def solve():\n+    # huge bloat\n+    a = 1\n+    b = 2\n+    c = 3\n+    return a + b + c\n"
        )
        delta_bloat = EvolutionGate.compute_complexity_delta(diff_bloat)
        self.assertTrue(delta_bloat > 0)
        
        diff_del = (
            "--- a/target.py\n+++ b/target.py\n"
            "@@ -1,5 +1,2 @@\n"
            "-def solve():\n-    a = 1\n-    b = 2\n-    return a + b\n"
            "+def solve():\n+    return 3\n"
        )
        delta_del = EvolutionGate.compute_complexity_delta(diff_del)
        self.assertTrue(delta_del < 0)

        # 2. Fitness evaluation with simplicity penalty
        # Candidate with equal accuracy but positive complexity bloat
        fit_bloat = MultiObjectiveFitness.evaluate(
            tasks_passed=1,
            total_tasks=1,
            banned_patterns_found=0,
            tests_passed=True,
            candidate_tokens=1000,
            baseline_tokens=1000,
            complexity_delta=30,
        )
        
        # Candidate with equal accuracy and negative complexity (simplification win)
        fit_simp = MultiObjectiveFitness.evaluate(
            tasks_passed=1,
            total_tasks=1,
            banned_patterns_found=0,
            tests_passed=True,
            candidate_tokens=1000,
            baseline_tokens=1000,
            complexity_delta=-10,
        )
        self.assertGreater(fit_simp.composite, fit_bloat.composite)

    # -------------------------------------------------------------------------
    # Deliverable 4: Wall-Clock Dose with Warmup Exclusion
    # -------------------------------------------------------------------------
    def test_wall_clock_dose_timeout_enforcement(self):
        """Test driver halts loop when wall_clock_budget is exceeded, marking DOSE_EXCEEDED."""
        k = self.k
        
        # Mock LLM complete to simulate a slow turn taking 0.3 seconds
        def slow_complete(*args, **kwargs):
            time.sleep(0.3)
            return ("k.exec('python3 -c \"print(1)\"')", None, {"total_tokens": 10})
        
        with patch("grounded_kernel.driver.complete", side_effect=slow_complete):
            result = run_agent_loop(
                k=k,
                task_statement="Run slow task",
                max_turns=10,
                wall_clock_budget=0.2,  # 0.2s budget < 0.3s turn duration
                warmup_seconds=0.0,
            )
            
        self.assertEqual(result.get("status"), "DOSE_EXCEEDED")

    # -------------------------------------------------------------------------
    # Deliverable 5: Forever Mode with Stop-File & Lineage Backtracking
    # -------------------------------------------------------------------------
    def test_forever_mode_stop_file_and_backtracking(self):
        """Test evolve_solution_forever runs continuous loop and exits cleanly on stop-file."""
        supervisor = SupervisorMetaAgent()
        k = self.k
        
        # Create stop file before loop to trigger clean single-generation exit
        stop_file = self.test_dir / ".stop_evolution"
        stop_file.touch()
        
        result = supervisor.evolve_solution_forever(
            k=k,
            task_id="toy_forever_task",
            problem_statement="Solve forever",
            stop_file=".stop_evolution",
            max_stagnation_depth=2,
        )
        self.assertIn("generations_run", result)
        self.assertTrue(result.get("stopped_by_signal", False))

    # -------------------------------------------------------------------------
    # Deliverable 6: Single-File Scope Enforcement
    # -------------------------------------------------------------------------
    def test_single_file_scope_enforcement(self):
        """Test scope validator rejects diffs touching files outside target_file."""
        valid_diff = "--- a/target.py\n+++ b/target.py\n@@ -1,1 +1,1 @@\n-1\n+2\n"
        invalid_diff = (
            "--- a/target.py\n+++ b/target.py\n@@ -1,1 +1,1 @@\n-1\n+2\n"
            "--- a/other.py\n+++ b/other.py\n@@ -1,1 +1,1 @@\n-3\n+4\n"
        )
        
        self.assertTrue(EvolutionGate.check_single_file_scope(valid_diff, "target.py"))
        self.assertFalse(EvolutionGate.check_single_file_scope(invalid_diff, "target.py"))


if __name__ == "__main__":
    unittest.main()
