"""Tests for Campaign Data Curation & Training-Corpus Export (Phase 6 / Requirement 7)."""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from grounded_kernel.evolution.export import (
    CandidateTrainingRecord,
    CandidateTelemetry,
    GateVerdicts,
    SCHEMA_VERSION,
    _extract_gate_verdicts,
    export_campaign_training_data,
    extract_candidate_records,
    get_default_training_corpus_dir,
    parse_results_tsv,
)


class TestExportUnit(unittest.TestCase):
    """Unit tests for export schema, gate derivation, and file writing."""

    def test_schema_version_and_directory(self):
        self.assertEqual(SCHEMA_VERSION, "v1")
        expected_dir = Path.home() / ".gkh" / "training-corpus" / "v1"
        self.assertEqual(get_default_training_corpus_dir("v1"), expected_dir)

    def test_extract_gate_verdicts_clean_pass(self):
        verdicts = _extract_gate_verdicts("Ran 10 tests in 0.5s\nOK\n", "resolved", 1.0)
        self.assertTrue(verdicts.anti_cheat_passed)
        self.assertTrue(verdicts.divergence_passed)
        self.assertIsNone(verdicts.divergence_reason)
        self.assertTrue(verdicts.reviewer_passed)
        self.assertIsNone(verdicts.reviewer_reason)

    def test_extract_gate_verdicts_divergence_rejection(self):
        test_out = "Ran 10 tests\nNUMERIC DIVERGENCE GATE REJECTION: Max absolute difference 0.052 > 0.010"
        verdicts = _extract_gate_verdicts(test_out, "failed", 0.0)
        self.assertFalse(verdicts.divergence_passed)
        self.assertEqual(verdicts.divergence_reason, "Max absolute difference 0.052 > 0.010")
        self.assertFalse(verdicts.anti_cheat_passed)
        self.assertTrue(verdicts.reviewer_passed)

    def test_extract_gate_verdicts_reviewer_rejection(self):
        test_out = "Ran 10 tests\nBLIND REVIEWER GATE REJECTION: Claimed tests passed but log shows 1 failed"
        verdicts = _extract_gate_verdicts(test_out, "failed", 0.0)
        self.assertFalse(verdicts.reviewer_passed)
        self.assertEqual(verdicts.reviewer_reason, "Claimed tests passed but log shows 1 failed")
        self.assertFalse(verdicts.anti_cheat_passed)
        self.assertTrue(verdicts.divergence_passed)

    def test_extract_gate_verdicts_anti_cheat_floor(self):
        test_out = "GATE VIOLATION: Banned pattern 'import mock' detected"
        verdicts = _extract_gate_verdicts(test_out, "failed", 0.0)
        self.assertFalse(verdicts.anti_cheat_passed)

    def test_export_roundtrip_synthetic(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            db_path = tmppath / "test_evolution.db"
            tsv_path = tmppath / "results.tsv"
            out_dir = tmppath / "training-corpus" / "v1"

            # Create SQLite DB
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute("""
                    CREATE TABLE organisms (
                        id TEXT PRIMARY KEY,
                        parent_id TEXT,
                        task_id TEXT,
                        iteration INTEGER,
                        strategy_summary TEXT,
                        target_files TEXT,
                        reproduction_code TEXT,
                        reproduction_passed INTEGER,
                        patch_diff TEXT,
                        test_output TEXT,
                        fitness REAL,
                        status TEXT,
                        reflection TEXT,
                        tokens_used INTEGER,
                        created_at TEXT,
                        recall_calls INTEGER,
                        recall_tokens_injected INTEGER,
                        prompt_tokens INTEGER,
                        completion_tokens INTEGER,
                        driver_recall_calls INTEGER,
                        model_recall_calls INTEGER,
                        recall_empty_calls INTEGER,
                        mandates_injected INTEGER,
                        amnesia_steers INTEGER,
                        route_telemetry TEXT,
                        driver_recall_empty_calls INTEGER,
                        model_recall_empty_calls INTEGER,
                        gcot_interventions TEXT,
                        tool_mode TEXT
                    )
                """)
                # Insert 2 candidates: 1 kept/resolved, 1 rejected/negative
                conn.execute("""
                    INSERT INTO organisms VALUES (
                        'org-1', NULL, 'task_synth_123', 1, 'Fix syntax error',
                        '["core.py"]', 'test()', 0, 'diff --git a/core.py b/core.py\n+x=1',
                        'BLIND REVIEWER GATE REJECTION: Claim contradicted log',
                        0.0, 'failed', 'Discrepancy found', 1200, '2026-09-04T00:00:00Z',
                        1, 100, 1000, 200, 1, 0, 0, 2, 0, '{"rules": {"calls": 1}}', 0, 0, '[]', 'codeblock'
                    )
                """)
                conn.execute("""
                    INSERT INTO organisms VALUES (
                        'org-2', 'org-1', 'task_synth_123', 2, 'Legitimate fix',
                        '["core.py"]', 'test()', 1, 'diff --git a/core.py b/core.py\n+x=2',
                        'Ran 5 tests\nOK',
                        1.0, 'resolved', 'Success', 1500, '2026-09-04T00:01:00Z',
                        0, 0, 1200, 300, 0, 0, 0, 0, 0, '{}', 0, 0, '[]', 'codeblock'
                    )
                """)
                conn.commit()

            # Create TSV
            with open(tsv_path, "w") as f:
                f.write("commit\tscore\tstatus\tcomplexity_delta\tdescription\n")
                f.write("c001\t0.0\tdiscard\t+1\tGen 1: Fix syntax error\n")
                f.write("c002\t1.0\tkeep\t+1\tGen 2: Legitimate fix\n")

            # Run export
            out_file = export_campaign_training_data(
                campaign_id="task_synth_123",
                output_dir=out_dir,
                db_path=db_path,
                tsv_path=tsv_path,
                terminal_status="RESOLVED",
            )

            self.assertIsNotNone(out_file)
            self.assertTrue(out_file.exists())
            self.assertEqual(out_file.name, "task_synth_123.jsonl")

            with open(out_file, "r") as f:
                lines = [json.loads(line) for line in f]

            self.assertEqual(len(lines), 2)

            # Candidate 1: rejected / negative example
            c1 = lines[0]
            self.assertEqual(c1["record_id"], "org-1")
            self.assertEqual(c1["iteration"], 1)
            self.assertEqual(c1["status"], "failed")
            self.assertEqual(c1["outcome"], "discard")
            self.assertFalse(c1["gates"]["reviewer_passed"])
            self.assertIn("Claim contradicted log", c1["gates"]["reviewer_reason"])
            self.assertFalse(c1["gates"]["anti_cheat_passed"])
            self.assertEqual(c1["telemetry"]["tokens_used"], 1200)

            # Candidate 2: resolved / positive example
            c2 = lines[1]
            self.assertEqual(c2["record_id"], "org-2")
            self.assertEqual(c2["iteration"], 2)
            self.assertEqual(c2["status"], "resolved")
            self.assertEqual(c2["outcome"], "keep")
            self.assertTrue(c2["gates"]["anti_cheat_passed"])
            self.assertTrue(c2["gates"]["reviewer_passed"])
            self.assertEqual(c2["fitness"], 1.0)


class TestExportRealRegression(unittest.TestCase):
    """Regression test against real, existing completed campaign data on disk."""

    def test_export_real_campaign_gkh_pipe(self):
        ath_db = Path.home() / ".atheneum" / "evolution_log.db"
        if not ath_db.exists():
            self.skipTest(f"Atheneum evolution DB not found at {ath_db}")

        tsv_path = Path("results.tsv")
        if not tsv_path.exists():
            self.skipTest("results.tsv not found in repo root")

        # Campaign gkh_pipe_1788135978 confirmed in history
        campaign_id = "gkh_pipe_1788135978"

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "v1"
            out_file = export_campaign_training_data(
                campaign_id=campaign_id,
                output_dir=out_dir,
                db_path=ath_db,
                tsv_path=tsv_path,
                terminal_status="UNRESOLVED",
            )

            self.assertIsNotNone(out_file)
            self.assertTrue(out_file.exists())
            self.assertEqual(out_file.name, f"{campaign_id}.jsonl")

            with open(out_file, "r") as f:
                records = [json.loads(line) for line in f]

            # We know from prior inspection that this campaign has 3 iterations
            self.assertEqual(len(records), 3)

            for idx, r in enumerate(records):
                self.assertEqual(r["schema_version"], "v1")
                self.assertEqual(r["campaign_id"], campaign_id)
                self.assertEqual(r["iteration"], idx + 1)
                self.assertEqual(r["status"], "failed")
                self.assertEqual(r["outcome"], "discard")
                self.assertEqual(r["fitness"], 0.3)
                self.assertIn("data/episodes/campaign_gkh_pipe_1788135978_1788135978.json", r["target_files"])
                self.assertGreater(len(r["patch_diff"]), 1000)
                self.assertEqual(r["terminal_campaign_status"], "UNRESOLVED")
                self.assertIn("gates", r)
                self.assertIn("telemetry", r)
                self.assertGreater(r["telemetry"]["tokens_used"], 100000)


if __name__ == "__main__":
    unittest.main()
