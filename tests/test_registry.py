"""Tests for GKH Repository Registry (P3).

Covers:
- ~/.gkh/registry.json CRUD operations
- Error handling with helpful listing for unknown repositories
- Pipeline multi-repo dispatch (--repo <name>)
- CWD Correctness Invariant: Subprocesses and receipts must execute in target repo directory
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.registry import RepoRegistry, format_registry_report
from grounded_kernel.pipeline import run_gkh_pipeline


class TestRepoRegistry(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)

        self.reg_file = self.root / "registry.json"
        self.registry = RepoRegistry(registry_file=self.reg_file)

        # Create two fixture repositories
        # Repo Alpha: Gate checks for 'x = 100'
        self.repo_alpha = self.root / "repo_alpha"
        self.repo_alpha.mkdir()
        (self.repo_alpha / "spec.md").write_text("# Spec Alpha\n`sh gate.sh`\n", encoding="utf-8")
        gate_alpha = self.repo_alpha / "gate.sh"
        gate_alpha.write_text("#!/bin/sh\ngrep -q 'x = 100' target.py\n", encoding="utf-8")
        gate_alpha.chmod(0o755)
        (self.repo_alpha / "target.py").write_text("x = 0  # Initial failing\n", encoding="utf-8")

        # Repo Beta: Gate checks for 'y = 200'
        self.repo_beta = self.root / "repo_beta"
        self.repo_beta.mkdir()
        (self.repo_beta / "spec.md").write_text("# Spec Beta\n`sh gate.sh`\n", encoding="utf-8")
        gate_beta = self.repo_beta / "gate.sh"
        gate_beta.write_text("#!/bin/sh\ngrep -q 'y = 200' target.py\n", encoding="utf-8")
        gate_beta.chmod(0o755)
        (self.repo_beta / "target.py").write_text("y = 0  # Initial failing\n", encoding="utf-8")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_registry_crud_operations(self):
        # 1. Add
        entry = self.registry.add("alpha", self.repo_alpha, verify_cmd="sh gate.sh")
        self.assertEqual(entry["name"], "alpha")
        self.assertEqual(entry["path"], str(self.repo_alpha.resolve()))

        # 2. Get
        got = self.registry.get("alpha")
        self.assertEqual(got["path"], str(self.repo_alpha.resolve()))

        # 3. List
        all_repos = self.registry.list_all()
        self.assertIn("alpha", all_repos)

        # 4. Unknown repo raises KeyError listing registered repos
        with self.assertRaises(KeyError) as ctx:
            self.registry.get("gamma")
        self.assertIn("alpha", str(ctx.exception))

        # 5. Remove
        removed = self.registry.remove("alpha")
        self.assertTrue(removed)
        self.assertNotIn("alpha", self.registry.list_all())

    def test_multi_repo_cwd_isolation(self):
        """CWD CORRECTNESS INVARIANT: Pipeline execution against registered repos must isolate cwd."""
        self.registry.add("alpha", self.repo_alpha, verify_cmd="sh gate.sh")
        self.registry.add("beta", self.repo_beta, verify_cmd="sh gate.sh")

        # Hook mock mutator to apply the fix for each repository
        import grounded_kernel.pipeline as gp
        orig_run_mutator = gp.run_mutator_phase
        def mock_mutator_hook(manifest, *args, **kwargs):
            if "repo_alpha" in manifest.cwd:
                (self.repo_alpha / "target.py").write_text("x = 100\n", encoding="utf-8")
            elif "repo_beta" in manifest.cwd:
                (self.repo_beta / "target.py").write_text("y = 200\n", encoding="utf-8")
            return orig_run_mutator(manifest, *args, **kwargs)

        gp.run_mutator_phase = mock_mutator_hook
        try:
            # 1. Run against Repo Alpha
            alpha_info = self.registry.get("alpha")
            manifest_alpha = run_gkh_pipeline(
                spec_path=str(self.repo_alpha / "spec.md"),
                verify_cmd=alpha_info["verify_cmd"],
                targets=["target.py"],
                task_id="task_alpha",
                cwd=alpha_info["path"],
                skip_mutations_for_mock=True,
            )

            # 2. Run against Repo Beta
            beta_info = self.registry.get("beta")
            manifest_beta = run_gkh_pipeline(
                spec_path=str(self.repo_beta / "spec.md"),
                verify_cmd=beta_info["verify_cmd"],
                targets=["target.py"],
                task_id="task_beta",
                cwd=beta_info["path"],
                skip_mutations_for_mock=True,
            )
        finally:
            gp.run_mutator_phase = orig_run_mutator

        # Assert Alpha status and receipts landed strictly in repo_alpha
        self.assertEqual(manifest_alpha.status, "DONE")
        receipt_alpha = Path(manifest_alpha.receipt_path)
        manifest_alpha_path = self.repo_alpha / "handoff_manifest.json"
        self.assertEqual(receipt_alpha.parent, self.repo_alpha)
        self.assertTrue(receipt_alpha.exists())
        self.assertTrue(manifest_alpha_path.exists())

        # Assert Beta status and receipts landed strictly in repo_beta
        self.assertEqual(manifest_beta.status, "DONE")
        receipt_beta = Path(manifest_beta.receipt_path)
        manifest_beta_path = self.repo_beta / "handoff_manifest.json"
        self.assertEqual(receipt_beta.parent, self.repo_beta)
        self.assertTrue(receipt_beta.exists())
        self.assertTrue(manifest_beta_path.exists())


if __name__ == "__main__":
    unittest.main()
