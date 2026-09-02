"""Detector: pipeline-level frozen-gate target refusal must distinguish
EXISTING test/gate files (immutable) from NEW test files (legitimate TDD
deliverables).

Live evidence (2026-09-02, gkh-rust phase2d1 run): the refusal at
pipeline.py `_is_gate_or_test_file` fired on a test-first port track whose
deliverable IS a new test file (tests/parity_verb_registry.rs) — while
feature-mode green-start explicitly REQUIRES new test files in the diff and
the diff-level gate-gaming guard already refuses keeps that modify/delete
existing test/gate files. The verify_cmd gate script stays refused
regardless of existence: a campaign must never target its own gate.
"""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.pipeline import HandoffManifest, run_mutator_phase


class TestGateTargetRefusal(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)
        (self.base / "tests").mkdir()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _manifest(self, targets, verify_cmd="cargo test"):
        return HandoffManifest(
            task_id="t-gate",
            spec_path="spec.md",
            verify_cmd=verify_cmd,
            targets=targets,
            fail_first_receipt="fail-first evidence",
            cwd=str(self.base),
        )

    def test_new_test_file_target_is_allowed(self):
        """tests/parity_new.rs does not exist on disk: a legitimate TDD
        deliverable — no refusal, the (mocked) mutator proceeds."""
        result = run_mutator_phase(
            self._manifest(["tests/parity_new.rs"]),
            skip_mutations_for_mock=True,
        )
        self.assertEqual(result.status, "DONE")

    def test_existing_test_file_target_is_refused(self):
        (self.base / "tests" / "test_existing.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "frozen verification gate"):
            run_mutator_phase(self._manifest(["tests/test_existing.py"]), skip_mutations_for_mock=True)

    def test_verify_cmd_gate_script_target_is_refused_even_when_nonexistent(self):
        """The gate the campaign is measured by is absolutely protected —
        new or existing."""
        self.assertFalse((self.base / "tests" / "run_gate.sh").exists())
        with self.assertRaisesRegex(ValueError, "frozen verification gate"):
            run_mutator_phase(
                self._manifest(["tests/run_gate.sh"], verify_cmd="sh tests/run_gate.sh"),
                skip_mutations_for_mock=True,
            )

    def test_source_target_unaffected(self):
        result = run_mutator_phase(self._manifest(["src/verb_registry.rs"]), skip_mutations_for_mock=True)
        self.assertEqual(result.status, "DONE")


if __name__ == "__main__":
    unittest.main()
