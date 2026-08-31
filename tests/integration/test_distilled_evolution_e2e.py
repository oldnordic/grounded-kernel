import unittest
import tempfile
import subprocess
from pathlib import Path
from grounded_kernel.evolution.fitness import AutoresearchContract
from grounded_kernel.evolution.supervisor import DarwinianSelectionPolicy
from grounded_kernel.evolution.learning_log import ParetoTracker, CandidateEvaluation
from grounded_kernel.evolution.mutator import HyperloomHardwareCritic

class TestDistilledEvolutionE2E(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmpdir.name)

        # Initialize git
        subprocess.run(["git", "init"], cwd=self.workspace, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "GKH Test"], cwd=self.workspace, check=True)
        subprocess.run(["git", "config", "user.email", "test@gkh.org"], cwd=self.workspace, check=True)

        self.target_file = self.workspace / "gemv_kernel.cpp"
        self.target_file.write_text("// baseline GEMV\nfloat gemv() { return 10.0; }\n", encoding="utf-8")

        self.bench_file = self.workspace / "bench.sh"
        self.bench_file.write_text("python3 -c 'print(\"LATENCY: 100.0\")'\n", encoding="utf-8")
        self.bench_file.chmod(0o755)

        subprocess.run(["git", "add", "."], cwd=self.workspace, check=True)
        subprocess.run(["git", "commit", "-m", "initial commit"], cwd=self.workspace, check=True)

        self.contract = AutoresearchContract(
            workspace=str(self.workspace),
            verify_cmd="bash bench.sh",
            tsv_path=str(self.workspace / "results.tsv")
        )
        self.policy = DarwinianSelectionPolicy(
            workspace=str(self.workspace),
            targets=["gemv_kernel.cpp"],
            baseline_metric=100.0,
            direction="lower"  # lower latency is better
        )
        self.pareto = ParetoTracker()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_multi_generation_evolution_campaign(self):
        # Gen 1: Critic catches illegal CDNA intrinsic before compiling
        gen1_code = "__builtin_amdgcn_mfma_f32_16x16x16f16(...);"
        critic_ok, critic_reason = HyperloomHardwareCritic.evaluate_critic(gen1_code, target_arch="rdna3")
        self.assertFalse(critic_ok)
        self.assertIn("CDNA MFMA", critic_reason)

        # Gen 2: Candidate regresses (latency: 120.0 > 100.0) -> Discarded & Rolled back
        self.target_file.write_text("// slow GEMV\nfloat gemv() { return 8.0; }\n", encoding="utf-8")
        gen2_decision = self.policy.evaluate_candidate(
            target="gemv_kernel.cpp",
            metric=120.0,
            gate_passed=True
        )
        self.assertEqual(gen2_decision["status"], "DISCARD")
        self.contract.log_result(
            iteration=2,
            target="gemv_kernel.cpp",
            diff_sha="sha2",
            metric=120.0,
            status="DISCARD",
            verdict="FAIL"
        )
        # Worktree cleanly restored to baseline
        self.assertIn("baseline GEMV", self.target_file.read_text(encoding="utf-8"))

        # Gen 3: Candidate wins with Wave32 WMMA (latency: 55.0 < 100.0) -> Kept & Champion updated
        self.target_file.write_text("// fast WMMA Wave32 GEMV\nfloat gemv() { return 55.0; }\n", encoding="utf-8")
        gen3_decision = self.policy.evaluate_candidate(
            target="gemv_kernel.cpp",
            metric=55.0,
            gate_passed=True
        )
        self.assertEqual(gen3_decision["status"], "KEEP")
        self.assertEqual(self.policy.champion_metric, 55.0)
        self.contract.log_result(
            iteration=3,
            target="gemv_kernel.cpp",
            diff_sha="sha3",
            metric=55.0,
            status="KEEP",
            verdict="PASS"
        )

        # Pareto tracking
        self.pareto.add_candidate(CandidateEvaluation("c_base", speedup=1.0, memory_mb=50.0))
        self.pareto.add_candidate(CandidateEvaluation("c_gen3", speedup=1.81, memory_mb=45.0))
        frontier = self.pareto.get_pareto_frontier()
        self.assertEqual(len(frontier), 1)
        self.assertEqual(frontier[0].candidate_id, "c_gen3")

        # Verify results.tsv ledger
        tsv = Path(self.workspace / "results.tsv")
        self.assertTrue(tsv.exists())
        lines = tsv.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 3)  # header + 2 iterations
        self.assertIn("DISCARD", lines[1])
        self.assertIn("KEEP", lines[2])

if __name__ == "__main__":
    unittest.main()
