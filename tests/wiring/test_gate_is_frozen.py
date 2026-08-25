"""Wiring test: Proves that candidates attempting to modify gate files are rejected."""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.pipeline import HandoffManifest, run_mutator_phase


class TestGateIsFrozen(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)

        self.gate_file = self.root / "gate.sh"
        self.gate_file.write_text("#!/bin/bash\nexit 1\n", encoding="utf-8")
        self.gate_file.chmod(0o755)

        self.spec_file = self.root / "spec.md"
        self.spec_file.write_text("# Spec\n`./gate.sh`\n", encoding="utf-8")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_mutator_refuses_gate_modification_target(self):
        """Mutator phase strictly rejects when target file touches the gate."""
        manifest = HandoffManifest(
            task_id="cheat_attempt_task",
            spec_path="spec.md",
            verify_cmd=str(self.gate_file),
            targets=[str(self.gate_file)],  # Adversarial target: directly attempting to edit the gate
            fail_first_receipt="--- FAIL-FIRST RECEIPT ---\nExit code: 1\n",
            cwd=str(self.root),
        )

        with self.assertRaises(ValueError) as ctx:
            run_mutator_phase(manifest)

        self.assertIn("touches the frozen verification gate", str(ctx.exception))
        self.assertIn("strictly forbidden", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
