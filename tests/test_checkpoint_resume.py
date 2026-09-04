"""Tests for GKH Episode State Persistence and Resumption (Q13)."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.checkpoint import (
    CHECKPOINT_CONTRACT_VERSION,
    CheckpointError,
    CheckpointIncompatibleError,
    CheckpointManager,
    EpisodeCheckpoint,
)
from grounded_kernel.driver import run_agent_loop
from grounded_kernel.kernel import Kernel
from grounded_kernel.llm import LLMResult
from grounded_kernel.pipeline import HandoffManifest, run_gkh_pipeline


class TestEpisodeCheckpointContract(unittest.TestCase):
    """Contract verification: version enforcement, atomic durability, and loud failures."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_checkpoint_contract_version_incompatible_fails_loudly(self):
        """Incompatible or stale schema version must raise CheckpointIncompatibleError and NEVER silently restart."""
        bad_data = {
            "version": 999,
            "campaign_id": "camp_bad_ver",
            "phase": "MUTATOR",
            "turn": 3,
            "spec_path": "spec.md",
            "verify_cmd": "cargo test",
            "targets": ["src/lib.rs"],
            "cwd": str(self.root),
            "manifest": {"task_id": "task1", "spec_path": "spec.md", "verify_cmd": "cargo test", "targets": ["src/lib.rs"]},
        }
        with self.assertRaises(CheckpointIncompatibleError) as ctx:
            EpisodeCheckpoint.from_dict(bad_data)
        self.assertIn("Incompatible checkpoint version: 999", str(ctx.exception))

        # Test from_json / load
        bad_file = self.root / "bad_ver.json"
        bad_file.write_text(json.dumps(bad_data), encoding="utf-8")
        with self.assertRaises(CheckpointIncompatibleError):
            EpisodeCheckpoint.load(bad_file)

    def test_checkpoint_missing_required_fields_fails_loudly(self):
        """Missing mandatory fields raises CheckpointError."""
        incomplete_data = {
            "version": CHECKPOINT_CONTRACT_VERSION,
            "campaign_id": "camp_missing",
            "phase": "MUTATOR",
            # missing turn, spec_path, verify_cmd, etc.
        }
        with self.assertRaises(CheckpointError) as ctx:
            EpisodeCheckpoint.from_dict(incomplete_data)
        self.assertIn("missing required fields", str(ctx.exception))

    def test_atomic_persistence_and_roundtrip(self):
        """Atomic write flushes to disk and roundtrips without temporary artifacts."""
        mgr = CheckpointManager("camp_atomic_test", cwd=self.root)
        manifest_dict = {
            "task_id": "task_atomic",
            "spec_path": "spec.md",
            "verify_cmd": "pytest",
            "targets": ["src/mod.py"],
        }
        messages = [
            {"role": "system", "content": "You are GKH"},
            {"role": "user", "content": "Investigate bug"},
            {"role": "assistant", "content": "k.read('src/mod.py')"},
        ]
        receipts = [
            {"argv": ["pytest"], "returncode": 1, "duration_ms": 42},
        ]

        cp = mgr.checkpoint_turn(
            phase="INVESTIGATOR",
            turn=2,
            spec_path="spec.md",
            verify_cmd="pytest",
            targets=["src/mod.py"],
            manifest=manifest_dict,
            messages=messages,
            receipts=receipts,
            metadata={"generation": 1},
        )

        self.assertTrue(mgr.checkpoint_path.exists())
        # Ensure no dangling tmp files
        tmp_files = list(mgr.checkpoint_dir.glob(".tmp_*"))
        self.assertEqual(len(tmp_files), 0, f"Dangling tmp files found: {tmp_files}")

        # Reload and verify equality
        loaded = EpisodeCheckpoint.load(mgr.checkpoint_path)
        self.assertEqual(loaded.version, CHECKPOINT_CONTRACT_VERSION)
        self.assertEqual(loaded.campaign_id, "camp_atomic_test")
        self.assertEqual(loaded.phase, "INVESTIGATOR")
        self.assertEqual(loaded.turn, 2)
        self.assertEqual(len(loaded.messages), 3)
        self.assertEqual(len(loaded.receipts), 1)
        self.assertEqual(loaded.metadata.get("generation"), 1)

    def test_checkpoint_resolution(self):
        """CheckpointManager resolves campaign IDs and direct file paths."""
        mgr = CheckpointManager("camp_res_test", cwd=self.root)
        mgr.checkpoint_turn(
            phase="DIRECTOR",
            turn=1,
            spec_path="spec.md",
            verify_cmd="cargo test",
            targets=["src/main.rs"],
            manifest={"task_id": "t1", "spec_path": "spec.md", "verify_cmd": "cargo test", "targets": []},
            messages=[],
            receipts=[],
        )

        # Direct path resolution
        resolved_direct = CheckpointManager.resolve_checkpoint_file(str(mgr.checkpoint_path), cwd=self.root)
        self.assertEqual(resolved_direct, mgr.checkpoint_path)

        # Campaign ID resolution
        resolved_id = CheckpointManager.resolve_checkpoint_file("camp_res_test", cwd=self.root)
        self.assertEqual(resolved_id, mgr.checkpoint_path)

        # Non-existent raises FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            CheckpointManager.resolve_checkpoint_file("nonexistent_campaign", cwd=self.root)


