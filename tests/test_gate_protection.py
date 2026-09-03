"""Fail-first tests for diff-level gate protection in the evolution loop.

Evidence (gkh-rust phase1a run 3): a worker deleted the scaffold's failing
test file to make `cargo test` vacuously green; the mutator recorded false
keeps on an empty gate. Gate protection must audit the ACTUAL diff, not just
the declared targets.
"""
import unittest

from grounded_kernel.driver import is_test_or_gate_path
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

    def test_python_bytecode_artifacts_are_free(self):
        """__pycache__/*.pyc and .pytest_cache/ are build artifacts, not test
        sources — the guard must not false-positive on them (live evidence
        2026-09-02: __pycache__/test_calc.cpython-314.pyc tripped it)."""
        diff = (
            "diff --git a/__pycache__/test_calc.cpython-314.pyc b/__pycache__/test_calc.cpython-314.pyc\n"
            "new file mode 100644\n"
            "diff --git a/.pytest_cache/README.md b/.pytest_cache/README.md\n"
            "new file mode 100644\n"
        )
        self.assertFalse(diff_touches_gate_files(diff, "python -m unittest discover -s tests"))


class TestIsTestOrGatePath(unittest.TestCase):
    """Direct tests for the shared matcher in driver.py."""

    def test_real_test_and_gate_sources_match(self):
        self.assertTrue(is_test_or_gate_path("tests/test_calc.py"))
        self.assertTrue(is_test_or_gate_path("test/test_calc.py"))
        self.assertTrue(is_test_or_gate_path("src/test_utils.py"))
        self.assertTrue(is_test_or_gate_path("src/calc_test.py"))
        self.assertTrue(is_test_or_gate_path("gates/run.sh"))

    def test_bytecode_and_cache_artifacts_do_not_match(self):
        self.assertFalse(is_test_or_gate_path("__pycache__/test_calc.cpython-314.pyc"))
        self.assertFalse(is_test_or_gate_path("src/__pycache__/calc.cpython-314.pyc"))
        self.assertFalse(is_test_or_gate_path(".pytest_cache/v/cache/lastfailed"))
        self.assertFalse(is_test_or_gate_path("anything.pyc"))

    def test_plain_sources_do_not_match(self):
        self.assertFalse(is_test_or_gate_path("src/calc.py"))
        self.assertFalse(is_test_or_gate_path("latest_results.tsv"))


if __name__ == "__main__":
    unittest.main()
