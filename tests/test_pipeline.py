"""Tests for GKH Pipeline Spine (P1).

Covers:
- HandoffManifest serialization / deserialization
- Phase episode context resets
- Mandatory fail-first requirement: investigator MUST watch the gate fail before mutations
- End-to-end synthetic task execution producing manifest, fail-first receipt, mutations, and QA receipt
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.pipeline import (
    HandoffManifest,
    run_director_phase,
    run_investigator_phase,
    run_mutator_phase,
    run_gkh_pipeline,
)
from grounded_kernel.qa import QAVerdict


class TestPipelineSpine(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        os.system(f"cd {self.root} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'")
        (self.root / "README.md").write_text("# Test Repo\n", encoding="utf-8")
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Initial commit'")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_manifest_serialization(self):
        manifest = HandoffManifest(
            task_id="task_1",
            spec_path="spec.md",
            verify_cmd="cargo test",
            targets=["src/lib.rs"],
            cwd=str(self.root),
        )
        json_data = manifest.to_json()
        restored = HandoffManifest.from_json(json_data)
        self.assertEqual(restored.task_id, "task_1")
        self.assertEqual(restored.targets, ["src/lib.rs"])

    def test_investigator_rejects_already_passing_gate(self):
        """MANDATORY: Gate must be watched failing before work starts. If it passes initially, raise ValueError! (bug-hunt mode — feature/port allow green TDD starts per the track-types design)"""
        passing_cmd = "python3 -c 'import sys; sys.exit(0)'"
        manifest = HandoffManifest(
            task_id="premature_pass",
            spec_path="spec.md",
            verify_cmd=passing_cmd,
            targets=["dummy.py"],
            cwd=str(self.root),
            track_type="bug-hunt",
        )
        with self.assertRaises(ValueError) as ctx:
            run_investigator_phase(manifest, auto_scaffold=False)
        self.assertIn("Gate must be watched failing before work starts", str(ctx.exception))

    def test_investigator_records_fail_first_receipt(self):
        """Investigator runs failing verify_cmd and captures stderr/stdout in manifest.fail_first_receipt."""
        failing_cmd = "python3 -c 'import sys; sys.stderr.write(\"FAIL_FIRST_ERROR\\n\"); sys.exit(1)'"
        manifest = HandoffManifest(
            task_id="failing_gate",
            spec_path="spec.md",
            verify_cmd=failing_cmd,
            targets=["dummy.py"],
            cwd=str(self.root),
        )
        updated = run_investigator_phase(manifest, auto_scaffold=False)
        self.assertIsNotNone(updated.fail_first_receipt)
        self.assertIn("FAIL_FIRST_ERROR", updated.fail_first_receipt)

    def test_e2e_synthetic_pipeline_run(self):
        """End-to-end synthetic task: Director -> Investigator -> Mutator -> QA."""
        target = self.root / "toy_calc.py"
        target.write_text("def add(a, b):\n    return a - b  # Bug\n", encoding="utf-8")

        test_file = self.root / "test_toy.py"
        test_file.write_text(
            "import unittest\nfrom toy_calc import add\n\nclass TestToy(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Add failing test'")

        verify_cmd = "python3 -m unittest test_toy"
        spec_file = self.root / "spec.md"
        spec_file.write_text("# Spec\nFix toy_calc.py to correctly add numbers.\n", encoding="utf-8")

        # Mock supervisor evolution to simulate fixing the bug during mutator phase
        def mock_evolve(*args, **kwargs):
            target.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            os.system(f"cd {self.root} && git add . && git commit -q -m 'Fixed bug'")
            return {"generations": 1, "best_fitness": 1.0}

        with patch("grounded_kernel.evolution.supervisor.SupervisorMetaAgent.evolve_solution_forever", side_effect=mock_evolve):
            manifest = run_gkh_pipeline(
                spec_path=str(spec_file),
                verify_cmd=verify_cmd,
                targets=[str(target)],
                cwd=str(self.root),
                max_iterations=1,
                cited_symbols=["add"],
            )

        self.assertEqual(manifest.status, "DONE")
        self.assertEqual(manifest.qa_verdict, "PASS")
        self.assertIsNotNone(manifest.fail_first_receipt)
        self.assertTrue(Path(manifest.receipt_path).exists())
        self.assertTrue((self.root / "handoff_manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
