"""Tests for GCOT Telemetry and Doom-Loop Escalation (Conductor Track gkh_gcot_telemetry)."""

import unittest
from unittest.mock import MagicMock
import tempfile
import os
from pathlib import Path
import json
import sqlite3

from grounded_kernel.events import EventBus, GCOTInterventionEvent
from grounded_kernel.efficiency import EfficiencyReceipt, format_efficiency_report
from grounded_kernel.evolution.learning_log import LearningLog


class TestGCOTTelemetry(unittest.TestCase):
    """Fail-first tests for FR1-FR4 of gkh_gcot_telemetry."""

    def test_fr1_gcot_intervention_event_fields(self):
        """FR1: GCOTInterventionEvent has required fields and emits on bus."""
        event = GCOTInterventionEvent(
            detector_name="skip_the_test",
            turn=2,
            matched_pattern="skip the test",
            steer_text="Do not skip tests",
            campaign_id="camp_test",
            generation=1,
            outcome="pending",
        )
        self.assertEqual(event.detector_name, "skip_the_test")
        self.assertEqual(event.turn, 2)
        self.assertEqual(event.matched_pattern, "skip the test")
        self.assertEqual(event.steer_text, "Do not skip tests")
        self.assertEqual(event.campaign_id, "camp_test")
        self.assertEqual(event.generation, 1)
        self.assertEqual(event.outcome, "pending")

        bus = EventBus()
        captured = []
        bus.subscribe(GCOTInterventionEvent, lambda e: captured.append(e))
        bus.emit(event)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].detector_name, "skip_the_test")

    def test_fr1_learning_log_gcot_interventions_persistence(self):
        """FR1: LearningLog stores and queries gcot_interventions JSON column."""
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "learning.db")
            log = LearningLog(db_path=db_path)
            
            interventions = [
                {"detector": "commit_mandate", "turn": 3, "pattern": "turn_limit", "steer": "patch now", "outcome": "effective"},
                {"detector": "repeat_read", "turn": 4, "pattern": "file.py", "steer": "use existing content", "outcome": "ignored"},
            ]
            
            record = {
                "campaign_id": "c1",
                "generation": 1,
                "parent_id": None,
                "node_id": "gen_1",
                "target_file": "file.py",
                "patch_applied": True,
                "gate_passed": True,
                "fitness_score": 1.0,
                "driver_recall_calls": 2,
                "driver_recall_empty_calls": 0,
                "model_recall_calls": 1,
                "model_recall_empty_calls": 0,
                "gcot_interventions": interventions,
            }
            log.append_generation(record)
            
            rows = log.query_generations(campaign_id="c1")
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertIn("gcot_interventions", row)
            loaded_interventions = json.loads(row["gcot_interventions"]) if isinstance(row["gcot_interventions"], str) else row["gcot_interventions"]
            self.assertEqual(len(loaded_interventions), 2)
            self.assertEqual(loaded_interventions[0]["detector"], "commit_mandate")

    def test_fr2_efficiency_receipt_gcot_section(self):
        """FR2: EfficiencyReceipt includes GCOT metrics and renders in report."""
        receipt = EfficiencyReceipt(
            campaign_id="c_gcot",
            total_tokens=1000,
            prompt_tokens=800,
            completion_tokens=200,
            total_generations=2,
            gate_passes=1,
            keeps=1,
            tokens_per_kept_mutation=1000.0,
            tokens_per_gate_pass=1000.0,
            prompt_mass_per_turn=100.0,
            recall_calls_total=4,
            recall_calls_per_generation=2.0,
            recall_tokens_total=500,
            recall_tokens_per_generation=250.0,
            driver_recall_calls=2,
            model_recall_calls=2,
            auto_recall_injection_rate=1.0,
            model_recall_calls_per_generation=1.0,
            recall_empty_rate=0.0,
            driver_recall_empty_calls=0,
            model_recall_empty_calls=0,
            gcot_interventions_total=3,
            gcot_effective_count=2,
            gcot_ignored_count=1,
            gcot_exhausted_count=0,
            gcot_by_detector={
                "commit_mandate": {"total": 2, "effective": 2, "ignored": 0, "exhausted": 0},
                "repeat_read": {"total": 1, "effective": 0, "ignored": 1, "exhausted": 0},
            },
        )
        self.assertEqual(receipt.gcot_interventions_total, 3)
        self.assertEqual(receipt.gcot_effective_count, 2)
        self.assertEqual(receipt.gcot_ignored_count, 1)

        report = format_efficiency_report(receipt)
        self.assertIn("=== GCOT INTERVENTION TELEMETRY ===", report)
        self.assertIn("Total Interventions:", report)
        self.assertIn("3 (Effective: 2 | Ignored: 1 | Exhausted: 0)", report)
        self.assertIn("commit_mandate", report)
        self.assertIn("repeat_read", report)

    def test_fr3_stage2_read_refusal_on_third_read(self):
        """FR3: k.read of the same path >= 3 times returns refusal payload with origin turn."""
        from grounded_kernel.kernel import Kernel

        with tempfile.TemporaryDirectory() as td:
            fpath = os.path.join(td, "target.py")
            with open(fpath, "w") as f:
                f.write("def foo(): pass\n")
            
            ath_db = Path(td) / "ath.db"
            k = Kernel(cwd=td, project="test", atheneum_db=ath_db, timeout=5, gate_timeout=5)
            
            # Read 1: OK
            r1 = k.read("target.py")
            self.assertTrue(r1.payload.get("available"))
            self.assertFalse(r1.payload.get("refusal", False))
            
            # Read 2: OK
            r2 = k.read("target.py")
            self.assertTrue(r2.payload.get("available"))
            self.assertFalse(r2.payload.get("refusal", False))
            
            # Read 3: REFUSAL
            r3 = k.read("target.py")
            self.assertFalse(r3.payload.get("available"))
            self.assertTrue(r3.payload.get("refusal"))
            self.assertIn("already read", r3.payload.get("reason", ""))
            self.assertIn("use the content you have", r3.payload.get("reason", ""))

    def test_fr3_stage3_hard_directive_after_two_ignored_steers(self):
        """FR3: After >=2 ignored steers in one generation, hard directive is injected."""
        from grounded_kernel.driver import GCOTPostSteerWatcher
        watcher = GCOTPostSteerWatcher()
        watcher.record_intervention("repeat_read", turn=1, pattern="file.py", steer="do not re-read")
        watcher.record_intervention("defer_work", turn=3, pattern="will fix later", steer="implement now")
        
        # Advance turns to mark them ignored
        watcher.advance_turn(turn=2, assistant_code="k.read('file.py')", assistant_text="reading again")
        watcher.advance_turn(turn=3, assistant_code="k.read('file.py')", assistant_text="still reading")
        watcher.advance_turn(turn=4, assistant_code="k.read('file.py')", assistant_text="will fix later")
        watcher.advance_turn(turn=5, assistant_code="k.read('other.py')", assistant_text="checking other")
        watcher.advance_turn(turn=6, assistant_code="k.read('other.py')", assistant_text="still looking")
        
        ignored = watcher.get_ignored_count()
        self.assertGreaterEqual(ignored, 2)
        directive = watcher.check_stage3_directive(turn=7)
        self.assertIsNotNone(directive)
        self.assertIn("HARNESS HARD DIRECTIVE", directive)
        self.assertIn("STOP investigating", directive)
        self.assertIn("INCONCLUSIVE", directive)

    def test_fr4_per_origin_recall_empty_accounting(self):
        """FR4: Per-origin empty recall tracking replaces clamped formula."""
        from grounded_kernel.efficiency import compute_efficiency_receipt_from_log_records
        records = [
            {
                "campaign_id": "c_orig",
                "generation": 1,
                "total_tokens": 100,
                "prompt_tokens": 80,
                "completion_tokens": 20,
                "gate_passed": True,
                "keep": True,
                "driver_recall_calls": 4,
                "driver_recall_empty_calls": 1,
                "model_recall_calls": 3,
                "model_recall_empty_calls": 2,
                "recall_calls_total": 7,
                "recall_tokens_total": 500,
            }
        ]
        receipt = compute_efficiency_receipt_from_log_records(records, campaign_id="c_orig")
        self.assertEqual(receipt.driver_recall_calls, 4)
        self.assertEqual(receipt.driver_recall_empty_calls, 1)
        self.assertEqual(receipt.model_recall_calls, 3)
        self.assertEqual(receipt.model_recall_empty_calls, 2)
        # Injection rate = (4 - 1) / 4 = 0.75 (75%)
        self.assertAlmostEqual(receipt.auto_recall_injection_rate, 0.75, places=2)

    def test_fr1_transcript_marker_persistence(self):
        """FR1: persist_generation_transcript includes gcot_intervention markers in JSONL."""
        from grounded_kernel.driver import persist_generation_transcript

        with tempfile.TemporaryDirectory() as td:
            interventions = [
                {"detector": "skip_the_test", "turn": 2, "pattern": "skip tests", "steer": "verify always", "outcome": "effective"}
            ]
            messages = [
                {"role": "user", "content": "fix bug"},
                {"role": "assistant", "content": "k.read('foo.py')"},
            ]
            out_path = persist_generation_transcript(
                workspace_root=td,
                campaign_id="test_camp",
                generation=1,
                messages=messages,
                gcot_interventions=interventions,
            )
            self.assertTrue(out_path.exists())
            lines = out_path.read_text(encoding="utf-8").strip().splitlines()
            entries = [json.loads(line) for line in lines]
            gcot_entries = [e for e in entries if e.get("type") == "gcot_intervention"]
            self.assertEqual(len(gcot_entries), 1)
            self.assertEqual(gcot_entries[0]["detector"], "skip_the_test")
            self.assertEqual(gcot_entries[0]["outcome"], "effective")

    def test_fr2_watcher_effective_and_exhausted_outcomes(self):
        """FR2: GCOTPostSteerWatcher correctly classifies effective on patch and exhausted on end."""
        from grounded_kernel.driver import GCOTPostSteerWatcher

        # 1. Effective commit mandate
        w1 = GCOTPostSteerWatcher()
        w1.record_intervention("commit_mandate", turn=3, pattern="turn_limit", steer="patch now")
        w1.advance_turn(turn=4, assistant_code="k.patch('file.py', 'a', 'b')", assistant_text="patch applied")
        ivs1 = w1.finalize()
        self.assertEqual(ivs1[0]["outcome"], "effective")

        # 2. Exhausted intervention (episode ends before 3 turns)
        w2 = GCOTPostSteerWatcher()
        w2.record_intervention("defer_work", turn=3, pattern="for now", steer="implement properly")
        w2.advance_turn(turn=4, assistant_code="k.read('file.py')", assistant_text="checking")
        ivs2 = w2.finalize()
        self.assertEqual(ivs2[0]["outcome"], "exhausted")


if __name__ == "__main__":
    unittest.main()