class TestPipelineResumptionE2E(unittest.TestCase):
    """End-to-end pipeline resumption tests simulating mid-flight process interruption and continuation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        # Initialize git repo in temporary directory
        os.system(f"git init -q {self.root}")
        os.system(f"cd {self.root} && git config user.email 'test@gkh.org' && git config user.name 'GKH Test'")

        self.target = self.root / "calc.py"
        self.target.write_text("def mul(a, b):\n    return a + b  # Bug\n", encoding="utf-8")

        self.test_file = self.root / "test_calc.py"
        self.test_file.write_text(
            "import unittest\nfrom calc import mul\n\nclass TestCalc(unittest.TestCase):\n    def test_mul(self):\n        self.assertEqual(mul(3, 4), 12)\n",
            encoding="utf-8",
        )
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Initial commit with failing test'")

        self.spec_file = self.root / "spec.md"
        self.spec_file.write_text("# Spec\nFix calc.py to correctly multiply numbers.\n", encoding="utf-8")
        self.verify_cmd = "python3 -m unittest test_calc"

    def tearDown(self):
        self.tmp.cleanup()

    def test_pipeline_interrupted_at_investigator_resumes_cleanly(self):
        """When pipeline is interrupted after Investigator, --resume continues to Mutator and QA without re-running Director."""
        campaign_id = "camp_midflight_investigator"

        # 1. Run director + investigator and write checkpoint (simulating crash before mutator)
        manifest = HandoffManifest(
            task_id="pipe_task",
            spec_path=str(self.spec_file),
            verify_cmd=self.verify_cmd,
            targets=[str(self.target)],
            cwd=str(self.root),
        )
        manifest.fail_first_receipt = "--- FAIL-FIRST RECEIPT (CAPTURED) ---\nExit code: 1\nAssertionError: 7 != 12"
        manifest.status = "IN_PROGRESS"

        mgr = CheckpointManager(campaign_id, cwd=self.root)
        cp = mgr.checkpoint_turn(
            phase="MUTATOR",
            turn=0,
            spec_path=str(self.spec_file),
            verify_cmd=self.verify_cmd,
            targets=[str(self.target)],
            manifest=manifest.to_dict(),
            messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "investigation summary"}],
            receipts=[],
        )
        self.assertTrue(mgr.checkpoint_path.exists())

        # 2. Resume pipeline from checkpoint with mock mutator evolution
        def mock_evolve(*args, **kwargs):
            self.target.write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")
            os.system(f"cd {self.root} && git add . && git commit -q -m 'Fixed mul bug'")
            return {"generations": 1, "best_fitness": 1.0}

        with patch("grounded_kernel.evolution.supervisor.SupervisorMetaAgent.evolve_solution_forever", side_effect=mock_evolve):
            resumed_manifest = run_gkh_pipeline(
                cwd=str(self.root),
                resume_from=campaign_id,
                cited_symbols=["mul"],
            )

        self.assertEqual(resumed_manifest.status, "DONE")
        self.assertEqual(resumed_manifest.qa_verdict, "PASS")

        # Check final checkpoint updated to DONE
        final_cp = EpisodeCheckpoint.load(mgr.checkpoint_path)
        self.assertEqual(final_cp.phase, "DONE")

    def test_pipeline_interrupted_at_qa_resumes_directly_to_qa(self):
        """When pipeline is interrupted right before QA, --resume skips Director, Investigator, Mutator."""
        campaign_id = "camp_qa_resume"

        # Fix code in workspace
        self.target.write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Applied fix before QA crash'")

        manifest = HandoffManifest(
            task_id="pipe_qa_task",
            spec_path=str(self.spec_file),
            verify_cmd=self.verify_cmd,
            targets=[str(self.target)],
            cwd=str(self.root),
            fail_first_receipt="--- FAIL-FIRST ---\nrc=1",
            status="IN_PROGRESS",
        )

        mgr = CheckpointManager(campaign_id, cwd=self.root)
        mgr.checkpoint_turn(
            phase="QA",
            turn=0,
            spec_path=str(self.spec_file),
            verify_cmd=self.verify_cmd,
            targets=[str(self.target)],
            manifest=manifest.to_dict(),
            messages=[],
            receipts=[],
        )

        resumed_manifest = run_gkh_pipeline(
            cwd=str(self.root),
            resume_from=campaign_id,
            cited_symbols=["mul"],
        )

        self.assertEqual(resumed_manifest.status, "DONE")
        self.assertEqual(resumed_manifest.qa_verdict, "PASS")


class TestEscalatedBudgetPersistsAcrossResume(unittest.TestCase):
    """C5: a length-truncation-escalated max_tokens must survive a checkpoint +
    resume cycle instead of every new episode re-learning it from GKH_LLM_MAX_TOKENS."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.environ.pop("GKH_LLM_BASE_URL", None)
        os.environ["GKH_LLM_MAX_TOKENS"] = "2048"

        db_path = self.root / "dummy.db"
        db_path.touch()
        atheneum_db = self.root / "atheneum.db"
        atheneum_db.touch()
        self.k = Kernel(
            db=db_path,
            project="dummy",
            cwd=str(self.root),
            atheneum_db=atheneum_db,
            timeout=60,
            gate_timeout=60,
        )

    def tearDown(self):
        os.environ.pop("GKH_LLM_MAX_TOKENS", None)
        self.tmp.cleanup()

    def _mock_complete_truncate_once(self, calls_seen: list):
        """First call: cut off mid-thought (finish_reason=length). Second
        call onward: DONE. Mirrors driver.py's own truncation-escalation
        fixture behavior in tests/test_driver.py without needing an HTTP
        server, since this test only cares about the max_tokens value
        the driver sends on each call, not the transport."""
        def _fake_complete(messages, max_tokens=None, temperature=None, tools=None, tool_choice=None, reasoning_effort=None, **kwargs):
            calls_seen.append(max_tokens)
            if len(calls_seen) == 1:
                return LLMResult("<thought>\nStill reasoning and got cut off here", None, {}, finish_reason="length")
            return LLMResult("Done reasoning.\nDONE", None, {})
        return _fake_complete

    def test_escalated_max_tokens_survives_checkpoint_and_resume(self):
        first_calls_seen: list = []
        with patch("grounded_kernel.driver.complete", side_effect=self._mock_complete_truncate_once(first_calls_seen)):
            interrupted = run_agent_loop(
                self.k,
                "solve the bug",
                max_turns=1,
                audit_on_done=False,
            )

        # Turn 1 hit the token limit mid-thought: driver.py doubles max_tokens
        # (2048 -> 4096) for the *next* turn, but max_turns=1 ends the episode
        # right there - simulating an interrupted/crashed episode mid-escalation.
        self.assertEqual(interrupted["status"], "max_turns_exhausted")
        self.assertEqual(interrupted["max_tokens"], 4096)

        mgr = CheckpointManager("camp_budget_persist", cwd=self.root)
        mgr.checkpoint_turn(
            phase="MUTATOR",
            turn=1,
            spec_path="spec.md",
            verify_cmd="pytest",
            targets=["src/mod.py"],
            manifest={"task_id": "t1", "spec_path": "spec.md", "verify_cmd": "pytest", "targets": []},
            messages=interrupted["messages"],
            receipts=interrupted["receipts"],
            max_tokens=interrupted["max_tokens"],
        )

        loaded = EpisodeCheckpoint.load(mgr.checkpoint_path)
        restored_max_tokens = loaded.metadata.get("llm_max_tokens")
        self.assertEqual(restored_max_tokens, 4096, f"escalated budget was not persisted in checkpoint metadata: {loaded.metadata}")

        # Resume: a fresh episode must start at the restored budget, not fall
        # back to the GKH_LLM_MAX_TOKENS default (2048) it started at above.
        resumed_calls_seen: list = []
        with patch("grounded_kernel.driver.complete", side_effect=self._mock_complete_truncate_once(resumed_calls_seen)):
            resumed = run_agent_loop(
                self.k,
                "solve the bug",
                max_turns=3,
                max_tokens=restored_max_tokens,
                start_turn=loaded.turn,
                initial_messages=loaded.messages,
                initial_receipts=loaded.receipts,
                audit_on_done=False,
            )

        self.assertEqual(resumed_calls_seen[0], 4096, f"resumed episode did not inherit the escalated budget: {resumed_calls_seen}")


if __name__ == "__main__":
    unittest.main()
