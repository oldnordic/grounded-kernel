"""Regression tests: workspace diff hygiene and elitism restore (H5).

- _diff_workspace must exclude database files (*.db, *.db-shm, *.db-wal)
  and .gkh/ — binary DB noise previously broke the elitism `git apply`.
- When the elitism restore (`git apply` of the best organism's patch)
  fails, the campaign must stop with status ELITISM_RESTORE_FAILED instead
  of printing a warning and reporting results computed on a workspace that
  no longer matches them.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.evolution.learning_log import EvolutionaryLog
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent, git_diff_including_untracked
from grounded_kernel.pipeline import derive_scope_contract
from grounded_kernel.receipts import run_command


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


class TestDiffWorkspaceExclusions(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp_dir.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@test")
        _git(self.repo, "config", "user.name", "test")
        (self.repo / "src.py").write_text("x = 1\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "seed")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_db_files_and_gkh_dir_excluded(self):
        (self.repo / "src.py").write_text("x = 2\n", encoding="utf-8")
        (self.repo / "evolution_log.db").write_bytes(b"\x00\x01\x02binary" * 100)
        (self.repo / "wal.db-wal").write_bytes(b"\x89\x00" * 50)
        gkh_dir = self.repo / ".gkh"
        gkh_dir.mkdir()
        (gkh_dir / "archive.db").write_bytes(b"\x00" * 64)

        diff = git_diff_including_untracked(self.repo)
        self.assertIn("src.py", diff)
        self.assertNotIn("evolution_log.db", diff)
        self.assertNotIn("wal.db-wal", diff)
        self.assertNotIn("archive.db", diff)
        self.assertNotIn("Binary", diff)

    def test_baseline_untracked_files_are_quarantined_by_scope_contract(self):
        (self.repo / "calc.py").write_text("scratch before campaign\n", encoding="utf-8")
        scope = derive_scope_contract(self.repo, verify_cmd="python test_gate.py", targets=["src.py"])

        (self.repo / "src.py").write_text("x = 3\n", encoding="utf-8")
        (self.repo / "solution.py").write_text("created by mutator\n", encoding="utf-8")

        diff = git_diff_including_untracked(self.repo, scope_contract=scope)
        self.assertIn("src.py", diff)
        self.assertIn("solution.py", diff)
        self.assertNotIn("calc.py", diff)


class TestElitismRestoreFailure(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp_dir.name) / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@test")
        _git(self.repo, "config", "user.name", "test")
        (self.repo / "seed.py").write_text("x = 1\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "seed")

        self.evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")
        self.log_store = LogStore(Path(self.tmp_dir.name) / "fts.db")
        self.novelty = NoveltyJudge(stagnation_threshold=0.90)
        self.supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, self.novelty)
        self.kernel = MagicMock()
        self.kernel._cwd = str(self.repo)
        self.kernel.verbs = {"patch": "patch usage", "exec": "exec usage"}

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_failed_elitism_restore_stops_campaign_honestly(self):
        def worker_writes_file(**kwargs):
            # The generation's real work: a new file in the workspace, so the
            # best organism carries a genuine patch_diff.
            (self.repo / "solution.py").write_text("y = 2\n", encoding="utf-8")
            return {
                "status": "DONE",
                "messages": [
                    {"role": "assistant", "content": "```python\nk.write('solution.py', 'y = 2')\n```"}
                ],
                "receipts": [],
                "usage": {"total_tokens": 10},
            }

        real_run_command = run_command

        def apply_fails(argv, *args, **kwargs):
            if list(argv)[:2] == ["git", "apply"]:
                return MagicMock(returncode=1, stderr="error: patch does not apply")
            return real_run_command(argv, *args, **kwargs)

        with (
            patch(
                "grounded_kernel.evolution.supervisor.run_agent_loop",
                side_effect=worker_writes_file,
            ),
            patch(
                "grounded_kernel.evolution.supervisor.run_command",
                side_effect=apply_fails,
            ),
        ):
            res = self.supervisor.evolve_solution(
                k=self.kernel,
                task_id="t-elitism",
                problem_statement="solve it",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (True, 1, 1, "ok"),
            )
        self.assertEqual(res["status"], "ELITISM_RESTORE_FAILED")
        self.assertFalse(res["resolved"])
        self.assertIn("restore_error", res)


class TestPythonArtifactHygiene(unittest.TestCase):
    """Regression tests: Python build/test artifacts in the candidate diff
    (gkh evolve on a Python project, 2026-09-02).

    - __pycache__/*.pyc and .pytest_cache/ in the candidate diff made the
      gate-gaming guard false-positive (path contains "test") and broke the
      elitism `git apply` (binary patches cannot apply).
    """

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp_dir.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@test")
        _git(self.repo, "config", "user.name", "test")
        (self.repo / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "seed")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _write_episode_artifacts(self) -> None:
        # The legit fix plus the artifacts a test run leaves behind.
        (self.repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        pycache = self.repo / "__pycache__"
        pycache.mkdir(exist_ok=True)
        (pycache / "test_calc.cpython-314.pyc").write_bytes(b"\x00\x01\x02binary" * 200)
        (pycache / "calc.cpython-314.pyc").write_bytes(b"\x89\x00\xfe" * 100)
        pytest_cache = self.repo / ".pytest_cache"
        pytest_cache.mkdir(exist_ok=True)
        (pytest_cache / "README.md").write_text("pytest cache\n", encoding="utf-8")
        # Harness telemetry written into the workspace cwd during episodes
        # (gkh-rust phase2d, 2026-09-02: elitism restore died on
        # "data/harness_health/default_session.jsonl: No such file").
        hh = self.repo / "data" / "harness_health"
        hh.mkdir(parents=True, exist_ok=True)
        (hh / "default_session.jsonl").write_text('{"turn": 1}\n', encoding="utf-8")
        tr = self.repo / "data" / "traces"
        tr.mkdir(parents=True, exist_ok=True)
        (tr / "abc123.json").write_text('{"trace": true}\n', encoding="utf-8")

    def test_python_artifacts_excluded_from_candidate_diff(self):
        self._write_episode_artifacts()
        diff = git_diff_including_untracked(self.repo)
        self.assertIn("calc.py", diff)
        self.assertNotIn("__pycache__", diff)
        self.assertNotIn(".pyc", diff)
        self.assertNotIn(".pytest_cache", diff)
        self.assertNotIn("Binary", diff)
        self.assertNotIn("harness_health", diff)
        self.assertNotIn("data/traces", diff)

    def test_legit_fix_with_pyc_survives_gate_and_elitism(self):
        """Supervisor-level reproduction of the live failure chain: a fully
        legitimate fix whose workspace also contains __pycache__/*.pyc must
        not trip the gate-gaming guard and must survive the elitism restore
        (`git apply`) at the end of the campaign."""
        from grounded_kernel.evolution.supervisor import SupervisorMetaAgent

        evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")
        log_store = LogStore(Path(self.tmp_dir.name) / "fts.db")
        supervisor = SupervisorMetaAgent(evo_log, log_store, NoveltyJudge(stagnation_threshold=0.90))
        kernel = MagicMock()
        kernel._cwd = str(self.repo)
        kernel.verbs = {"patch": "patch usage", "exec": "exec usage"}

        def worker_runs_tests(**kwargs):
            self._write_episode_artifacts()
            return {
                "status": "DONE",
                "messages": [
                    {"role": "assistant", "content": "```python\nk.patch('calc.py', ...)\n```"}
                ],
                "receipts": [],
                "usage": {"total_tokens": 10},
            }

        with patch(
            "grounded_kernel.evolution.supervisor.run_agent_loop",
            side_effect=worker_runs_tests,
        ):
            res = supervisor.evolve_solution(
                k=kernel,
                task_id="t-pycache",
                problem_statement="fix calc.add",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (True, 1, 1, "ok"),
            )
        self.assertNotEqual(res["status"], "ELITISM_RESTORE_FAILED")
        self.assertEqual(res["status"], "RESOLVED")
        self.assertTrue(res["resolved"])
        # The fix actually landed on disk after elitism restore.
        self.assertIn("return a + b", (self.repo / "calc.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
