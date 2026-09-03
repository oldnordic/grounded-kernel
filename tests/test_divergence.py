"""Unit and integration tests for kernel numeric divergence gate."""

import os
import struct
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.evolution.divergence import (
    DivergenceMetrics,
    compute_vector_diff,
    evaluate_numeric_divergence,
    is_kernel_path,
    is_model_supported_by_memoria,
    read_pths_sidecar,
    run_divergence_check_workflow,
    touches_kernel_files,
    DEFAULT_KERNEL_PATTERNS,
)
from grounded_kernel.evolution.fitness import MultiObjectiveFitness
from grounded_kernel.pipeline import HandoffManifest
from grounded_kernel.qa import run_qa_phase, QAVerdict


class TestDivergenceGate(unittest.TestCase):
    def test_is_kernel_path(self):
        self.assertTrue(is_kernel_path("src/hip_kernels/flash_attn_ext.cpp"))
        self.assertTrue(is_kernel_path("src/backend/kernel.cu"))
        self.assertTrue(is_kernel_path("kernel.hip"))
        self.assertTrue(is_kernel_path("include/kernel.cuh"))
        self.assertFalse(is_kernel_path("src/lib.rs"))
        self.assertFalse(is_kernel_path("src/compute/attn_norm.rs"))
        self.assertFalse(is_kernel_path("README.md"))

        # Custom patterns
        custom = ["*.metal", "gpu/*"]
        self.assertTrue(is_kernel_path("shaders/op.metal", custom))
        self.assertTrue(is_kernel_path("gpu/ops.c", custom))
        self.assertFalse(is_kernel_path("src/hip_kernels/kernel.cpp", custom))

    def test_touches_kernel_files(self):
        # By targets
        self.assertTrue(touches_kernel_files(targets=["src/main.rs", "src/hip_kernels/flash_attn.cpp"]))
        self.assertFalse(touches_kernel_files(targets=["src/main.rs", "Cargo.toml"]))

        # By diff
        diff_kernel = """diff --git a/src/hip_kernels/flash_attn.cpp b/src/hip_kernels/flash_attn.cpp
--- a/src/hip_kernels/flash_attn.cpp
+++ b/src/hip_kernels/flash_attn.cpp
@@ -10,3 +10,3 @@
"""
        self.assertTrue(touches_kernel_files(diff=diff_kernel))

        diff_non_kernel = """diff --git a/src/lib.rs b/src/lib.rs
--- a/src/lib.rs
+++ b/src/lib.rs
@@ -1,2 +1,2 @@
"""
        self.assertFalse(touches_kernel_files(diff=diff_non_kernel))

    def test_read_pths_sidecar(self):
        with tempfile.NamedTemporaryFile(suffix=".states.bin", delete=False) as tf:
            path = tf.name

        try:
            # Construct a valid PTHS binary:
            # magic: b"PTHS", n_embd: 4 (uint32 LE)
            # Step 1: flag=1 (has_h32), 4 floats: [1.0, 2.0, 3.0, 4.0]
            # Step 2: flag=3 (has_h32 and has_h16), 4 floats: [5.0, 6.0, 7.0, 8.0], 4 floats skipped
            # Step 3: flag=0 (no vecs)
            n_embd = 4
            with open(path, "wb") as f:
                f.write(b"PTHS")
                f.write(struct.pack("<I", n_embd))

                # Step 1
                f.write(bytes([1]))
                f.write(struct.pack("<4f", 1.0, 2.0, 3.0, 4.0))

                # Step 2
                f.write(bytes([3]))
                f.write(struct.pack("<4f", 5.0, 6.0, 7.0, 8.0))
                f.write(struct.pack("<4f", 0.1, 0.2, 0.3, 0.4))  # h16 dummy to skip

                # Step 3
                f.write(bytes([0]))

            parsed_n_embd, vecs = read_pths_sidecar(path)
            self.assertEqual(parsed_n_embd, 4)
            self.assertEqual(len(vecs), 3)
            self.assertEqual(vecs[0], [1.0, 2.0, 3.0, 4.0])
            self.assertEqual(vecs[1], [5.0, 6.0, 7.0, 8.0])
            self.assertEqual(vecs[2], [])
        finally:
            if os.path.exists(path):
                os.unlink(path)

    def test_compute_vector_diff_metrics(self):
        # Identical vectors
        vecs_a = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
        vecs_b = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
        metrics = compute_vector_diff(vecs_a, vecs_b)
        self.assertAlmostEqual(metrics.max_abs_diff, 0.0)
        self.assertAlmostEqual(metrics.mean_abs_diff, 0.0)
        self.assertAlmostEqual(metrics.mean_cosine_similarity, 1.0)
        self.assertEqual(metrics.tokens_compared, 2)

        # Divergent vectors
        vecs_div = [[1.0, 2.0, 3.5], [4.0, 5.0, 6.0]]  # diff 0.5 at step 0 pos 2
        metrics_div = compute_vector_diff(vecs_a, vecs_div)
        self.assertAlmostEqual(metrics_div.max_abs_diff, 0.5)
        self.assertGreater(metrics_div.mean_abs_diff, 0.0)
        self.assertLess(metrics_div.mean_cosine_similarity, 1.0)

    def test_evaluate_numeric_divergence(self):
        with tempfile.NamedTemporaryFile(suffix=".states.bin", delete=False) as tf1:
            base_p = tf1.name
        with tempfile.NamedTemporaryFile(suffix=".states.bin", delete=False) as tf2:
            cand_p = tf2.name

        try:
            # Baseline
            with open(base_p, "wb") as f:
                f.write(b"PTHS")
                f.write(struct.pack("<I", 2))
                f.write(bytes([1]))
                f.write(struct.pack("<2f", 1.0, 0.0))

            # Candidate identical
            with open(cand_p, "wb") as f:
                f.write(b"PTHS")
                f.write(struct.pack("<I", 2))
                f.write(bytes([1]))
                f.write(struct.pack("<2f", 1.0, 0.0))

            passed, metrics, reason = evaluate_numeric_divergence(
                base_p, cand_p, max_abs_threshold=0.05, min_cosine_threshold=0.99
            )
            self.assertTrue(passed)
            self.assertIn("PASSED numeric divergence gate", reason)
            self.assertAlmostEqual(metrics.max_abs_diff, 0.0)

            # Candidate heavily divergent
            with open(cand_p, "wb") as f:
                f.write(b"PTHS")
                f.write(struct.pack("<I", 2))
                f.write(bytes([1]))
                f.write(struct.pack("<2f", 0.0, 1.0))

            passed, metrics, reason = evaluate_numeric_divergence(
                base_p, cand_p, max_abs_threshold=0.05, min_cosine_threshold=0.99
            )
            self.assertFalse(passed)
            self.assertIn("FAILED numeric divergence gate", reason)
            self.assertGreater(metrics.max_abs_diff, 0.5)
            self.assertLess(metrics.mean_cosine_similarity, 0.5)
        finally:
            if os.path.exists(base_p):
                os.unlink(base_p)
            if os.path.exists(cand_p):
                os.unlink(cand_p)

    def test_is_model_supported_by_memoria(self):
        self.assertTrue(is_model_supported_by_memoria("models/qwen2.5-0.5b-instruct-q4_0.gguf"))
        self.assertTrue(is_model_supported_by_memoria("/path/to/qwen2.5-7b.gguf"))
        self.assertFalse(is_model_supported_by_memoria("models/llama-3-8b.gguf"))
        self.assertFalse(is_model_supported_by_memoria("model.safetensors"))
        self.assertFalse(is_model_supported_by_memoria(None))

    def test_run_divergence_check_workflow_non_kernel(self):
        res = run_divergence_check_workflow(
            workspace="/tmp",
            targets=["src/lib.rs"],
        )
        self.assertTrue(res.passed)
        self.assertEqual(res.coverage_status, "SKIPPED_NON_KERNEL")

    def test_run_divergence_check_workflow_unsupported_model(self):
        res = run_divergence_check_workflow(
            workspace="/tmp",
            targets=["src/hip_kernels/kernel.cpp"],
            model_path="/models/llama3-8b.gguf",
        )
        self.assertTrue(res.passed)
        self.assertEqual(res.coverage_status, "NOT_INDEPENDENTLY_VERIFIED")
        self.assertIn("outside Memoria support matrix", res.reason)

    def test_multi_objective_fitness_divergence_passed(self):
        # When divergence_passed is False, fitness is zeroed out by anti-cheat floor
        fit = MultiObjectiveFitness.evaluate(
            tasks_passed=5,
            total_tasks=5,
            banned_patterns_found=0,
            tests_passed=True,
            candidate_tokens=100,
            baseline_tokens=100,
            divergence_passed=False,
        )
        self.assertEqual(fit.composite, 0.0)
        self.assertFalse(fit.anti_cheat_passed)
        self.assertIn("divergence_passed=False", fit.notes)

        # When divergence_passed is True
        fit_ok = MultiObjectiveFitness.evaluate(
            tasks_passed=5,
            total_tasks=5,
            banned_patterns_found=0,
            tests_passed=True,
            candidate_tokens=100,
            baseline_tokens=100,
            divergence_passed=True,
        )
        self.assertGreater(fit_ok.composite, 0.0)
        self.assertTrue(fit_ok.anti_cheat_passed)

    def test_qa_phase_non_kernel_skips_divergence(self):
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            # Create results.tsv and fake verify
            (cwd / "results.tsv").write_text("commit\tscore\tstatus\tdelta\tdesc\nabc\t1.0\tkeep\t0\ttest\n")
            (cwd / "src").mkdir()
            (cwd / "src" / "lib.rs").write_text("// Clean rust file\npub fn hello() {}\n")

            manifest = HandoffManifest(
                task_id="qa_test_non_kernel",
                spec_path="spec.md",
                verify_cmd="true",
                targets=["src/lib.rs"],
                cwd=str(cwd),
                git_head="abc1234",
            )
            qa_res = run_qa_phase(manifest)
            self.assertEqual(qa_res.verdict, QAVerdict.PASS)
            self.assertEqual(qa_res.divergence_status, "SKIPPED_NON_KERNEL")

    def test_supervisor_evolution_loop_non_kernel_candidate(self):
        """Confirm supervisor generation loop skips divergence check for non-kernel candidate
        and produces identical fitness evaluation without gate intervention."""
        from unittest.mock import MagicMock, patch
        from grounded_kernel.evolution.learning_log import EvolutionaryLog
        from grounded_kernel.evolution.log_store import LogStore
        from grounded_kernel.evolution.novelty import NoveltyJudge
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            evo_log = EvolutionaryLog(tmp_path / "evo.db")
            log_store = LogStore(tmp_path / "fts.db")
            novelty = NoveltyJudge()
            supervisor = SupervisorMetaAgent(evo_log, log_store, novelty)

            kernel = MagicMock()
            kernel._cwd = str(tmp_path)
            kernel.verbs = {"patch": "...", "exec": "..."}

            # Worker modifies pure python / rust non-kernel file
            worker_result = {
                "status": "max_turns_exhausted",
                "messages": [
                    {
                        "role": "assistant",
                        "content": "```python\nk.patch('src/utils.py', target='x', replacement='y')\n```",
                    }
                ],
                "receipts": [],
                "usage": {"total_tokens": 10},
            }

            non_kernel_diff = """diff --git a/src/utils.py b/src/utils.py
--- a/src/utils.py
+++ b/src/utils.py
@@ -1,2 +1,2 @@
-def foo(): pass
+def foo(): return 42
"""
            with patch("grounded_kernel.evolution.supervisor.run_agent_loop", return_value=worker_result), \
                 patch("grounded_kernel.evolution.supervisor.git_diff_including_untracked", return_value=non_kernel_diff), \
                 patch("grounded_kernel.evolution.supervisor.run_command") as mock_run_cmd, \
                 patch("grounded_kernel.evolution.supervisor.run_divergence_check_workflow") as mock_div:

                mock_receipt = MagicMock()
                mock_receipt.returncode = 0
                mock_receipt.stderr = ""
                mock_run_cmd.return_value = mock_receipt

                res = supervisor.evolve_solution(
                    k=kernel,
                    task_id="t-non-kernel-candidate",
                    problem_statement="fix utils",
                    max_generations=1,
                    turns_per_generation=2,
                    verify_fn=lambda: (True, 1, 1, "FITNESS=0.85"),
                )

                # Supervisor must recognize candidate as non-kernel and skip divergence workflow entirely
                self.assertEqual(res["status"], "RESOLVED")
                self.assertTrue(res["resolved"])
                self.assertEqual(res["best_fitness"], 0.85)
                mock_div.assert_not_called()



if __name__ == "__main__":
    unittest.main()

