import os
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.evolution.gate import EvolutionGate
from grounded_kernel.evolution.mutator import MutationCandidate
from grounded_kernel.kernel import connect


class TestEvolutionGateCandidateExecution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kernel = connect(None, cwd=str(self.root), atheneum_db=str(self.root / "atheneum.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_broken_plugin_verb_is_rejected(self):
        candidate = MutationCandidate(
            target_name="broken_plugin",
            target_type="plugin",
            original_content="",
            mutated_content=(
                "def manifest():\n"
                "    return {'name': 'broken', 'purpose': 'broken candidate'}\n\n"
                "VERBS = {'explode': 'explode() -> raises'}\n\n"
                "def explode(ctx, budget=400):\n"
                "    return 1 / 0\n"
            ),
            reflection_notes="broken verb must not pass",
            ast_valid=True,
            metadata={},
        )

        verdict = EvolutionGate.evaluate_candidate(
            self.kernel,
            candidate,
            baseline_fitness=0.4,
            eval_tasks=[{"verb": "explode", "args": {}}],
        )

        self.assertEqual(verdict.verdict, "REJECTED")
        self.assertTrue(any("division by zero" in r for r in verdict.reasons), verdict.reasons)

    def test_plugin_verb_must_return_kernel_response(self):
        candidate = MutationCandidate(
            target_name="bad_response_plugin",
            target_type="plugin",
            original_content="",
            mutated_content=(
                "def manifest():\n"
                "    return {'name': 'bad_response', 'purpose': 'bad response candidate'}\n\n"
                "VERBS = {'answer': 'answer() -> int'}\n\n"
                "def answer(ctx, budget=400):\n"
                "    return 42\n"
            ),
            reflection_notes="plugin output must flow through ctx.respond",
            ast_valid=True,
            metadata={},
        )

        verdict = EvolutionGate.evaluate_candidate(
            self.kernel,
            candidate,
            baseline_fitness=0.4,
            eval_tasks=[{"verb": "answer", "args": {}}],
        )

        self.assertEqual(verdict.verdict, "REJECTED")
        self.assertTrue(any("Response" in r for r in verdict.reasons), verdict.reasons)

    def test_unknown_mutated_skill_verb_is_rejected(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        atheneum = bin_dir / "atheneum"
        stored_skill = (
            '{"items":[{"data":{"content":"'
            "{\\\"name\\\":\\\"existing_skill\\\",\\\"status\\\":\\\"verified\\\","
            "\\\"recipe\\\":[{\\\"verb\\\":\\\"status\\\",\\\"args\\\":{}}]}"
            '"}}]}'
        )
        atheneum.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "if 'memory-get' in sys.argv:\n"
            f"    print({stored_skill!r})\n"
            "elif 'memory-store' in sys.argv:\n"
            "    print('{\"stored\": true}')\n"
            "else:\n"
            "    print('{}')\n",
            encoding="utf-8",
        )
        atheneum.chmod(0o755)
        self.kernel._atheneum_db.touch()
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_path}"
        self.addCleanup(lambda: os.environ.__setitem__("PATH", old_path))

        candidate = MutationCandidate(
            target_name="existing_skill",
            target_type="skill",
            original_content='[{"verb": "status", "args": {}}]',
            mutated_content='[{"verb": "not_a_real_kernel_verb", "args": {}}]',
            reflection_notes="candidate recipe must be validated directly",
            ast_valid=True,
            metadata={},
        )

        verdict = EvolutionGate.evaluate_candidate(
            self.kernel,
            candidate,
            baseline_fitness=0.4,
            eval_tasks=[{"task": "validate recipe"}],
        )

        self.assertEqual(verdict.verdict, "REJECTED")
        self.assertTrue(any("not_a_real_kernel_verb" in r for r in verdict.reasons), verdict.reasons)


if __name__ == "__main__":
    unittest.main()
