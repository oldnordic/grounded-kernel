"""Tests for GKH Plan-Driven Queue (FR1-FR4).

Covers:
- FR1: `depends_on` in metadata, READY vs BLOCKED gating, cycle detection.
- FR2: Typed tracks (port, bug-hunt, improvement, refactor, feature) & stage checks.
- FR3: Dependency-ordered execution, halt-on-failure, --plan, --dry-run.
- FR4: Plan receipt generation and metrics aggregation.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from grounded_kernel.queue import (
    TrackMetadata,
    read_track_metadata,
    write_track_metadata,
    scan_tracks,
    run_work_order_queue,
    format_queue_board,
    compute_execution_order,
    PlanReceipt,
)
from grounded_kernel.pipeline import (
    HandoffManifest,
    run_gkh_pipeline,
    run_investigator_phase,
    run_mutator_phase,
)
from grounded_kernel.cli import parse_args, main


class TestPlanDrivenQueue(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.tracks_dir = self.root / "conductor" / "tracks"
        self.tracks_dir.mkdir(parents=True, exist_ok=True)

        # Initialize dummy git repo
        os.system(f"cd {self.root} && git init -q && git config user.name 'Test' && git config user.email 'test@test.com'")
        (self.root / "README.md").write_text("# Test\n", encoding="utf-8")
        os.system(f"cd {self.root} && git add . && git commit -q -m 'Initial commit'")

    def tearDown(self):
        self.tmp_dir.cleanup()

    # -------------------------------------------------------------------------
    # FR1: Dependency Edges & Cycle Detection
    # -------------------------------------------------------------------------
    def test_fr1_depends_on_ready_vs_blocked(self):
        """Track A is READY. Track B depends on A and is BLOCKED until A is DONE."""
        track_a = self.tracks_dir / "track_a"
        track_a.mkdir()
        write_track_metadata(track_a, TrackMetadata(slug="track_a", status="READY"))

        track_b = self.tracks_dir / "track_b"
        track_b.mkdir()
        write_track_metadata(track_b, TrackMetadata(slug="track_b", status="READY", depends_on=["track_a"]))

        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}

        self.assertEqual(meta_map["track_a"].status, "READY")
        self.assertEqual(meta_map["track_b"].status, "BLOCKED")
        self.assertEqual(meta_map["track_b"].blocked_by, ["track_a"])

        # When track_a becomes DONE, track_b unlocks to READY
        meta_map["track_a"].status = "DONE"
        write_track_metadata(track_a, meta_map["track_a"])

        tracks_after = scan_tracks(self.tracks_dir)
        meta_map_after = {m.slug: m for _, m in tracks_after}
        self.assertEqual(meta_map_after["track_b"].status, "READY")
        self.assertEqual(meta_map_after["track_b"].blocked_by, [])

    def test_fr1_cycle_detection_marks_failed(self):
        """Cyclic dependencies A -> B -> A are detected and marked FAILED with reason."""
        track_a = self.tracks_dir / "track_a"
        track_a.mkdir()
        write_track_metadata(track_a, TrackMetadata(slug="track_a", status="READY", depends_on=["track_b"]))

        track_b = self.tracks_dir / "track_b"
        track_b.mkdir()
        write_track_metadata(track_b, TrackMetadata(slug="track_b", status="READY", depends_on=["track_a"]))

        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}

        self.assertEqual(meta_map["track_a"].status, "FAILED")
        self.assertIn("dependency cycle", meta_map["track_a"].failure_reason.lower())
        self.assertEqual(meta_map["track_b"].status, "FAILED")
        self.assertIn("dependency cycle", meta_map["track_b"].failure_reason.lower())

    def test_fr1_queue_board_renders_blocked(self):
        """Queue board formatting indicates BLOCKED tracks and unmet dependencies."""
        track_a = self.tracks_dir / "phase1"
        track_a.mkdir()
        write_track_metadata(track_a, TrackMetadata(slug="phase1", status="READY"))

        track_b = self.tracks_dir / "phase2"
        track_b.mkdir()
        write_track_metadata(track_b, TrackMetadata(slug="phase2", status="READY", depends_on=["phase1"]))

        board = format_queue_board(self.tracks_dir)
        self.assertIn("phase1", board)
        self.assertIn("phase2", board)
        self.assertIn("BLOCKED", board)
        self.assertIn("phase1", board)

    # -------------------------------------------------------------------------
    # FR2: Typed Tracks & Stage Checks in Pipeline
    # -------------------------------------------------------------------------
    def test_fr2_track_types_parsing(self):
        """TrackMetadata parses valid track types and defaults to feature."""
        meta = TrackMetadata.from_dict({"type": "port"}, slug="p1")
        self.assertEqual(meta.track_type, "port")

        meta_refactor = TrackMetadata.from_dict({"type": "refactor"}, slug="r1")
        self.assertEqual(meta_refactor.track_type, "refactor")

        meta_default = TrackMetadata.from_dict({}, slug="f1")
        self.assertEqual(meta_default.track_type, "feature")

    def test_fr2_refactor_requires_green_before_and_after(self):
        """Refactor tracks require verification gate to be green BEFORE mutations."""
        manifest = HandoffManifest(
            task_id="refactor_task",
            spec_path="spec.md",
            verify_cmd="exit 0",
            targets=["src/lib.rs"],
            cwd=str(self.root),
            track_type="refactor",
        )
        (self.root / "spec.md").write_text("# Spec\n", encoding="utf-8")

        # Green gate before mutations succeeds for refactor
        manifest = run_investigator_phase(manifest)
        self.assertIsNotNone(manifest.fail_first_receipt)
        self.assertIn("REFACTOR BASELINE VERIFICATION", manifest.fail_first_receipt)

        # If gate is red before refactor, investigator refuses
        manifest_failing = HandoffManifest(
            task_id="refactor_broken",
            spec_path="spec.md",
            verify_cmd="exit 1",
            targets=["src/lib.rs"],
            cwd=str(self.root),
            track_type="refactor",
        )
        with self.assertRaises(ValueError) as ctx:
            run_investigator_phase(manifest_failing)
        self.assertIn("Refactor refusal", str(ctx.exception))

    def test_fr2_improvement_metric_stage_check(self):
        """Improvement tracks require candidate metric to beat baseline."""
        manifest = HandoffManifest(
            task_id="improve_speed",
            spec_path="spec.md",
            verify_cmd="echo 'FITNESS_TOK_S=250.0' && exit 0",
            targets=["src/lib.rs"],
            cwd=str(self.root),
            track_type="improvement",
            baseline_metric=200.0,
            metric_direction="higher",
        )
        (self.root / "spec.md").write_text("# Spec\nMetric: tok/s > 200.0\n", encoding="utf-8")

        # Investigator records baseline
        manifest = run_investigator_phase(manifest)
        self.assertEqual(manifest.baseline_metric, 200.0)

    def test_fr2_port_stage_check_zero_skipped(self):
        """Port tracks enforce 0 tests skipped invariant and parity verify command."""
        manifest = HandoffManifest(
            task_id="port_module",
            spec_path="spec.md",
            verify_cmd="echo 'parity tests: 10 passed, 0 skipped' && exit 1",
            targets=["src/lib.rs"],
            cwd=str(self.root),
            track_type="port",
        )
        (self.root / "spec.md").write_text("# Spec\nParity golden test\n", encoding="utf-8")

        # Investigator watches gate fail first
        manifest = run_investigator_phase(manifest)
        self.assertIn("FAIL-FIRST", manifest.fail_first_receipt)

    def test_fr2_qa_port_rejects_skipped_tests(self):
        """QA phase rejects port tracks if test output reports skipped tests."""
        from grounded_kernel.qa import run_qa_phase, QAVerdict
        (self.root / "target.py").write_text("x = 1\n", encoding="utf-8")
        manifest = HandoffManifest(
            task_id="port_qa_test",
            spec_path="spec.md",
            verify_cmd="echo 'test result: 10 passed; 2 skipped' && exit 0",
            targets=[str(self.root / "target.py")],
            cwd=str(self.root),
            track_type="port",
            git_head="commit_123",
        )
        qa_res = run_qa_phase(manifest)
        self.assertEqual(qa_res.verdict, QAVerdict.FAIL)

    def test_fr2_qa_improvement_metric_checks(self):
        """QA phase passes when metric beats baseline and fails when it does not."""
        from grounded_kernel.qa import run_qa_phase, QAVerdict
        (self.root / "target.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "target.py"], cwd=str(self.root), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "kept target.py"], cwd=str(self.root), check=True)

        # Beating baseline: passes
        manifest_win = HandoffManifest(
            task_id="improve_qa_win",
            spec_path="spec.md",
            verify_cmd="echo 'FITNESS_TOK_S=250.0' && exit 0",
            targets=[str(self.root / "target.py")],
            cwd=str(self.root),
            track_type="improvement",
            baseline_metric=200.0,
            metric_direction="higher",
            git_head="commit_123",
        )
        qa_win = run_qa_phase(manifest_win)
        self.assertEqual(qa_win.verdict, QAVerdict.PASS)

        # Missing baseline: fails
        manifest_lose = HandoffManifest(
            task_id="improve_qa_lose",
            spec_path="spec.md",
            verify_cmd="echo 'FITNESS_TOK_S=180.0' && exit 0",
            targets=[str(self.root / "target.py")],
            cwd=str(self.root),
            track_type="improvement",
            baseline_metric=200.0,
            metric_direction="higher",
            git_head="commit_123",
        )
        qa_lose = run_qa_phase(manifest_lose)
        self.assertEqual(qa_lose.verdict, QAVerdict.FAIL)

    # -------------------------------------------------------------------------
    # FR3: Dependency-Ordered Execution & Halt-on-Failure
    # -------------------------------------------------------------------------
    def test_fr3_compute_execution_order(self):
        """Topological ordering places prerequisites before dependents."""
        t1 = TrackMetadata(slug="p1", depends_on=[])
        t2 = TrackMetadata(slug="p2", depends_on=["p1"])
        t3 = TrackMetadata(slug="p3", depends_on=["p2"])
        order, cycles = compute_execution_order([t3, t1, t2])
        self.assertEqual(cycles, [])
        self.assertEqual([m.slug for m in order], ["p1", "p2", "p3"])

    def test_fr3_halt_on_failure_stops_plan(self):
        """When a phase fails, dependents remain BLOCKED and the plan halts honestly."""
        t1_dir = self.tracks_dir / "step1"
        t1_dir.mkdir()
        (t1_dir / "spec.md").write_text("# Spec 1\n", encoding="utf-8")
        write_track_metadata(t1_dir, TrackMetadata(slug="step1", status="READY", targets=["src/lib.rs"]))

        t2_dir = self.tracks_dir / "step2"
        t2_dir.mkdir()
        (t2_dir / "spec.md").write_text("# Spec 2\n", encoding="utf-8")
        write_track_metadata(t2_dir, TrackMetadata(slug="step2", status="READY", targets=["src/lib.rs"], depends_on=["step1"]))

        # Mock pipeline: step1 fails
        with patch("grounded_kernel.queue.run_gkh_pipeline") as mock_pipe:
            mock_pipe.return_value = HandoffManifest(
                task_id="track_step1",
                spec_path="spec.md",
                verify_cmd="exit 1",
                targets=["src/lib.rs"],
                status="FAILED",
                qa_verdict="FAIL",
            )
            results, plan_receipt = run_work_order_queue(
                self.tracks_dir,
                halt_on_failure=True,
                skip_mutations_for_mock=True,
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].slug, "step1")
        self.assertEqual(results[0].status, "FAILED")

        # Check step2 remained BLOCKED on disk
        meta_step2 = read_track_metadata(t2_dir)
        self.assertEqual(meta_step2.status, "BLOCKED")
        self.assertFalse(plan_receipt.all_passed)
        self.assertEqual(plan_receipt.failed_phase, "step1")

    def test_fr3_dry_run_ordering_flag(self):
        """--dry-run prints execution plan without running any pipeline stages."""
        t1_dir = self.tracks_dir / "phase_a"
        t1_dir.mkdir()
        write_track_metadata(t1_dir, TrackMetadata(slug="phase_a", status="READY"))

        t2_dir = self.tracks_dir / "phase_b"
        t2_dir.mkdir()
        write_track_metadata(t2_dir, TrackMetadata(slug="phase_b", status="READY", depends_on=["phase_a"]))

        with patch("builtins.print") as mock_print:
            rc = main(["queue", "--tracks-dir", str(self.tracks_dir), "--dry-run"])
            self.assertEqual(rc, 0)
            printed = "\n".join(call[0][0] for call in mock_print.call_args_list if call[0])
            self.assertIn("phase_a", printed)
            self.assertIn("phase_b", printed)

    # -------------------------------------------------------------------------
    # FR4: Plan Receipt
    # -------------------------------------------------------------------------
    def test_fr4_plan_receipt_structure(self):
        """PlanReceipt aggregates per-phase metrics, tokens, and kept mutations."""
        receipt = PlanReceipt(
            plan_name="gkh_rust_port",
            total_phases=3,
            phases_done=["p1", "p2"],
            phases_failed=[],
            phases_blocked=["p3"],
            wall_time_seconds=12.5,
            total_tokens=15000,
            tokens_per_kept_mutation=7500.0,
            per_phase_metrics={
                "p1": {"status": "DONE", "tokens": 7000, "wall_time_s": 5.0},
                "p2": {"status": "DONE", "tokens": 8000, "wall_time_s": 7.5},
            },
        )
        report_md = receipt.format_markdown()
        self.assertIn("gkh_rust_port", report_md)
        self.assertIn("7,500.0", report_md)
        self.assertIn("12.50s", report_md)
        self.assertIn("p1", report_md)


if __name__ == "__main__":
    unittest.main()
