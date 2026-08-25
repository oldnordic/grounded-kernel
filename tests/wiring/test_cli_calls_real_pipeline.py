"""Wiring test: Proves CLI entry point 'gkh pipeline' reaches pipeline.py."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.cli import main


class TestCliCallsRealPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)

        # Create gate script that fails
        self.gate_script = self.root / "gate.sh"
        self.gate_script.write_text("#!/bin/bash\nexit 1\n", encoding="utf-8")
        self.gate_script.chmod(0o755)

        self.spec_file = self.root / "spec.md"
        self.spec_file.write_text("# Spec\n`./gate.sh`\n", encoding="utf-8")

        self.target_file = self.root / "target.py"
        self.target_file.write_text("x = 1\n", encoding="utf-8")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_cli_pipeline_invocation_writes_manifest(self):
        """Invoking gkh pipeline produces real handoff_manifest.json on disk."""
        cmd = [
            sys.executable,
            "-m",
            "grounded_kernel.cli",
            "pipeline",
            "--spec",
            str(self.spec_file),
            "--verify-cmd",
            str(self.gate_script),
            "--targets",
            "target.py",
            "--max-iterations",
            "1",
            "--mock",
            "--force",
        ]

        proc = subprocess.run(
            cmd,
            cwd=str(self.root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )

        manifest_file = self.root / "handoff_manifest.json"
        self.assertTrue(manifest_file.exists(), f"CLI failed to write handoff_manifest.json:\nStdout: {proc.stdout}\nStderr: {proc.stderr}")

        data = json.loads(manifest_file.read_text(encoding="utf-8"))
        self.assertEqual(data["verify_cmd"], str(self.gate_script))
        self.assertIsNotNone(data["fail_first_receipt"])
        self.assertIn("FAIL-FIRST VERIFICATION RECEIPT", data["fail_first_receipt"])


if __name__ == "__main__":
    unittest.main()
