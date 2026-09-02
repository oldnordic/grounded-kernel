"""F-a / F-b detectors (2026-09-02 gkh-rust immortality-loop forensics).

F-a: a stray untracked source file (calc.py) in the workspace was swept into
candidate diffs by `git add -N .` + whole-tree `git diff`. When the campaign
declares targets, the candidate diff must be scoped to them (plus the
existing exclusion set); undeclared-target callers keep whole-tree behavior
(SWE-bench-style episodes where the deliverable paths are unknown up front).

F-b: the elitism restore applied best_organism.patch_diff RAW — legacy DB
rows carry calc.py-creating hunks, and `git clean -fd` + `git apply`
re-created calc.py at every campaign end (mtime matched the restore second).
Before `git apply`, artifact hunks must be stripped (same helper as
record-time, learning_log.strip_harness_artifact_hunks) and the surviving
patch must touch at least one campaign target — otherwise the restore is
refused with a clear reason instead of applying another campaign's work.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.evolution.learning_log import EvolutionaryLog, EpisodeOrganism
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent, git_diff_including_untracked


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


class TestTargetScopedCandidateDiff(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp_dir.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@test")
        _git(self.repo, "config", "user.name", "test")
        (self.repo / "src").mkdir()
        (self.repo / "src" / "verb_registry.rs").write_text("pub fn old() {}\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "seed")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_diff_scoped_to_declared_targets_excludes_stray_files(self):
        # Stray untracked file OUTSIDE targets (the calc.py immortality shape)
        (self.repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        # Real change INSIDE targets
        (self.repo / "src" / "verb_registry.rs").write_text("pub fn new() {}\n", encoding="utf-8")

        diff = git_diff_including_untracked(self.repo, targets=["src/verb_registry.rs"])
        self.assertIn("verb_registry.rs", diff)
        self.assertNotIn("calc.py", diff)

    def test_diff_without_targets_keeps_whole_tree_behavior(self):
        (self.repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        diff = git_diff_including_untracked(self.repo)
        self.assertIn("calc.py", diff)


class TestApplyTimePatchSanitization(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp_dir.name)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "test@test")
        _git(self.repo, "config", "user.name", "test")
        (self.repo / "src").mkdir()
        (self.repo / "src" / "verb_registry.rs").write_text("pub fn old() {}\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "seed")

        self.evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")
        self.log_store = LogStore(Path(self.tmp_dir.name) / "fts.db")
        self.supervisor = SupervisorMetaAgent(self.evo_log, self.log_store, NoveltyJudge(stagnation_threshold=0.90))
        self.kernel = MagicMock()
        self.kernel._cwd = str(self.repo)
        self.kernel.verbs = {"patch": "patch usage", "exec": "exec usage"}

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_restore_strips_calc_hunk_applies_target_hunk(self):
        """Legacy-style worker: the episode diff creates calc.py AND modifies
        src/verb_registry.rs. After the campaign, the restore must apply the
        target change and must NOT recreate calc.py."""

        def worker(**kwargs):
            (self.repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (self.repo / "src" / "verb_registry.rs").write_text("pub fn new() {}\n", encoding="utf-8")
            return {
                "status": "DONE",
                "messages": [{"role": "assistant", "content": "```python\nk.patch('src/verb_registry.rs', ...)\n```"}],
                "receipts": [],
                "usage": {"total_tokens": 10},
            }

        with patch("grounded_kernel.evolution.supervisor.run_agent_loop", side_effect=worker):
            res = self.supervisor.evolve_solution(
                k=self.kernel,
                task_id="track_restore_scoped",
                problem_statement="fix verb_registry",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (True, 1, 1, "ok"),
                target_files=["src/verb_registry.rs"],
            )
        self.assertEqual(res["status"], "RESOLVED")
        self.assertEqual(
            (self.repo / "src" / "verb_registry.rs").read_text(encoding="utf-8"),
            "pub fn new() {}\n",
        )
        self.assertFalse((self.repo / "calc.py").exists(), "elitism restore re-created the stray calc.py")

    def test_restore_refused_when_patch_touches_no_campaign_target(self):
        """A best organism whose surviving patch touches no campaign target is
        not this campaign's work: refuse the restore with a clear reason
        instead of applying it."""

        def worker(**kwargs):
            (self.repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            return {
                "status": "DONE",
                "messages": [{"role": "assistant", "content": "```python\nk.write('calc.py', ...)\n```"}],
                "receipts": [],
                "usage": {"total_tokens": 10},
            }

        with patch("grounded_kernel.evolution.supervisor.run_agent_loop", side_effect=worker):
            res = self.supervisor.evolve_solution(
                k=self.kernel,
                task_id="track_restore_refused",
                problem_statement="fix verb_registry",
                max_generations=1,
                turns_per_generation=2,
                verify_fn=lambda: (True, 1, 1, "ok"),
                target_files=["src/verb_registry.rs"],
            )
        # With F-a scoping the calc.py-only diff never becomes a candidate at
        # all: nothing is recorded, nothing is eligible to restore. (The
        # campaign-level verdict for a green gate with zero scoped diff is
        # pre-existing resolution semantics, out of scope for F-a/F-b.)
        self.assertNotIn("calc.py", res.get("patch_diff") or "")
        orgs = self.evo_log.get_task_population("track_restore_refused")
        self.assertTrue(orgs, "expected at least one recorded generation")
        for o in orgs:
            self.assertNotIn("calc.py", o.patch_diff or "")
        # And the restore path never recreated the stray via git apply:
        # calc.py on disk is the worker's own write, not a restore artifact —
        # verify indirectly: no organism patch could have produced it.
        self.assertTrue(all(not (o.patch_diff or "").strip() for o in orgs))


if __name__ == "__main__":
    unittest.main()
