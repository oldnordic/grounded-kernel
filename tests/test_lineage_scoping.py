"""Fail-first detector: lineage recall must be scoped to the campaign's
repo/task family (gkh-rust phase2d poisoning, 2026-09-02).

Live evidence: a toy 'gkh_<epoch>' calc.py organism (written by unit tests
into the global evolution DB — see test_evolution_isolation.py) leaked into a
Rust port campaign's "## LINEAGE MEMORY & LESSONS LEARNED" via the
same_target_as graph walk. The model then read/wrote calc.py instead of the
port targets (organisms with target_files=["calc.py", ...] in a campaign
whose track targets were src/verb_registry.rs).
"""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog, LearningLogView


class TestLineageRecallScoping(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_cross_repo_recall_does_not_leak_toy_calc_lessons(self):
        # (a) Toy unit-test campaign organism (task_id shape 'gkh_<epoch>')
        # with a reflection about calc.py.
        toy = EpisodeOrganism(
            task_id="gkh_1700000001",
            iteration=1,
            target_files=["calc.py"],
            fitness=0.3,
            status="failed",
            reflection="calc.py lesson: add() was subtracting",
        )
        self.evo_log.add_organism(toy)

        # (b) A real organism from a different track with disjoint targets.
        other_track = EpisodeOrganism(
            task_id="track_x",
            iteration=1,
            target_files=["src/unrelated.rs"],
            fitness=0.4,
            status="failed",
            reflection="track_x lesson about something else entirely",
        )
        self.evo_log.add_organism(other_track)

        # The current campaign's own first generation: it already wandered to
        # calc.py once (live evidence), which is exactly how the same_target_as
        # edge to the toy organism forms.
        ancestor = EpisodeOrganism(
            task_id="track_y",
            iteration=1,
            target_files=["src/verb_registry.rs", "calc.py"],
            fitness=0.3,
            status="failed",
            reflection="verb_registry attempt 1 failed",
        )
        self.evo_log.add_organism(ancestor)

        view = LearningLogView(self.evo_log)
        rendered = view.render_context(
            "track_y",
            current_parent_id=ancestor.id,
            campaign_targets=["src/verb_registry.rs"],
        )
        self.assertNotIn("calc", rendered, f"cross-repo toy lineage leaked into campaign context:\n{rendered}")
        self.assertNotIn("unrelated.rs", rendered, f"disjoint-target lineage leaked:\n{rendered}")

    def test_same_family_lineage_still_recalled(self):
        """No over-scoping: the campaign's own lineage and genuinely related
        organisms (shared targets, real task ids) must still render."""
        own_parent = EpisodeOrganism(
            task_id="track_y",
            iteration=1,
            target_files=["src/verb_registry.rs"],
            fitness=0.4,
            status="failed",
            reflection="track_y attempt 1: wrong registry key",
        )
        self.evo_log.add_organism(own_parent)
        related_same_family = EpisodeOrganism(
            task_id="track_x",
            iteration=1,
            target_files=["src/verb_registry.rs"],
            fitness=0.5,
            status="failed",
            reflection="track_x found the registry dispatch table",
        )
        self.evo_log.add_organism(related_same_family)

        view = LearningLogView(self.evo_log)
        rendered = view.render_context(
            "track_y",
            current_parent_id=own_parent.id,
            campaign_targets=["src/verb_registry.rs"],
        )
        self.assertIn("verb_registry.rs", rendered)
        self.assertIn("wrong registry key", rendered)
        self.assertIn("registry dispatch table", rendered)


if __name__ == "__main__":
    unittest.main()
