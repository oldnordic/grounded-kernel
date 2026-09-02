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


if __name__ == "__main__":
    unittest.main()
