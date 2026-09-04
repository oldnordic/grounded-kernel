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
from contextlib import closing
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


class TestPathComponentScopeMatching(unittest.TestCase):
    """0a detector (2026-09-02 transcript forensics, gen_001.jsonl user msg 2):
    scope overlap must compare normalized path components / exact normalized
    paths — never raw substrings. The polluted organism's recorded target
    'data/episodes/campaign_track_phase2d_verb_registry_1788349134.json'
    substring-matches the real target 'src/verb_registry.rs' via
    'verb_registry' but is NOT the same file.
    """

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")
        self.view = LearningLogView(self.evo_log)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_telemetry_episode_path_does_not_match_source_target(self):
        org = EpisodeOrganism(
            task_id="track_phase2d_verb_registry_battery",
            iteration=1,
            target_files=["data/episodes/campaign_track_phase2d_verb_registry_1788349134.json"],
        )
        self.assertFalse(
            self.view._in_recall_scope(org, "track_phase2d_verb_registry", {"src/verb_registry.rs"}),
            "telemetry episode path must not scope-match 'src/verb_registry.rs'",
        )

    def test_normalized_variants_of_same_file_still_match(self):
        """No over-scoping from normalization: the same file written with
        './' prefix, leading slash, or as a bare basename is still family."""
        for variant in ("./src/verb_registry.rs", "/src/verb_registry.rs", "verb_registry.rs"):
            org = EpisodeOrganism(task_id="track_x", iteration=1, target_files=[variant])
            self.assertTrue(
                self.view._in_recall_scope(org, "track_y", {"src/verb_registry.rs"}),
                f"{variant!r} should scope-match 'src/verb_registry.rs'",
            )

    def test_same_directory_component_alone_does_not_match(self):
        """Sharing only a directory component ('src/') is not family."""
        org = EpisodeOrganism(task_id="track_x", iteration=1, target_files=["src/main.rs"])
        self.assertFalse(
            self.view._in_recall_scope(org, "track_y", {"src/verb_registry.rs"}),
        )


