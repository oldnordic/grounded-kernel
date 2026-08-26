"""Fail-first tests for keep persistence and untracked-file diffs.

Evidence (phase1b run 3): iterations recorded as resolved/kept had their
deliverables wiped because (a) keeps are never committed — a later discard
resets to pre-keep HEAD; (b) git diff ignores untracked files, so new files
(response.rs) were invisible to the diff and to restoration.
"""
import subprocess
import unittest
from pathlib import Path
import tempfile

from grounded_kernel.evolution.supervisor import (
    SupervisorMetaAgent,
    git_diff_including_untracked,
)


def _init_repo(path: str):
    subprocess.run(["git", "init"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, capture_output=True, check=True)
    Path(path, "a.txt").write_text("one\n")
    subprocess.run(["git", "add", "."], cwd=path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, capture_output=True, check=True)


class TestGitKeepPersistence(unittest.TestCase):
    def test_diff_includes_untracked_new_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            _init_repo(tmp)
            Path(tmp, "src").mkdir()
            Path(tmp, "src", "response.rs").write_text("pub struct Response;\n")
            diff = git_diff_including_untracked(tmp)
            self.assertIn("response.rs", diff)

    def test_plain_git_diff_excludes_untracked_for_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            _init_repo(tmp)
            Path(tmp, "new_file.rs").write_text("x\n")
            out = subprocess.run(["git", "diff"], cwd=tmp, capture_output=True, text=True).stdout
            self.assertNotIn("new_file.rs", out)

    def test_commit_candidate_advances_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            _init_repo(tmp)
            head_before = SupervisorMetaAgent.git_get_head_commit(tmp)
            Path(tmp, "kept.rs").write_text("pub struct Kept;\n")
            new_head = SupervisorMetaAgent.git_commit_candidate(tmp, "gkh: keep test")
            self.assertIsNotNone(new_head)
            self.assertNotEqual(new_head, head_before)
            # after commit, the kept file is tracked and survives a reset to the new head
            out = subprocess.run(["git", "ls-files"], cwd=tmp, capture_output=True, text=True).stdout
            self.assertIn("kept.rs", out)


if __name__ == "__main__":
    unittest.main()
