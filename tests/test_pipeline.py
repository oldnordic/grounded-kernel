"""Tests for GKH Pipeline Spine (P1).

Covers:
- HandoffManifest serialization / deserialization
- Phase episode context resets
- Mandatory fail-first requirement: investigator MUST watch the gate fail before mutations
- End-to-end synthetic task execution producing manifest, fail-first receipt, mutations, and QA receipt
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.pipeline import (
    HandoffManifest,
    run_director_phase,
    run_investigator_phase,
    run_mutator_phase,
    run_gkh_pipeline,
    load_phase_template,
    _provision_magellan_db,
)
from grounded_kernel.qa import QAVerdict
from grounded_kernel.kernel import VERBS


class TestPipelineSpine(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        os.system(f"cd {self.root} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'")
        (self.root / "README.md").write_text("# Test Repo\n", encoding="utf-8")
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Initial commit'")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_manifest_serialization(self):
        manifest = HandoffManifest(
            task_id="task_1",
            spec_path="spec.md",
            verify_cmd="cargo test",
            targets=["src/lib.rs"],
            cwd=str(self.root),
        )
        json_data = manifest.to_json()
        restored = HandoffManifest.from_json(json_data)
        self.assertEqual(restored.task_id, "task_1")
        self.assertEqual(restored.targets, ["src/lib.rs"])

    def test_investigator_rejects_already_passing_gate(self):
        """MANDATORY: Gate must be watched failing before work starts. If it passes initially, raise ValueError! (bug-hunt mode — feature/port allow green TDD starts per the track-types design)"""
        passing_cmd = "python3 -c 'import sys; sys.exit(0)'"
        manifest = HandoffManifest(
            task_id="premature_pass",
            spec_path="spec.md",
            verify_cmd=passing_cmd,
            targets=["dummy.py"],
            cwd=str(self.root),
            track_type="bug-hunt",
        )
        with self.assertRaises(ValueError) as ctx:
            run_investigator_phase(manifest, auto_scaffold=False)
        self.assertIn("Gate must be watched failing before work starts", str(ctx.exception))

    def test_investigator_records_fail_first_receipt(self):
        """Investigator runs failing verify_cmd and captures stderr/stdout in manifest.fail_first_receipt."""
        failing_cmd = "python3 -c 'import sys; sys.stderr.write(\"FAIL_FIRST_ERROR\\n\"); sys.exit(1)'"
        manifest = HandoffManifest(
            task_id="failing_gate",
            spec_path="spec.md",
            verify_cmd=failing_cmd,
            targets=["dummy.py"],
            cwd=str(self.root),
        )
        updated = run_investigator_phase(manifest, auto_scaffold=False)
        self.assertIsNotNone(updated.fail_first_receipt)
        self.assertIn("FAIL_FIRST_ERROR", updated.fail_first_receipt)

    def test_investigator_records_repo_derived_scope_contract(self):
        """Investigator freezes .gitignore and baseline untracked files before mutation."""
        (self.root / ".gitignore").write_text("data/traces/\n*.pyc\n", encoding="utf-8")
        (self.root / "calc.py").write_text("scratch before campaign\n", encoding="utf-8")
        manifest = HandoffManifest(
            task_id="scope_contract",
            spec_path="spec.md",
            verify_cmd="python3 -c 'import sys; sys.exit(1)'",
            targets=["dummy.py"],
            cwd=str(self.root),
        )

        updated = run_investigator_phase(manifest, auto_scaffold=False)

        self.assertEqual(updated.scope_contract["targets"], ["dummy.py"])
        self.assertIn("data/traces/", updated.scope_contract["gitignore_patterns"])
        self.assertIn("*.pyc", updated.scope_contract["gitignore_patterns"])
        self.assertIn("calc.py", updated.scope_contract["baseline_untracked"])

    def test_e2e_synthetic_pipeline_run(self):
        """End-to-end synthetic task: Director -> Investigator -> Mutator -> QA."""
        target = self.root / "toy_calc.py"
        target.write_text("def add(a, b):\n    return a - b  # Bug\n", encoding="utf-8")

        test_file = self.root / "test_toy.py"
        test_file.write_text(
            "import unittest\nfrom toy_calc import add\n\nclass TestToy(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Add failing test'")

        verify_cmd = "python3 -m unittest test_toy"
        spec_file = self.root / "spec.md"
        spec_file.write_text("# Spec\nFix toy_calc.py to correctly add numbers.\n", encoding="utf-8")

        # Mock supervisor evolution to simulate fixing the bug during mutator phase
        def mock_evolve(*args, **kwargs):
            target.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            os.system(f"cd {self.root} && git add . && git commit -q -m 'Fixed bug'")
            return {"generations": 1, "best_fitness": 1.0}

        with patch("grounded_kernel.evolution.supervisor.SupervisorMetaAgent.evolve_solution_forever", side_effect=mock_evolve):
            manifest = run_gkh_pipeline(
                spec_path=str(spec_file),
                verify_cmd=verify_cmd,
                targets=[str(target)],
                cwd=str(self.root),
                max_iterations=1,
                cited_symbols=["add"],
            )

        self.assertEqual(manifest.status, "DONE")
        self.assertEqual(manifest.qa_verdict, "PASS")
        self.assertIsNotNone(manifest.fail_first_receipt)
        self.assertTrue(Path(manifest.receipt_path).exists())
        self.assertTrue((self.root / "handoff_manifest.json").exists())


class TestProvisionMagellanDb(unittest.TestCase):
    """gkh-rust ran an entire campaign with k.investigate() silently degraded to
    a native AST scan because no magellan index was ever provisioned - real
    graph-backed lookup was available and unused purely from a missing setup
    step (found live, 2026-08-27). This must self-provision instead of only
    ever falling back to an empty placeholder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo_root = Path(self.tmp.name) / "repo"
        self.repo_root.mkdir()
        self.target_db = Path(self.tmp.name) / "target.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_magellan_binary_fails_open_without_touching_subprocess(self):
        with patch("shutil.which", return_value=None), \
             patch("grounded_kernel.pipeline.run_command") as mock_run:
            ok = _provision_magellan_db(self.repo_root, self.target_db, timeout_seconds=1)
        self.assertFalse(ok)
        mock_run.assert_not_called()
        self.assertFalse(self.target_db.exists())

    def test_daemon_never_produces_the_file_fails_open_within_bound(self):
        with patch("shutil.which", return_value="/usr/bin/magellan"), \
             patch("grounded_kernel.pipeline.run_command") as mock_run:
            mock_run.return_value = None  # daemon dispatch "succeeds" but never writes the file
            ok = _provision_magellan_db(self.repo_root, self.target_db, timeout_seconds=1)
        self.assertFalse(ok)
        self.assertFalse(self.target_db.exists())

    def test_successful_provision_returns_true_once_db_appears(self):
        def fake_run(argv, cwd, timeout):
            if argv[1] == "watch":
                self.target_db.parent.mkdir(parents=True, exist_ok=True)
                self.target_db.write_text("fake sqlite content")
            return None

        with patch("shutil.which", return_value="/usr/bin/magellan"), \
             patch("grounded_kernel.pipeline.run_command", side_effect=fake_run):
            ok = _provision_magellan_db(self.repo_root, self.target_db, timeout_seconds=5)
        self.assertTrue(ok)
        self.assertTrue(self.target_db.exists())


class TestPhasePromptVerbSignatures(unittest.TestCase):
    """A live model guessed k.read(start_line=...) and hit TypeErrors because
    the pipeline phase templates (director/investigator/mutator/qa.md) never
    told it the real sandbox verb signatures. load_phase_template() must
    append the exact kernel.VERBS signature for every verb it scopes to a
    phase, never a hand-copied paraphrase."""

    def test_mutator_phase_prompt_contains_exact_kread_signature(self):
        prompt = load_phase_template("mutator")
        self.assertIn(VERBS["read"], prompt)

    def test_each_phase_prompt_contains_its_scoped_verb_signatures(self):
        from grounded_kernel.tool_schemas import PHASE_VERBS

        for phase_name, phase_key in (
            ("director", "DIRECTOR"),
            ("investigator", "INVESTIGATOR"),
            ("mutator", "MUTATOR"),
            ("qa", "QA"),
        ):
            prompt = load_phase_template(phase_name)
            for verb in PHASE_VERBS[phase_key]:
                self.assertIn(
                    VERBS[verb], prompt,
                    f"{phase_name}.md phase prompt missing exact signature for verb '{verb}'",
                )


if __name__ == "__main__":
    unittest.main()