class TestFailedPatchRenderSanitization(unittest.TestCase):
    """0c detector (same evidence): the MOST RECENT FAILED PATCH section must
    never inline data/traces|data/episodes|data/harness_health bodies; a
    patch that is entirely telemetry renders as an explicit exclusion marker;
    inlined bodies are capped with a truncation marker.
    """

    TRACE_DIFF = (
        "diff --git a/data/traces/track_phase2d_verb_registry_turn_3.json b/data/traces/track_phase2d_verb_registry_turn_3.json\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/data/traces/track_phase2d_verb_registry_turn_3.json\n"
        + "".join(
            f'@@ +{i} {{"role":"assistant","content":"<thought>calc battery step {i}: try add()</thought>"}}\n'
            for i in range(1, 40)
        )
    )

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "evo.db"
        self.evo_log = EvolutionaryLog(self.db_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _insert_raw_legacy_organism(self, org: EpisodeOrganism) -> None:
        """Insert bypassing add_organism's record-time sanitization: the
        production DB already carries pre-fix rows, so the render path must
        defend itself against them."""
        import json as _json
        import sqlite3 as _sqlite3

        with closing(_sqlite3.connect(self.db_path)) as conn, conn:
            cols = [
                "id", "parent_id", "task_id", "iteration", "strategy_summary",
                "target_files", "reproduction_code", "reproduction_passed",
                "patch_diff", "test_output", "fitness", "status", "reflection",
                "tokens_used", "created_at",
            ]
            conn.execute(
                f"INSERT OR REPLACE INTO organisms ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                (
                    org.id, org.parent_id, org.task_id, org.iteration,
                    org.strategy_summary, _json.dumps(org.target_files),
                    org.reproduction_code, 1 if org.reproduction_passed else 0,
                    org.patch_diff, org.test_output, org.fitness, org.status,
                    org.reflection, org.tokens_used, org.created_at,
                ),
            )

    def test_telemetry_only_patch_renders_as_exclusion_marker(self):
        self._insert_raw_legacy_organism(EpisodeOrganism(
            task_id="track_y", iteration=1, status="failed",
            target_files=["src/verb_registry.rs"],
            patch_diff=self.TRACE_DIFF,
            fitness=0.2,
        ))
        rendered = LearningLogView(self.evo_log).render_context(
            "track_y", campaign_targets=["src/verb_registry.rs"]
        )
        self.assertNotIn("<thought>", rendered)
        self.assertNotIn("data/traces", rendered)
        self.assertIn("patch contained only harness telemetry artifacts", rendered)

    def test_mixed_patch_keeps_source_hunk_drops_telemetry_hunk(self):
        mixed = (
            "diff --git a/src/verb_registry.rs b/src/verb_registry.rs\n"
            "--- a/src/verb_registry.rs\n"
            "+++ b/src/verb_registry.rs\n"
            "@@ -1 +1 @@\n-old\n+new\n"
            + self.TRACE_DIFF
        )
        self._insert_raw_legacy_organism(EpisodeOrganism(
            task_id="track_y", iteration=1, status="failed",
            target_files=["src/verb_registry.rs"],
            patch_diff=mixed,
            fitness=0.2,
        ))
        rendered = LearningLogView(self.evo_log).render_context(
            "track_y", campaign_targets=["src/verb_registry.rs"]
        )
        self.assertNotIn("<thought>", rendered)
        self.assertNotIn("data/traces", rendered)
        self.assertIn("src/verb_registry.rs", rendered)

    def test_long_patch_body_is_capped_with_truncation_marker(self):
        long_diff = (
            "diff --git a/src/verb_registry.rs b/src/verb_registry.rs\n"
            "--- a/src/verb_registry.rs\n+++ b/src/verb_registry.rs\n@@ -1,50 +1,50 @@\n"
            + "".join(f"+line {i} of a very long patch body\n" for i in range(200))
        )
        self._insert_raw_legacy_organism(EpisodeOrganism(
            task_id="track_y", iteration=1, status="failed",
            target_files=["src/verb_registry.rs"],
            patch_diff=long_diff,
            fitness=0.2,
        ))
        rendered = LearningLogView(self.evo_log).render_context(
            "track_y", campaign_targets=["src/verb_registry.rs"]
        )
        self.assertIn("truncated", rendered)
        self.assertNotIn("line 199", rendered)


_LIVE_DB = Path.home() / ".atheneum" / "evolution_log.db"


@unittest.skipUnless(_LIVE_DB.exists(), "global evolution DB absent")
class TestLivePhase2dRenderIsClean(unittest.TestCase):
    """Production-condition verification (read-only): render the phase2d
    campaign context exactly as the supervisor does against the real global
    evolution DB and assert no telemetry/thought/calc leakage remains."""

    def test_live_render_has_no_telemetry_or_calc_leak(self):
        import sqlite3 as _sqlite3

        log = EvolutionaryLog(_LIVE_DB)
        # The mandated supervisor-style render for the campaign family...
        task_ids = ["track_phase2d_verb_registry"]
        # ...plus every real per-iteration task id present in the DB (the
        # live campaign recorded tasks as track_phase2d_verb_registry_iter_N).
        with closing(_sqlite3.connect(f"file:{_LIVE_DB}?mode=ro", uri=True)) as conn:
            rows = conn.execute(
                "SELECT DISTINCT task_id FROM organisms WHERE task_id LIKE 'track_phase2d_verb_registry%'"
            ).fetchall()
        task_ids.extend(r[0] for r in rows if r[0] not in task_ids)
        view = LearningLogView(log)
        for tid in task_ids:
            rendered = view.render_context(
                tid,
                campaign_targets=["src/verb_registry.rs", "src/verbs.rs"],
            )
            print(f"\n=== LIVE RENDER ({tid}) ===")
            print(rendered if rendered.strip() else "(empty — no in-scope lineage)")
            print("=== END LIVE RENDER ===")
            self.assertNotIn("calc", rendered)
            self.assertNotIn("data/traces", rendered)
            self.assertNotIn("<thought>", rendered)


if __name__ == "__main__":
    unittest.main()
