import unittest

from grounded_kernel.evolution.gate import EvolutionGate
from grounded_kernel.evolution.supervisor import diff_touches_gate_files


class TestGatePathScopeStrict(unittest.TestCase):
    def test_same_basename_different_directory_is_scope_violation(self):
        diff = (
            "diff --git a/other/foo.py b/other/foo.py\n"
            "--- a/other/foo.py\n"
            "+++ b/other/foo.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )

        self.assertFalse(EvolutionGate.check_single_file_scope(diff, "src/foo.py"))

    def test_gate_detection_preserves_bench_basename(self):
        diff = (
            "diff --git a/bench.py b/bench.py\n"
            "--- a/bench.py\n"
            "+++ b/bench.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )

        self.assertTrue(diff_touches_gate_files(diff, "python bench.py"))

    def test_gate_detection_preserves_build_test_path(self):
        diff = (
            "diff --git a/build/test_gate.py b/build/test_gate.py\n"
            "--- a/build/test_gate.py\n"
            "+++ b/build/test_gate.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )

        self.assertTrue(diff_touches_gate_files(diff, "pytest build/test_gate.py"))


if __name__ == "__main__":
    unittest.main()
