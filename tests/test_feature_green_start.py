"""Tests for feature-mode green-start (user's track-type design):
feature/port tracks may start on a green gate, but QA then REQUIRES new
test files in the diff (the TDD fail-first artifact)."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.pipeline import HandoffManifest, run_investigator_phase
from grounded_kernel.qa import run_qa_phase


def _init_repo(path: str):
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, capture_output=True, check=True)
    Path(path, "ok.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "."], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, capture_output=True, check=True)


class TestFeatureGreenStart(unittest.TestCase):
    def _manifest(self, tmp, track_type="feature"):
        return HandoffManifest(
            task_id="t_feat", spec_path="spec.md", verify_cmd="true",
            targets=["ok.py"], cwd=tmp, track_type=track_type,
        )

    def test_feature_track_allows_green_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            _init_repo(tmp)
            m = run_investigator_phase(self._manifest(tmp))
            self.assertTrue(m.feature_green_start)
            self.assertIn("FEATURE-MODE", m.fail_first_receipt)

    def test_bugfix_track_still_refuses_green_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            _init_repo(tmp)
            with self.assertRaises(ValueError):
                run_investigator_phase(self._manifest(tmp, track_type="bug-hunt"))

    def test_qa_fails_green_start_without_new_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            _init_repo(tmp)
            m = run_investigator_phase(self._manifest(tmp))
            m.git_head = "abc"
            result = run_qa_phase(m)
            self.assertEqual(result.verdict.name, "FAIL")


if __name__ == "__main__":
    unittest.main()
