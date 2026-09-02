"""Fail-first detector: failure reflections must report truthful test counts
(gkh-rust phase2d, 2026-09-02).

Live evidence: the supervisor initialized tests_passed=0, total_tests=1 and
_extract_failure_reflection appended the LAST non-empty output line, which
with multi-binary `cargo test` output is often a passing binary's line —
producing "Tests failed (0/1): test result: ok. 1 passed" verbatim in the
live campaign DB. Counts must be parsed from real output (summed across
cargo test binaries; unittest/pytest 'Ran N ... FAILED (failures=M)'/OK),
and unparseable output must say "test counts unavailable" — never invent 0/1.
"""

import unittest

from grounded_kernel.evolution.supervisor import _extract_failure_reflection


class TestTruthfulFailureReflections(unittest.TestCase):
    def test_multi_binary_cargo_counts_are_summed(self):
        cargo_out = (
            "   Compiling gkh v0.1.0\n"
            "running 5 tests\n"
            "test result: ok. 5 passed; 0 failed; 0 ignored; finished in 0.01s\n"
            "\n"
            "running 3 tests\n"
            "test port_verb ... FAILED\n"
            "test result: FAILED. 2 passed; 1 failed; 0 ignored; finished in 0.02s\n"
            "\n"
            "failures:\n    port_verb\n"
            "test result: FAILED. 0 passed; 1 failed; 0 ignored; finished in 0.00s\n"
        )
        refl = _extract_failure_reflection(cargo_out, 0, 1)
        # 5+2+0 passed, 5+3+1 total across the three binaries.
        self.assertIn("(7/9)", refl)
        self.assertNotIn("(0/1)", refl)

    def test_unittest_ran_failed_counts_parsed(self):
        unittest_out = (
            "FAIL: test_sub (tests.test_math.TestMath)\n"
            "Traceback (most recent call last):\n"
            "AssertionError: 1 != 2\n"
            "Ran 12 tests in 0.003s\n"
            "FAILED (failures=2)\n"
        )
        refl = _extract_failure_reflection(unittest_out, 0, 1)
        self.assertIn("(10/12)", refl)

    def test_live_tail_does_not_claim_zero_of_one(self):
        # The actual captured tail shape from the live campaign log: the last
        # line is a PASSING binary's result line. The reflection must not
        # claim the invented 0/1.
        live_tail = (
            "error: test failed, to rerun pass `--bin gkh`\n"
            "test result: ok. 1 passed; 0 failed; 0 ignored; finished in 0.00s\n"
        )
        refl = _extract_failure_reflection(live_tail, 0, 1)
        self.assertNotIn("0/1", refl)
        self.assertIn("1/1", refl)

    def test_unparseable_output_says_counts_unavailable(self):
        refl = _extract_failure_reflection("thread 'main' panicked at 'boom'", 0, 1)
        self.assertIn("test counts unavailable", refl)
        self.assertNotIn("(0/1)", refl)

    def test_empty_output_says_counts_unavailable(self):
        refl = _extract_failure_reflection("", 0, 1)
        self.assertIn("test counts unavailable", refl)
        self.assertNotIn("0/1", refl)


if __name__ == "__main__":
    unittest.main()
