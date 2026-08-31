import unittest
import tempfile
from pathlib import Path
from grounded_kernel.evolution.fitness import AutoresearchContract, evaluate_candidate_with_contract

class TestAutoresearchContract(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmpdir.name)
        self.tsv_path = self.workspace / "results.tsv"

        # Create sample bench script
        self.bench_script = self.workspace / "bench.sh"
        self.bench_script.write_text("echo 'SCORE: 42.5'; exit 0\n", encoding="utf-8")
        self.bench_script.chmod(0o755)

        self.contract = AutoresearchContract(
            workspace=str(self.workspace),
            verify_cmd="bash bench.sh",
            tsv_path=str(self.tsv_path),
            timeout_seconds=5
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_immutable_gate_enforcement(self):
        # Attempt to tamper with the frozen verify command
        tampered, reason = self.contract.is_gate_tampered(["bench.sh"])
        self.assertTrue(tampered, "Modifying bench.sh must be detected as gate tampering")
        self.assertIn("frozen gate file", reason.lower())

    def test_results_tsv_logging(self):
        self.contract.log_result(
            iteration=1,
            target="src/kernel.cu",
            diff_sha="a1b2c3d4",
            metric=42.5,
            direction="higher",
            status="KEEP",
            verdict="PASS"
        )
        self.assertTrue(self.tsv_path.exists())
        lines = self.tsv_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 2)  # Header + 1 record
        self.assertIn("iteration\ttimestamp\ttarget\tdiff_sha\tmetric\tstatus\tverdict", lines[0])
        self.assertIn("1\t", lines[1])
        self.assertIn("src/kernel.cu\ta1b2c3d4\t42.5\tKEEP\tPASS", lines[1])

if __name__ == "__main__":
    unittest.main()
