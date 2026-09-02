"""F-d detector (2026-09-02 d1 campaign forensics): the worker episode prompt
carried the spec as a bare path ("Implement changes according to spec
conductor/tracks/.../spec.md") and the live model never opened it (40 source
reads, zero spec reads). _build_generation_prompt must inline the spec
file's content (bounded, with an explicit truncation marker) under the
PROBLEM STATEMENT section when the spec path exists and is readable, and
degrade honestly to the path-only form when it is not.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from grounded_kernel.evolution.learning_log import EvolutionaryLog
from grounded_kernel.evolution.log_store import LogStore
from grounded_kernel.evolution.novelty import NoveltyJudge
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent


class TestSpecContentInline(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.supervisor = SupervisorMetaAgent(
            EvolutionaryLog(self.root / "evo.db"),
            LogStore(self.root / "fts.db"),
            NoveltyJudge(stagnation_threshold=0.90),
        )
        self.spec = self.root / "conductor" / "tracks" / "t1" / "spec.md"
        self.spec.parent.mkdir(parents=True)
        self.spec.write_text(
            "# Spec — verb_registry\n\n## Goal\nPort verb dispatch to src/verb_registry.rs.\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _build(self, spec_path, workspace_root=None):
        return self.supervisor._build_generation_prompt(
            problem_statement=f"Implement changes according to spec {spec_path}",
            generation=1,
            max_generations=3,
            turns_per_gen=4,
            lineage_context="",
            workspace_root=workspace_root,
        )

    def test_spec_content_inlined_under_problem_statement(self):
        prompt = self._build("conductor/tracks/t1/spec.md", workspace_root=str(self.root))
        self.assertIn("Implement changes according to spec conductor/tracks/t1/spec.md", prompt)
        self.assertIn("Port verb dispatch to src/verb_registry.rs", prompt)
        self.assertLess(prompt.index("PROBLEM STATEMENT"), prompt.index("Port verb dispatch"))

    def test_long_spec_is_capped_with_truncation_marker(self):
        self.spec.write_text("# Spec\n" + "line of spec body\n" * 500, encoding="utf-8")
        prompt = self._build("conductor/tracks/t1/spec.md", workspace_root=str(self.root))
        self.assertIn("spec truncated", prompt.lower())
        self.assertNotIn("line of spec body\n" * 200, prompt, "spec body must be capped well below 500 lines")

    def test_missing_spec_degrades_to_path_only_honestly(self):
        prompt = self._build("conductor/tracks/ghost/spec.md", workspace_root=str(self.root))
        self.assertIn("Implement changes according to spec conductor/tracks/ghost/spec.md", prompt)
        self.assertNotIn("SPEC CONTENT", prompt)

    def test_no_spec_path_keeps_current_form(self):
        prompt = self.supervisor._build_generation_prompt(
            problem_statement="Fix the bug",
            generation=1, max_generations=3, turns_per_gen=4, lineage_context="",
        )
        self.assertNotIn("SPEC CONTENT", prompt)


if __name__ == "__main__":
    unittest.main()
