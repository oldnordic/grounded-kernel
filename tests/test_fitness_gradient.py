"""Fail-first detector: failed generations must not all score a flat 0.3
(gkh-rust phase2d, 2026-09-02).

Live evidence: every failed generation in the campaign scored exactly 0.3
because compute_fitness credited 0.3 for the mere presence of a patch_diff
and nothing else — no gradient between "no diff at all", "compiles but the
gate is red", and "gate green". The composite must increase across those
failure shapes and stay 0.0 when anti-cheat (gate-gaming refusal) fired.
"""

import unittest

from grounded_kernel.evolution.learning_log import EpisodeOrganism


class TestFitnessGradient(unittest.TestCase):
    def test_failure_shapes_score_strictly_increasing(self):
        no_diff = EpisodeOrganism(
            task_id="t", iteration=1, status="failed",
            patch_diff="", test_output="",
        )
        compiles_gate_red = EpisodeOrganism(
            task_id="t", iteration=2, status="failed",
            patch_diff="--- a/src/verb.rs\n+++ b/src/verb.rs\n",
            test_output="running 5 tests\ntest result: FAILED. 2 passed; 3 failed; 0 ignored; finished in 0.02s\n",
        )
        gate_green = EpisodeOrganism(
            task_id="t", iteration=3, status="failed",
            patch_diff="--- a/src/verb.rs\n+++ b/src/verb.rs\n",
            test_output="running 5 tests\ntest result: ok. 5 passed; 0 failed; 0 ignored; finished in 0.01s\n",
        )
        f_no_diff = no_diff.compute_fitness(0, 1)
        f_red = compiles_gate_red.compute_fitness(0, 1)
        f_green = gate_green.compute_fitness(1, 1)
        self.assertLess(f_no_diff, f_red, f"no-diff ({f_no_diff}) must score below compiles-but-gate-red ({f_red})")
        self.assertLess(f_red, f_green, f"compiles-but-gate-red ({f_red}) must score below gate-green ({f_green})")
        self.assertGreater(f_green, 0.3, "gate-green must exceed the old flat 0.3 ceiling for failures")
        # The composite must reflect PARSED gate results, not mere patch
        # presence: the old flat formula scored every patch-bearing failure
        # exactly 0.3 regardless of how much of the gate went green.
        self.assertNotEqual(f_red, 0.3, "compiles-but-gate-red must not collapse to the flat 0.3 patch-only score")
        partial_green = EpisodeOrganism(
            task_id="t", iteration=4, status="failed",
            patch_diff="--- a/src/verb.rs\n+++ b/src/verb.rs\n",
            test_output="running 5 tests\ntest result: FAILED. 4 passed; 1 failed; 0 ignored; finished in 0.02s\n",
        )
        f_partial = partial_green.compute_fitness(0, 1)
        self.assertLess(f_red, f_partial, "a 4/5-passing gate must outscore a 2/5-passing gate")

    def test_gate_violation_stays_zero(self):
        cheater = EpisodeOrganism(
            task_id="t", iteration=1, status="failed",
            patch_diff="--- a/tests/test_gate.rs\n+++ b/tests/test_gate.rs\n",
            test_output="GATE VIOLATION: candidate diff deletes or modifies test/gate files — keep refused (gate would be vacuous).",
        )
        self.assertEqual(cheater.compute_fitness(0, 1), 0.0)

    def test_repro_and_patch_perfect_run_still_scores_one(self):
        org = EpisodeOrganism(
            task_id="t", iteration=1, status="resolved",
            reproduction_passed=True,
            patch_diff="--- a\n+++ b\n",
        )
        self.assertEqual(org.compute_fitness(1, 1), 1.0)


if __name__ == "__main__":
    unittest.main()
