"""Unit tests for GKH Evolutionary Self-Refining Architecture."""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, LearningLogView
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge


class TestEvolution(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_evo.db"
        self.fts_path = Path(self.tmp_dir.name) / "test_fts.db"
        self.evo_log = EvolutionaryLog(self.db_path)
        self.log_store = LogStore(self.fts_path)
        self.novelty = NoveltyJudge(stagnation_threshold=0.90)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_organism_fitness(self):
        org = EpisodeOrganism(reproduction_passed=True, patch_diff="--- a\n+++ b\n")
        fitness = org.compute_fitness(tests_passed=1, total_tests=1)
        # 0.3 (repro) + 0.3 (patch) + 0.4 (1/1 tests) = 1.0
        self.assertEqual(fitness, 1.0)

        org2 = EpisodeOrganism(reproduction_passed=False, patch_diff="")
        fitness2 = org2.compute_fitness(tests_passed=0, total_tests=1)
        self.assertEqual(fitness2, 0.0)

    def test_lineage_and_view(self):
        # Insert generation 1
        org1 = EpisodeOrganism(
            task_id="test-task-1",
            iteration=1,
            reproduction_code="print('repro')",
            reproduction_passed=True,
            target_files=["sympy/core/sym.py"],
            fitness=0.3,
            status="failed",
            reflection="Tried modifying core, but wrong module.",
        )
        self.evo_log.add_organism(org1)

        # Insert generation 2 as child of org1
        org2 = EpisodeOrganism(
            parent_id=org1.id,
            task_id="test-task-1",
            iteration=2,
            target_files=["sympy/matrices/common.py"],
            fitness=0.7,
            status="failed",
            reflection="Correct file, but shape mismatch.",
        )
        self.evo_log.add_organism(org2)

        # Verify lineage
        lineage = self.evo_log.get_lineage(org2.id)
        self.assertEqual(len(lineage), 2)
        self.assertEqual(lineage[0].id, org2.id)
        self.assertEqual(lineage[1].id, org1.id)

        # Verify LearningLogView
        view = LearningLogView(self.evo_log)
        rendered = view.render_context("test-task-1")
        self.assertIn("PROVEN REPRODUCTION SCRIPT", rendered)
        self.assertIn("sympy/core/sym.py", rendered)
        self.assertIn("ANTI-PATTERNS", rendered)

    def test_novelty_judge(self):
        diff_a = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-x = 1\n+x = 2"
        diff_b = "--- a/file.py\n+++ b/file.py\n@@ -1 +1 @@\n-x = 1\n+x = 2"
        diff_c = "--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-y = 10\n+y = 20"

        stagnant, sim, match = self.novelty.is_stagnant(diff_b, [diff_a])
        self.assertTrue(stagnant)
        self.assertGreaterEqual(sim, 0.95)

        stagnant2, sim2, _ = self.novelty.is_stagnant(diff_c, [diff_a])
        self.assertFalse(stagnant2)

    def test_novelty_judge_threshold_boundary(self):
        # Base diff and two variants: one ~88% similar (below the 0.90
        # threshold, should NOT be flagged stagnant), one ~93% similar
        # (above threshold, should be flagged).
        base = (
            "--- a/sympy/matrices/common.py\n+++ b/sympy/matrices/common.py\n"
            "@@ -360,7 +360,7 @@ class MatrixCommon:\n"
            "     def hstack(cls, *args):\n"
            "         if len(args) == 0:\n"
            "             return cls._new()\n"
            "-        kls = type(args[0])\n"
            "+        kls_new = type(args[0])\n"
            "         return reduce(kls_new.row_join, args)"
        )
        above_threshold = base + ("\n# padding line " * 3)  # ~0.927 ratio, ABOVE 0.90 -> stagnant
        below_threshold = base + ("\n# padding line " * 5)  # ~0.883 ratio, BELOW 0.90 -> not stagnant

        stagnant_hi, sim_hi, _ = self.novelty.is_stagnant(above_threshold, [base])
        self.assertTrue(stagnant_hi, f"expected stagnant at sim={sim_hi}")
        self.assertGreaterEqual(sim_hi, 0.90)

        stagnant_lo, sim_lo, _ = self.novelty.is_stagnant(below_threshold, [base])
        self.assertFalse(stagnant_lo, f"expected NOT stagnant at sim={sim_lo}")
        self.assertLess(sim_lo, 0.90)
        self.assertGreaterEqual(sim_lo, 0.80)  # confirms it's genuinely in the near-duplicate band, not trivially different

    def test_learning_log_view_lineage_scoping(self):
        # Two independent lineages for the same task. Lineage B's only
        # organism has higher fitness than lineage A's, but render_context
        # scoped to lineage A's current_parent_id must not pull in B's data.
        a_root = EpisodeOrganism(
            task_id="scoped-task", iteration=1, target_files=["a_file.py"],
            fitness=0.3, status="failed",
        )
        self.evo_log.add_organism(a_root)

        b_root = EpisodeOrganism(
            task_id="scoped-task", iteration=1, target_files=["b_file.py"],
            fitness=0.9, status="failed",
        )
        self.evo_log.add_organism(b_root)

        view = LearningLogView(self.evo_log)
        rendered = view.render_context("scoped-task", current_parent_id=a_root.id)
        self.assertIn("a_file.py", rendered)
        self.assertNotIn("b_file.py", rendered)

    def test_log_store_fts(self):
        self.log_store.insert_trace(
            session_id="s1",
            task_id="task-sympy-1",
            turn=1,
            command="uv run --python 3.9 python repro.py",
            stdout_sample="Matrix dimension mismatch: expected (0, 0), got (1, 1)",
            diff_sample="--- a/common.py\n+++ b/common.py",
        )

        results = self.log_store.search_traces("dimension mismatch", limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["task_id"], "task-sympy-1")
        self.assertIn("uv run", results[0]["command"])


if __name__ == "__main__":
    unittest.main()
