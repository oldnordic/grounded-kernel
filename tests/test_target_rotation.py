import os
import shutil
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from grounded_kernel.cli import parse_args
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.kernel import Kernel


class TestTargetRotationAndLimits(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp(prefix="gkh_target_rot_test_"))
        os.system(f"cd {self.test_dir} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'")
        (self.test_dir / "file_a.py").write_text("def a(): return 0\n", encoding="utf-8")
        (self.test_dir / "file_b.py").write_text("def b(): return 0\n", encoding="utf-8")
        os.system(f"cd {self.test_dir} && git add . && git commit -q -m 'Initial'")
        self.db_path = self.test_dir / "test.db"
        self.db_path.touch()
        self.atheneum_db = self.test_dir / "atheneum.db"
        self.atheneum_db.touch()
        self.k = Kernel(
            db=self.db_path,
            project="test_proj",
            cwd=str(self.test_dir),
            atheneum_db=self.atheneum_db,
            timeout=5,
            gate_timeout=5,
        )

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_cli_targets_and_limits_arg_parsing(self):
        args = parse_args([
            "evolve",
            "--task", "Optimize HIP kernels",
            "--targets", "src/backend_hip.rs,src/moe_hybrid_pin.rs",
            "--verify-cmd", "bash scripts/fitness_gate.sh",
            "--max-stagnation-per-target", "3",
            "--max-iterations", "12",
        ])
        self.assertEqual(args.targets, ["src/backend_hip.rs", "src/moe_hybrid_pin.rs"])
        self.assertEqual(args.max_stagnation_per_target, 3)
        self.assertEqual(args.max_iterations, 12)

    def test_dynamic_prompt_mandate_custom_verify_cmd(self):
        sup = SupervisorMetaAgent()
        prompt = sup._build_generation_prompt(
            problem_statement="Optimize decode speed",
            generation=1,
            max_generations=5,
            turns_per_gen=8,
            lineage_context="",
            workspace_root=str(self.test_dir),
            verify_cmd="bash scripts/fitness_gate.sh",
            target_file="src/backend_hip.rs",
        )
        self.assertIn("bash scripts/fitness_gate.sh", prompt)
        self.assertIn("src/backend_hip.rs", prompt)
        self.assertNotIn("test_bug.py", prompt)

    def test_multi_target_rotation_and_total_iterations_bound(self):
        sup = SupervisorMetaAgent()
        
        # Verify function that always returns fail (simulating stagnation)
        def failing_verify():
            return False, 0, 1, "FAIL"

        with patch("grounded_kernel.evolution.supervisor.run_agent_loop") as mock_loop:
            mock_loop.return_value = {"status": "max_turns_exhausted", "usage": {"total_tokens": 50}, "messages": []}
            res = sup.evolve_solution_forever(
                k=self.k,
                task_id="test_rot",
                problem_statement="Test stagnation rotation",
                turns_per_generation=1,
                verify_fn=failing_verify,
                target_files=["file_a.py", "file_b.py"],
                max_stagnation_per_target=2,
                max_total_iterations=4,
                tsv_path=self.test_dir / "results.tsv",
            )
        self.assertEqual(res.get("iterations_run"), 4)
        self.assertIn("target_history", res)
        # Should have rotated from file_a.py to file_b.py after 2 stagnant attempts
        self.assertEqual(res["target_history"][:2], ["file_a.py", "file_a.py"])
        self.assertEqual(res["target_history"][2:4], ["file_b.py", "file_b.py"])


if __name__ == "__main__":
    unittest.main()
