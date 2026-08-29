"""Regression tests: evolve campaign status must be real, never fabricated.

Before the H1 fix, cli.py read ``res.get("status", "COMPLETED")`` while the
supervisor return dicts carried no ``status`` key at all — every campaign
printed COMPLETED and exited 0. These tests pin the honest contract:
the dicts carry an explicit status and the CLI exits 0 iff RESOLVED.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.evolution.learning_log import EvolutionaryLog
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent


def _worker_result():
    return {
        "status": "max_turns_exhausted",
        "messages": [
            {
                "role": "assistant",
                "content": "```python\nk.patch('a.py', target='x', replacement='y')\n```",
            }
        ],
        "receipts": [],
        "usage": {"total_tokens": 10},
    }


class TestEvolveVerdict(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")
        self.log_store = LogStore(Path(self.tmp_dir.name) / "fts.db")
        self.novelty = NoveltyJudge(stagnation_threshold=0.90)
        self.supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
        self.kernel = MagicMock()
        self.kernel._cwd = self.tmp_dir.name
        self.kernel.verbs = {"patch": "patch usage", "exec": "exec usage"}

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_unresolved_campaign_reports_unresolved(self):
        with patch(
            "grounded_kernel.evolution.supervisor.run_agent_loop",
            return_value=_worker_result(),
        ):
            res = self.supervisor.evolve_solution(
                k=self.kernel,
                task_id="t-unresolved",
                problem_statement="fix the bug",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (False, 0, 1, "still failing"),
            )
        self.assertEqual(res["status"], "UNRESOLVED")
        self.assertFalse(res["resolved"])

    def test_resolved_campaign_reports_resolved(self):
        with patch(
            "grounded_kernel.evolution.supervisor.run_agent_loop",
            return_value=_worker_result(),
        ):
            res = self.supervisor.evolve_solution(
                k=self.kernel,
                task_id="t-resolved",
                problem_statement="fix the bug",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (True, 1, 1, "ok"),
            )
        self.assertEqual(res["status"], "RESOLVED")
        self.assertTrue(res["resolved"])

    def test_forever_iteration_limit_reports_iteration_limit(self):
        res = self.supervisor.evolve_solution_forever(
            k=self.kernel,
            task_id="t-limit",
            problem_statement="fix the bug",
            max_total_iterations=0,
            verify_fn=lambda: (False, 0, 1, "still failing"),
        )
        self.assertEqual(res["status"], "ITERATION_LIMIT")
        self.assertFalse(res["stopped_by_signal"])

    def test_forever_stop_file_reports_stopped_by_signal(self):
        (Path(self.tmp_dir.name) / ".stop_evolution").write_text("stop", encoding="utf-8")
        res = self.supervisor.evolve_solution_forever(
            k=self.kernel,
            task_id="t-signal",
            problem_statement="fix the bug",
            verify_fn=lambda: (False, 0, 1, "still failing"),
        )
        self.assertEqual(res["status"], "STOPPED_BY_SIGNAL")
        self.assertTrue(res["stopped_by_signal"])

    def test_forever_resolved_iteration_reports_resolved(self):
        with patch(
            "grounded_kernel.evolution.supervisor.run_agent_loop",
            return_value=_worker_result(),
        ):
            res = self.supervisor.evolve_solution_forever(
                k=self.kernel,
                task_id="t-forever-resolved",
                problem_statement="fix the bug",
                max_total_iterations=1,
                verify_fn=lambda: (True, 1, 1, "ok"),
            )
        self.assertEqual(res["status"], "RESOLVED")

    def test_infra_error_campaign_reports_infra_error_not_unresolved(self):
        with patch(
            "grounded_kernel.evolution.supervisor.run_agent_loop",
            return_value={
                "status": "INFRA_ERROR",
                "error": {"error": "context_length_exceeded", "code": 400},
                "messages": [],
                "receipts": [],
                "usage": {"total_tokens": 0},
            },
        ):
            res = self.supervisor.evolve_solution(
                k=self.kernel,
                task_id="t-infra-err",
                problem_statement="fix the bug",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (False, 0, 1, "still failing"),
            )
        self.assertEqual(res["status"], "INFRA_ERROR")
        self.assertFalse(res["resolved"])
        self.assertIn("error", res)
        tsv = Path(self.tmp_dir.name) / "results.tsv"
        self.assertTrue(tsv.exists())
        lines = tsv.read_text(encoding="utf-8").strip().splitlines()
        self.assertIn("infra_error", lines[-1])
        self.assertNotIn("discard", lines[-1])

    def test_forever_infra_error_halts_campaign_and_reports_infra_error(self):
        with patch(
            "grounded_kernel.evolution.supervisor.run_agent_loop",
            return_value={
                "status": "INFRA_ERROR",
                "error": {"error": "context_length_exceeded", "code": 400},
                "messages": [],
                "receipts": [],
                "usage": {"total_tokens": 0},
            },
        ):
            res = self.supervisor.evolve_solution_forever(
                k=self.kernel,
                task_id="t-forever-infra-err",
                problem_statement="fix the bug",
                max_total_iterations=5,
                verify_fn=lambda: (False, 0, 1, "still failing"),
            )
        self.assertEqual(res["status"], "INFRA_ERROR")
        self.assertEqual(res["generations_run"], 1)
        self.assertIn("error", res)


class TestEvolveCliExitCode(unittest.TestCase):
    """The CLI must propagate the real status and must not default it."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _run_cli(self, evolve_return):
        from grounded_kernel import cli

        mock_kernel = MagicMock()
        mock_kernel._cwd = self.tmp_dir.name
        mock_supervisor = MagicMock()
        mock_supervisor.evolve_solution.return_value = evolve_return
        argv = [
            "gkh",
            "evolve",
            "--task",
            "fix the bug",
            "--verify-cmd",
            "true",
            "--max-iterations",
            "1",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch("grounded_kernel.cli.acquire_pid_lock"),
            patch("grounded_kernel.cli.release_pid_lock"),
            patch("grounded_kernel.cli.check_llm_health", return_value=(True, "ok")),
            patch("grounded_kernel.cli.connect", return_value=mock_kernel),
            patch("grounded_kernel.cli.SupervisorMetaAgent", return_value=mock_supervisor),
            patch("grounded_kernel.cli.print_receipt_footer"),
        ):
            return cli.main()

    def test_cli_exit_zero_on_resolved(self):
        rc = self._run_cli({"status": "RESOLVED", "resolved": True})
        self.assertEqual(rc, 0)

    def test_cli_exit_one_on_unresolved(self):
        rc = self._run_cli({"status": "UNRESOLVED", "resolved": False})
        self.assertEqual(rc, 1)

    def test_cli_bounded_evolve_accepts_targets_list(self):
        # Regression: the CLI passed target_files/max_stagnation_per_target to
        # bounded evolve_solution, which never accepted them — TypeError at
        # launch (found live on the first real campaign).
        captured = {}

        def fake_evolve(**kwargs):
            captured.update(kwargs)
            return {"status": "UNRESOLVED", "resolved": False}

        from grounded_kernel import cli

        mock_kernel = MagicMock()
        mock_kernel._cwd = self.tmp_dir.name
        mock_supervisor = MagicMock()
        mock_supervisor.evolve_solution.side_effect = fake_evolve
        argv = [
            "gkh", "evolve", "--task", "fix it", "--verify-cmd", "true",
            "--targets", "a.py,b.py", "--max-iterations", "1",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch("grounded_kernel.cli.acquire_pid_lock"),
            patch("grounded_kernel.cli.release_pid_lock"),
            patch("grounded_kernel.cli.check_llm_health", return_value=(True, "ok")),
            patch("grounded_kernel.cli.connect", return_value=mock_kernel),
            patch(
                "grounded_kernel.cli.SupervisorMetaAgent",
                autospec=True,
            ) as supervisor_cls,
            patch("grounded_kernel.cli.print_receipt_footer"),
        ):
            supervisor_cls.return_value.evolve_solution.side_effect = fake_evolve
            cli.main()
        self.assertEqual(captured.get("target_files"), ["a.py", "b.py"])

    def test_cli_crashes_honestly_when_status_key_missing(self):
        # A provider dict without "status" is a kernel bug; the CLI must
        # raise (loud) rather than print a fabricated COMPLETED (silent lie).
        with self.assertRaises(KeyError):
            self._run_cli({"resolved": False})

    def test_verify_fn_uses_gate_timeout_not_exec_default(self):
        # Regression: verify_fn called k.exec(cmd, budget=...) with no timeout,
        # hitting Kernel.exec's 30s default and killing every minutes-long
        # gate run (2026-08-30: all campaigns scored 0.3 on gate timeouts).
        from grounded_kernel import cli

        mock_kernel = MagicMock()
        mock_kernel._cwd = self.tmp_dir.name
        mock_kernel._gate_timeout = 900
        resp = MagicMock()
        resp.payload = {"returncode": 0, "stdout": "ok", "stderr": ""}
        mock_kernel.exec.return_value = resp
        mock_supervisor = MagicMock()
        mock_supervisor.evolve_solution.return_value = {"status": "UNRESOLVED", "resolved": False}
        argv = [
            "gkh", "evolve", "--task", "fix it", "--verify-cmd", "true",
            "--max-iterations", "1",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch("grounded_kernel.cli.acquire_pid_lock"),
            patch("grounded_kernel.cli.release_pid_lock"),
            patch("grounded_kernel.cli.check_llm_health", return_value=(True, "ok")),
            patch("grounded_kernel.cli.connect", return_value=mock_kernel),
            patch("grounded_kernel.cli.SupervisorMetaAgent", return_value=mock_supervisor),
            patch("grounded_kernel.cli.print_receipt_footer"),
        ):
            cli.main()
        verify_fn = mock_supervisor.evolve_solution.call_args.kwargs["verify_fn"]
        verify_fn()
        _, kwargs = mock_kernel.exec.call_args
        self.assertEqual(kwargs.get("timeout"), 900)

    def test_bounded_evolve_appends_to_results_tsv(self):
        evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")
        log_store = LogStore(Path(self.tmp_dir.name) / "fts.db")
        novelty = NoveltyJudge()
        supervisor = SupervisorMetaAgent(evo_log, log_store, novelty)
        kernel = MagicMock()
        kernel._cwd = self.tmp_dir.name
        kernel.verbs = {"patch": "...", "exec": "..."}

        with patch("grounded_kernel.evolution.supervisor.run_agent_loop", return_value=_worker_result()):
            supervisor.evolve_solution(
                k=kernel,
                task_id="t-bounded-tsv",
                problem_statement="fix the bug",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (True, 1, 1, "ok"),
            )

        tsv = Path(self.tmp_dir.name) / "results.tsv"
        self.assertTrue(tsv.exists())
        lines = tsv.read_text(encoding="utf-8").strip().splitlines()
        self.assertGreaterEqual(len(lines), 2)  # Header + at least 1 record
        self.assertIn("keep", lines[-1])

    def test_print_receipt_footer_scoped_to_campaign_res(self):
        from grounded_kernel.cli import print_receipt_footer
        import io

        # Pre-existing foreign results.tsv with old commit
        tsv = Path(self.tmp_dir.name) / "results.tsv"
        tsv.write_text("commit\tscore\tstatus\tcomplexity_delta\tdescription\nolddead\t0.500000\tkeep\t+0\tOld foreign commit\n", encoding="utf-8")

        # Capture output when passed current campaign's result
        out = io.StringIO()
        res = {
            "task_id": "current-task",
            "status": "UNRESOLVED",
            "best_fitness": 0.3,
            "commit": "curr123",
            "complexity_delta": 5,
            "description": "Current run description",
        }
        with patch("sys.stdout", out):
            print_receipt_footer(Path(self.tmp_dir.name), res=res)

        output_str = out.getvalue()
        self.assertIn("curr123", output_str)
        self.assertIn("UNRESOLVED", output_str)
        self.assertNotIn("olddead", output_str)
        self.assertNotIn("Old foreign commit", output_str)


if __name__ == "__main__":
    unittest.main()

