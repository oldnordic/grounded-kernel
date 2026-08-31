import unittest
import tempfile
import subprocess
from pathlib import Path
from grounded_kernel.evolution.supervisor import DarwinianSelectionPolicy

class TestDarwinianSelection(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmpdir.name)

        # Initialize git repo in temporary workspace
        subprocess.run(["git", "init"], cwd=self.workspace, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "GKH Test"], cwd=self.workspace, check=True)
        subprocess.run(["git", "config", "user.email", "test@gkh.org"], cwd=self.workspace, check=True)

        self.target_file = self.workspace / "target.py"
        self.target_file.write_text("x = 10\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.workspace, check=True)
        subprocess.run(["git", "commit", "-m", "initial"], cwd=self.workspace, check=True)

        self.policy = DarwinianSelectionPolicy(
            workspace=str(self.workspace),
            targets=["target.py", "secondary.py"],
            max_stagnation_per_target=2,
            baseline_metric=10.0,
            direction="higher"
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_instant_rollback_on_failure(self):
        # Mutate target with broken code
        self.target_file.write_text("x = 5 (broken syntax\n", encoding="utf-8")
        
        # Policy evaluates failed candidate and rolls back
        decision = self.policy.evaluate_candidate(
            target="target.py",
            metric=None,
            gate_passed=False
        )
        self.assertEqual(decision["status"], "DISCARD")
        self.assertEqual(self.target_file.read_text(encoding="utf-8"), "x = 10\n")

    def test_keep_on_improvement(self):
        self.target_file.write_text("x = 20\n", encoding="utf-8")
        decision = self.policy.evaluate_candidate(
            target="target.py",
            metric=20.0,
            gate_passed=True
        )
        self.assertEqual(decision["status"], "KEEP")
        self.assertEqual(self.policy.champion_metric, 20.0)

    def test_stagnation_rotation(self):
        # 2 consecutive failures triggers stagnation rotation
        self.policy.evaluate_candidate(target="target.py", metric=5.0, gate_passed=False)
        decision2 = self.policy.evaluate_candidate(target="target.py", metric=5.0, gate_passed=False)
        self.assertTrue(decision2.get("stagnation_rotated"))
        self.assertEqual(self.policy.active_target, "secondary.py")

if __name__ == "__main__":
    unittest.main()
