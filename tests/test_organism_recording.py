"""0b detector (2026-09-02 transcript forensics, gen_001.jsonl user msg 2):
organisms must not RECORD harness telemetry as targets or patch content.

The episode diff capture included data/traces/, data/episodes/ and
data/harness_health/ artifacts; those were persisted into target_files and
patch_diff, and later leaked into other campaigns' lineage prompts. The
record path (EvolutionaryLog.add_organism) must strip harness-artifact
targets and sanitize patch_diff (telemetry-only hunks dropped; a patch that
is entirely telemetry is refused, i.e. stored empty).
"""

import tempfile
import unittest
from pathlib import Path

from grounded_kernel.evolution.learning_log import EpisodeOrganism, EvolutionaryLog

TRACE_ONLY_DIFF = (
    "diff --git a/data/traces/track_phase2d_verb_registry_turn_3.json b/data/traces/track_phase2d_verb_registry_turn_3.json\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/data/traces/track_phase2d_verb_registry_turn_3.json\n"
    "@@ +1 {\"role\":\"assistant\",\"content\":\"<thought>calc battery</thought>\"}\n"
)

MIXED_DIFF = (
    "diff --git a/src/verb_registry.rs b/src/verb_registry.rs\n"
    "--- a/src/verb_registry.rs\n"
    "+++ b/src/verb_registry.rs\n"
    "@@ -1 +1 @@\n-old\n+new\n"
    "diff --git a/data/harness_health/snap_1788349134.json b/data/harness_health/snap_1788349134.json\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/data/harness_health/snap_1788349134.json\n"
    "@@ +1 {\"heap\": 12345}\n"
)


class TestOrganismRecordingHygiene(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.evo_log = EvolutionaryLog(Path(self.tmp_dir.name) / "evo.db")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_harness_artifacts_stripped_from_target_files(self):
        org = EpisodeOrganism(
            task_id="track_y",
            iteration=1,
            target_files=[
                "src/verb_registry.rs",
                "data/traces/turn_3.json",
                "data/episodes/campaign_track_phase2d_verb_registry_1788349134.json",
                "data/harness_health/snap.json",
                "__pycache__/verb_registry.cpython-314.pyc",
            ],
        )
        self.evo_log.add_organism(org)
        stored = self.evo_log.get_organism(org.id)
        self.assertEqual(stored.target_files, ["src/verb_registry.rs"])

    def test_telemetry_only_patch_diff_is_refused(self):
        org = EpisodeOrganism(
            task_id="track_y", iteration=1, patch_diff=TRACE_ONLY_DIFF
        )
        self.evo_log.add_organism(org)
        stored = self.evo_log.get_organism(org.id)
        self.assertEqual(stored.patch_diff.strip(), "")

    def test_mixed_patch_diff_drops_telemetry_hunk_keeps_source_hunk(self):
        org = EpisodeOrganism(task_id="track_y", iteration=1, patch_diff=MIXED_DIFF)
        self.evo_log.add_organism(org)
        stored = self.evo_log.get_organism(org.id)
        self.assertIn("src/verb_registry.rs", stored.patch_diff)
        self.assertNotIn("data/harness_health", stored.patch_diff)
        self.assertNotIn("heap", stored.patch_diff)

    def test_clean_organism_is_untouched(self):
        clean_diff = (
            "diff --git a/src/verb_registry.rs b/src/verb_registry.rs\n"
            "--- a/src/verb_registry.rs\n+++ b/src/verb_registry.rs\n@@ -1 +1 @@\n-old\n+new\n"
        )
        org = EpisodeOrganism(
            task_id="track_y", iteration=1,
            target_files=["src/verb_registry.rs", "tests/test_verb_registry.rs"],
            patch_diff=clean_diff,
        )
        self.evo_log.add_organism(org)
        stored = self.evo_log.get_organism(org.id)
        self.assertEqual(stored.target_files, ["src/verb_registry.rs", "tests/test_verb_registry.rs"])
        self.assertEqual(stored.patch_diff, clean_diff)


if __name__ == "__main__":
    unittest.main()
