"""Wiring proof: gkh run entry (cli.run_agent_loop) reaches the REAL driver loop,
not a phantom module. Guards the TaskAwareAgentDriver regression (cli referenced
grounded_kernel.evolution.driver which never existed)."""
import unittest
from unittest.mock import patch, MagicMock

from grounded_kernel import cli


class TestRunEntryReachesDriver(unittest.TestCase):
    def test_cli_wrapper_calls_real_driver_loop(self):
        called = {}

        def fake_run_agent_loop(k, task_statement, **kwargs):
            called["task_statement"] = task_statement
            called["kwargs"] = kwargs
            return {"verdict": "PASS", "task": task_statement}

        with patch("grounded_kernel.driver.run_agent_loop", side_effect=fake_run_agent_loop) as m:
            k = MagicMock()
            res = cli.run_agent_loop(
                k,
                "wire check",
                max_turns=1,
                target_file=None,
                wall_clock_budget=1.0,
                verify_cmd=None,
            )
        self.assertTrue(m.called, "cli.run_agent_loop did NOT reach grounded_kernel.driver.run_agent_loop")
        self.assertEqual(called["task_statement"], "wire check")
        self.assertEqual(res["verdict"], "PASS")

    def test_no_phantom_driver_reference(self):
        import inspect
        src = inspect.getsource(cli)
        self.assertNotIn(
            "evolution.driver",
            src,
            "cli.py still references the phantom evolution.driver module",
        )
        self.assertNotIn(
            "load_results_tsv",
            src,
            "cli.py still references the phantom supervisor.load_results_tsv method",
        )


if __name__ == "__main__":
    unittest.main()
