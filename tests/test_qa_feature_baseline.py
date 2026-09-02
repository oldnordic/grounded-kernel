"""Detector: feature-mode TDD check must see test files committed SINCE THE
CAMPAIGN BASELINE, not only in the live worktree.

Live evidence (2026-09-02, gkh-rust phase2d1): the campaign's keep committed
the TDD deliverable (tests/parity_verb_registry.rs, 3 tests green) on top of
the baseline; QA then FALSE-FAILED the track — qa.py's
_feature_mode_new_test_files(cwd) only inspects the live worktree, which is
clean after the keep-commit, while the receipt's own deliverable checksums
listed the new test file. The manifest carries the baseline in
manifest.git_head: new test files = added in `git diff <baseline>..HEAD`
UNION current-worktree detection. No baseline → worktree behavior unchanged.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.pipeline import HandoffManifest
from grounded_kernel.qa import QAVerdict, run_qa_phase


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True, text=True)
    return r.stdout.strip()


class TestFeatureModeBaselineAwareTddCheck(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.email", "test@test")
        _git(self.root, "config", "user.name", "test")
        (self.root / "src.rs").write_text("pub fn old() {}\n", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "baseline")
        self.baseline = _git(self.root, "rev-parse", "HEAD")

        gate = self.root / "verify.sh"
        gate.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        gate.chmod(0o755)
        self._write_summary_evidence()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _write_summary_evidence(self):
        (self.root / "results.tsv").write_text(
            "commit\tscore\tstatus\tcomplexity_delta\tdescription\n"
            "unknown\t0.500000\tkeep\t+0\tgeneration 1\n",
            encoding="utf-8",
        )

    def _manifest(self, **kw):
        defaults = dict(
            task_id="t-tdd",
            spec_path="spec.md",
            verify_cmd="sh verify.sh",
            targets=["src.rs"],
            cwd=str(self.root),
            receipt_path=str(self.root / "qa_receipt.md"),
            feature_green_start=True,
        )
        defaults.update(kw)
        return HandoffManifest(**defaults)

    def test_test_file_committed_since_baseline_passes_qa(self):
        """The live false-fail: deliverable test file committed by the keep
        (worktree clean afterwards), baseline in manifest.git_head."""
        (self.root / "tests").mkdir()
        (self.root / "tests" / "parity_verb_registry.rs").write_text(
            "#[test]\nfn parity() { assert_eq!(1, 1); }\n", encoding="utf-8"
        )
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "gkh: keep iteration 5")
        # Worktree clean apart from pipeline bookkeeping (not source files).
        self.assertEqual(_git(self.root, "status", "--porcelain"), "")

        result = run_qa_phase(self._manifest(git_head=self.baseline))
        self.assertEqual(result.verdict, QAVerdict.PASS)

    def test_baseline_with_nothing_new_still_fails(self):
        """No weakening: green start, baseline present, no new test files
        anywhere since baseline → still FAIL."""
        result = run_qa_phase(self._manifest(git_head=self.baseline))
        self.assertEqual(result.verdict, QAVerdict.FAIL)

    def test_no_baseline_keeps_worktree_only_behavior(self):
        """No git_head: a dirty (uncommitted) new test file still counts;
        a clean tree with nothing new still fails."""
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_new.rs").write_text("#[test]\nfn t() {}\n", encoding="utf-8")
        # Untracked test file + verify.sh dirty are not SOURCE_EXTENSIONS
        # under the commit-state audit... verify.sh IS not in the extension
        # list; the test file is .rs and uncommitted -> commit-state audit
        # would fail. Commit it so the tree is clean, but leave git_head
        # unset: baseline-aware path must NOT kick in, worktree-only finds
        # nothing -> FAIL.
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "keep")
        result = run_qa_phase(self._manifest())
        self.assertEqual(result.verdict, QAVerdict.FAIL)


if __name__ == "__main__":
    unittest.main()
