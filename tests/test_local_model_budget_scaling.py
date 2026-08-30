"""Unit test for Q14: Local model budget scaling and prevention of premature termination."""

import os
import unittest
from unittest.mock import patch

from grounded_kernel.driver import _check_unknown_gate, run_agent_loop
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.kernel import connect
from grounded_kernel.pipeline import _default_turns_per_gen, run_gkh_pipeline


class TestLocalModelBudgetScaling(unittest.TestCase):
    def test_default_turns_per_gen_on_local_endpoint(self):
        """Local models default to 25 turns, cloud to 4."""
        with patch("grounded_kernel.pipeline.is_local_endpoint", return_value=True):
            self.assertEqual(_default_turns_per_gen(), 25)

        with patch("grounded_kernel.pipeline.is_local_endpoint", return_value=False):
            self.assertEqual(_default_turns_per_gen(), 4)

    def test_unknown_gate_requires_more_turns_on_local(self):
        """On local endpoint, UNKNOWN is refused on turns 1-7, requiring real exploration."""
        with patch("grounded_kernel.driver.is_local_endpoint", return_value=True):
            # turn 2 is real_turn 3: on cloud it was accepted, on local it is rejected
            rej = _check_unknown_gate("UNKNOWN: not sure", turn=2, min_turns=8)
            self.assertIsNotNone(rej)
            self.assertIn("minimum 8 required", rej)

    def test_cli_pipeline_defaults_to_local_unbounded_budget(self):
        """Pipeline parser defaults turns_per_gen to None so local endpoint is not clamped to 4."""
        from grounded_kernel.cli import parse_args
        args = parse_args(["pipeline", "--spec", "spec.md"])
        self.assertIsNone(args.turns_per_gen)


if __name__ == "__main__":
    unittest.main()
