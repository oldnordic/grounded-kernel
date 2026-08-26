"""Unit tests for the GKH CLI interface."""

import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.cli import (
    acquire_pid_lock,
    check_llm_health,
    format_status_report,
    main,
    parse_args,
    release_pid_lock,
)


class TestGkhCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gkh_cli_test_")
        self.test_dir = Path(self.tmp.name)
        os.system(
            f"cd {self.test_dir} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'"
        )
        (self.test_dir / "target.py").write_text("def solve():\n    return 1\n", encoding="utf-8")
        os.system(f"cd {self.test_dir} && git add target.py && git commit -q -m 'Initial commit'")
        self.pid_file = self.test_dir / ".gkh.pid"

    def tearDown(self):
        if self.pid_file.exists():
            self.pid_file.unlink()
        self.tmp.cleanup()

    def test_arg_parsing_run(self):
        args = parse_args(["run", "--task", "Fix bug in module", "--target", "src/mod.py", "--wall-clock", "120"])
        self.assertEqual(args.command, "run")
        self.assertEqual(args.task, "Fix bug in module")
        self.assertEqual(args.target, "src/mod.py")
        self.assertEqual(args.wall_clock, 120.0)

    def test_arg_parsing_evolve(self):
        args = parse_args([
            "evolve",
            "--task", "Optimize kernel",
            "--target", "src/kernel.rs",
            "--verify-cmd", "cargo test",
            "--forever",
        ])
        self.assertEqual(args.command, "evolve")
        self.assertEqual(args.task, "Optimize kernel")
        self.assertEqual(args.target, "src/kernel.rs")
        self.assertEqual(args.verify_cmd, "cargo test")
        self.assertTrue(args.forever)

    def test_arg_parsing_status(self):
        args = parse_args(["status"])
        self.assertEqual(args.command, "status")

    def test_status_rendering_with_fixture(self):
        tsv_path = self.test_dir / "results.tsv"
        tsv_path.write_text(
            "commit\tscore\tstatus\tcomplexity_delta\tdescription\n"
            "aaaaaaa\t0.500000\tbase\t+0\tBase v0\n"
            "bbbbbbb\t0.900000\tkeep\t-2\tSimplicity win\n"
            "ccccccc\t0.000000\tdiscard\t+10\tBloat failure\n",
            encoding="utf-8",
        )
        report = format_status_report(cwd=self.test_dir)
        self.assertIn("GKH AUTORESEARCH STATUS", report)
        self.assertIn("bbbbbbb", report)
        self.assertIn("Keep: 1", report)
        self.assertIn("Discard: 1", report)

    def test_pid_lock_and_collision_refusal(self):
        # 1. Acquire lock
        lock_ok = acquire_pid_lock(self.pid_file)
        self.assertTrue(lock_ok)
        self.assertTrue(self.pid_file.exists())

        # 2. Second acquisition without force should fail
        lock_second = acquire_pid_lock(self.pid_file, force=False)
        self.assertFalse(lock_second)

        # 3. Force should succeed
        lock_force = acquire_pid_lock(self.pid_file, force=True)
        self.assertTrue(lock_force)

        # 4. Release
        release_pid_lock(self.pid_file)
        self.assertFalse(self.pid_file.exists())

    def test_endpoint_down_health_check_message(self):
        # Point to closed port
        is_healthy, msg = check_llm_health(base_url="http://127.0.0.1:59999/v1")
        self.assertFalse(is_healthy)
        self.assertIn("llama-server", msg)
        self.assertIn("GKH_LLM_BASE_URL", msg)

    @patch("grounded_kernel.cli.check_llm_health")
    def test_queue_uses_configured_llm_base_url(self, mock_check_health):
        mock_check_health.return_value = (False, "unreachable endpoint")
        with patch.dict(os.environ, {"GKH_LLM_BASE_URL": "http://127.0.0.1:8081/v1"}):
            stderr_buf = io.StringIO()
            with patch("sys.stderr", stderr_buf):
                rc = main(["queue", "--tracks-dir", str(self.test_dir), "--force"])
            self.assertEqual(rc, 1)
            mock_check_health.assert_called_once_with("http://127.0.0.1:8081/v1")
            self.assertIn("http://127.0.0.1:8081/v1", stderr_buf.getvalue())
            self.assertNotIn("http://127.0.0.1:8080", stderr_buf.getvalue())

    @patch("grounded_kernel.cli.check_llm_health")
    def test_pipeline_uses_configured_llm_base_url(self, mock_check_health):
        mock_check_health.return_value = (False, "unreachable endpoint")
        with patch.dict(os.environ, {"GKH_LLM_BASE_URL": "http://127.0.0.1:8081/v1"}):
            stderr_buf = io.StringIO()
            with patch("sys.stderr", stderr_buf), patch("pathlib.Path.cwd", return_value=self.test_dir):
                rc = main(["pipeline", "--spec", "spec.md", "--targets", "target.py", "--verify-cmd", "true", "--force"])
            self.assertEqual(rc, 1)
            mock_check_health.assert_called_once_with("http://127.0.0.1:8081/v1")
            self.assertIn("http://127.0.0.1:8081/v1", stderr_buf.getvalue())
            self.assertNotIn("http://127.0.0.1:8080", stderr_buf.getvalue())

    @patch("grounded_kernel.cli.check_llm_health")
    def test_run_uses_configured_llm_base_url(self, mock_check_health):
        mock_check_health.return_value = (False, "unreachable endpoint")
        with patch.dict(os.environ, {"GKH_LLM_BASE_URL": "http://127.0.0.1:8081/v1"}):
            stderr_buf = io.StringIO()
            with patch("sys.stderr", stderr_buf), patch("pathlib.Path.cwd", return_value=self.test_dir):
                rc = main(["run", "--task", "Fix bug", "--target", "target.py", "--force"])
            self.assertEqual(rc, 1)
            mock_check_health.assert_called_once_with("http://127.0.0.1:8081/v1")
            self.assertIn("http://127.0.0.1:8081/v1", stderr_buf.getvalue())
            self.assertNotIn("http://127.0.0.1:8080", stderr_buf.getvalue())

    @patch("grounded_kernel.cli.check_llm_health")
    def test_queue_defaults_to_8080_when_env_unset(self, mock_check_health):
        mock_check_health.return_value = (False, "unreachable endpoint")
        env = dict(os.environ)
        env.pop("GKH_LLM_BASE_URL", None)
        with patch.dict(os.environ, env, clear=True):
            stderr_buf = io.StringIO()
            with patch("sys.stderr", stderr_buf):
                rc = main(["queue", "--tracks-dir", str(self.test_dir), "--force"])
            self.assertEqual(rc, 1)
            mock_check_health.assert_called_once_with("http://127.0.0.1:8080")
            self.assertIn("http://127.0.0.1:8080", stderr_buf.getvalue())


if __name__ == "__main__":
    unittest.main()


