"""Tests for GKH Pipeline and QA CLI commands."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.cli import parse_args, main


class TestCLIPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        os.system(f"cd {self.root} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'")
        (self.root / "README.md").write_text("# Test Repo\n", encoding="utf-8")
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Initial commit'")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_parse_args_pipeline(self):
        args = parse_args([
            "pipeline",
            "--spec", "conductor/tracks/p1/spec.md",
            "--targets", "src/lib.rs,src/main.rs",
            "--verify-cmd", "cargo test",
            "--max-iterations", "3",
        ])
        self.assertEqual(args.command, "pipeline")
        self.assertEqual(args.spec, "conductor/tracks/p1/spec.md")
        self.assertEqual(args.targets, ["src/lib.rs", "src/main.rs"])
        self.assertEqual(args.verify_cmd, "cargo test")
        self.assertEqual(args.max_iterations, 3)

    def test_parse_args_qa(self):
        args = parse_args([
            "qa",
            "--verify-cmd", "cargo test",
            "--targets", "src/lib.rs",
            "--spec", "spec.md",
            "--task-id", "test_qa_task",
        ])
        self.assertEqual(args.command, "qa")
        self.assertEqual(args.verify_cmd, "cargo test")
        self.assertEqual(args.targets, ["src/lib.rs"])
        self.assertEqual(args.task_id, "test_qa_task")

    def test_parse_args_qa_with_cited_symbols(self):
        args = parse_args([
            "qa",
            "--verify-cmd", "cargo test",
            "--targets", "src/lib.rs",
            "--cited-symbols", "ValidStruct,real_fn",
        ])
        self.assertEqual(args.cited_symbols, ["ValidStruct", "real_fn"])

    def test_qa_cli_execution_pass(self):
        clean_file = self.root / "clean.rs"
        clean_file.write_text("pub fn test() {}\n", encoding="utf-8")
        subprocess.run(["git", "add", "clean.rs"], cwd=str(self.root), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "kept clean.rs"], cwd=str(self.root), check=True)

        verify_script = self.root / "verify.sh"
        verify_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        verify_script.chmod(0o755)

        with patch("grounded_kernel.cli.Path.cwd", return_value=self.root):
            rc = main([
                "qa",
                "--verify-cmd", str(verify_script),
                "--targets", str(clean_file),
                "--task-id", "clean_run",
                "--receipt", str(self.root / "qa_receipt.md"),
            ])
        self.assertEqual(rc, 0)
        self.assertTrue((self.root / "qa_receipt.md").exists())

    def test_qa_cli_execution_fail_missing_cited_symbol(self):
        clean_file = self.root / "clean.rs"
        clean_file.write_text("pub fn test() {}\n", encoding="utf-8")
        
        verify_script = self.root / "verify.sh"
        verify_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        verify_script.chmod(0o755)

        with patch("grounded_kernel.cli.Path.cwd", return_value=self.root):
            rc = main([
                "qa",
                "--verify-cmd", str(verify_script),
                "--targets", str(clean_file),
                "--cited-symbols", "NonExistentSymbol9999999",
                "--task-id", "missing_sym_run",
                "--receipt", str(self.root / "qa_receipt.md"),
            ])
            self.assertEqual(rc, 1)

    def test_qa_cli_execution_fail(self):
        dirty_file = self.root / "dirty.rs"
        dirty_file.write_text("// TODO: fixme\npub fn test() {}\n", encoding="utf-8")
        
        verify_script = self.root / "verify.sh"
        verify_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        verify_script.chmod(0o755)

        rc = main([
            "qa",
            "--verify-cmd", str(verify_script),
            "--targets", str(dirty_file),
            "--task-id", "dirty_run",
            "--receipt", str(self.root / "qa_receipt.md"),
        ])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
