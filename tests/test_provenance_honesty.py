"""Regression tests: receipts, ledgers, and manifests never contain
fabricated provenance (honesty remediation phase H2).

Covers:
- efficiency receipts: missing per-direction token telemetry is reported as
  unavailable, never estimated (the deleted 80/20 fabrication).
- results.tsv ledger: unknown commit is written as "unknown", never the
  sentinel "0000000".
- supervisor.git_get_head_commit: returns None on git failure.
- pipeline mock runs: marked explicitly (mock_run), git_head never faked.
- qa summary audit: mock runs are SKIPPED-mock, and a not-yet-written
  receipt path does not count as evidence.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.efficiency import compute_efficiency_receipt, format_efficiency_report
from grounded_kernel.evolution.learning_log import append_results_tsv
from grounded_kernel.evolution.supervisor import SupervisorMetaAgent
from grounded_kernel.pipeline import HandoffManifest, run_mutator_phase
from grounded_kernel.qa import run_qa_phase


def _make_organisms_db(path: Path, with_split_columns: bool) -> None:
    conn = sqlite3.connect(path)
    try:
        if with_split_columns:
            conn.execute(
                "CREATE TABLE organisms (task_id TEXT, tokens_used INTEGER, "
                "status TEXT, reproduction_passed INTEGER, fitness REAL, "
                "prompt_tokens INTEGER, completion_tokens INTEGER)"
            )
            conn.execute(
                "INSERT INTO organisms VALUES ('camp1', 1000, 'resolved', 1, 0.9, 700, 300)"
            )
        else:
            conn.execute(
                "CREATE TABLE organisms (task_id TEXT, tokens_used INTEGER, "
                "status TEXT, reproduction_passed INTEGER, fitness REAL)"
            )
            conn.execute("INSERT INTO organisms VALUES ('camp1', 1000, 'resolved', 1, 0.9)")
        conn.commit()
    finally:
        conn.close()


class TestEfficiencyHonesty(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_missing_token_split_is_unavailable_not_estimated(self):
        _make_organisms_db(self.base / "evolution_log.db", with_split_columns=False)
        receipt = compute_efficiency_receipt(cwd=self.base)
        self.assertFalse(receipt.token_split_available)
        self.assertIsNone(receipt.completion_share)
        self.assertIsNone(receipt.prompt_mass_per_turn)
        report = format_efficiency_report(receipt)
        self.assertIn("unavailable", report)
        self.assertNotIn("80", report.split("Completion Share")[1].splitlines()[0])

    def test_present_token_split_is_measured(self):
        _make_organisms_db(self.base / "evolution_log.db", with_split_columns=True)
        receipt = compute_efficiency_receipt(cwd=self.base)
        self.assertTrue(receipt.token_split_available)
        self.assertEqual(receipt.prompt_tokens, 700)
        self.assertEqual(receipt.completion_tokens, 300)
        self.assertAlmostEqual(receipt.completion_share, 0.3)


class TestLedgerHonesty(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_tsv_writes_unknown_never_sentinel(self):
        tsv = self.base / "results.tsv"
        append_results_tsv(tsv_path=tsv, commit=None, score=0.5, status="discard", complexity_delta=0, description="d")
        content = tsv.read_text(encoding="utf-8")
        self.assertNotIn("0000000", content)
        row = content.splitlines()[1]
        self.assertEqual(row.split("\t")[0], "unknown")

    def test_head_commit_returns_none_on_git_failure(self):
        head = SupervisorMetaAgent.git_get_head_commit(self.base)
        self.assertIsNone(head)


class TestPipelineMockHonesty(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_mock_mutation_phase_marks_mock_and_never_fakes_head(self):
        manifest = HandoffManifest(
            task_id="mock-t",
            spec_path="spec.md",
            verify_cmd="true",
            targets=["a.py"],
            fail_first_receipt="fail-first evidence",
            cwd=str(self.base),
        )
        result = run_mutator_phase(manifest, skip_mutations_for_mock=True)
        self.assertTrue(result.mock_run)
        self.assertIsNone(result.git_head)

    def test_qa_mock_run_summary_is_explicitly_skipped(self):
        manifest = HandoffManifest(
            task_id="mock-qa",
            spec_path="spec.md",
            verify_cmd="true",
            targets=[],
            fail_first_receipt="fail-first evidence",
            cwd=str(self.base),
            mock_run=True,
        )
        result = run_qa_phase(manifest)
        receipt_text = Path(result.receipt_path).read_text(encoding="utf-8")
        self.assertIn("SKIPPED (mock run", receipt_text)

    def test_qa_unwritten_receipt_path_is_not_evidence(self):
        manifest = HandoffManifest(
            task_id="real-qa",
            spec_path="spec.md",
            verify_cmd="false",
            targets=[],
            fail_first_receipt="fail-first evidence",
            cwd=str(self.base),
        )
        result = run_qa_phase(manifest)
        receipt_text = Path(result.receipt_path).read_text(encoding="utf-8")
        self.assertIn("FAILED (Missing", receipt_text)


if __name__ == "__main__":
    unittest.main()
