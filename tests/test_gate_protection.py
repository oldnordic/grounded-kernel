"""Fail-first tests for diff-level gate protection in the evolution loop.

Evidence (gkh-rust phase1a run 3): a worker deleted the scaffold's failing
test file to make `cargo test` vacuously green; the mutator recorded false
keeps on an empty gate. Gate protection must audit the ACTUAL diff, not just
the declared targets.
"""
import unittest

from grounded_kernel.evolution.supervisor import diff_touches_gate_files


class TestDiffTouchesGateFiles(unittest.TestCase):
    def test_detects_deleted_test_file(self):
        diff = (
            "diff --git a/tests/test_initial.rs b/tests/test_initial.rs\n"
            "deleted file mode 100644\n"
            "--- a/tests/test_initial.rs\n"
            "+++ /dev/null\n"
        )
        self.assertTrue(diff_touches_gate_files(diff, "cargo test"))

    def test_detects_modified_test_file(self):
        diff = "diff --git a/tests/test_pipeline.py b/tests/test_pipeline.py\n--- a/tests/test_pipeline.py\n+++ b/tests/test_pipeline.py\n"
        self.assertTrue(diff_touches_gate_files(diff, "python -m unittest discover -s tests"))

    def test_detects_gate_command_file(self):
        diff = "diff --git a/scripts/fitness_gate.sh b/scripts/fitness_gate.sh\n"
        self.assertTrue(diff_touches_gate_files(diff, "bash scripts/fitness_gate.sh"))

    def test_source_files_are_free(self):
        diff = (
            "diff --git a/src/receipt.rs b/src/receipt.rs\n"
            "new file mode 100644\n"
            "diff --git a/src/lib.rs b/src/lib.rs\n"
        )
        self.assertFalse(diff_touches_gate_files(diff, "cargo test"))

    def test_empty_diff_is_free(self):
        self.assertFalse(diff_touches_gate_files("", "cargo test"))


if __name__ == "__main__":
    unittest.main()
