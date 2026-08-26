"""Tests for GKH Work-Order Intake & Queue System (P2).

Covers:
- conductor/tracks/<slug>/ metadata parsing and defaults
- Deterministic queue execution order
- Status transitions (READY -> IN_PROGRESS -> DONE / FAILED)
- Resilience invariant: one track's failure does not abort remaining queue items
- Work-order board formatting
"""

import json
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.queue import (
    TrackMetadata,
    read_track_metadata,
    write_track_metadata,
    scan_tracks,
    run_work_order_queue,
    format_queue_board,
)


class TestWorkOrderQueue(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.tracks_dir = self.root / "conductor" / "tracks"
        self.tracks_dir.mkdir(parents=True, exist_ok=True)

        # Track 1: Failing Gate (Always exits 1, even after mutations)
        self.track1_dir = self.tracks_dir / "01_failing_track"
        self.track1_dir.mkdir(parents=True, exist_ok=True)
        (self.track1_dir / "spec.md").write_text("# Spec 1\n`sh gate_fail.sh`\n", encoding="utf-8")
        gate_fail = self.track1_dir / "gate_fail.sh"
        gate_fail.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        gate_fail.chmod(0o755)
        (self.track1_dir / "target.py").write_text("x = 1\n", encoding="utf-8")
        (self.track1_dir / "metadata.json").write_text(
            json.dumps({
                "status": "READY",
                "spec_path": "spec.md",
                "verify_cmd": str(gate_fail),
                "targets": ["target.py"],
            }),
            encoding="utf-8",
        )

        # Track 2: Genuine Lifecycle Gate (Fails initially on 'y = 2', passes when fixed to 'y = 42')
        self.track2_dir = self.tracks_dir / "02_passing_track"
        self.track2_dir.mkdir(parents=True, exist_ok=True)
        (self.track2_dir / "spec.md").write_text("# Spec 2\n`sh gate_pass.sh`\n", encoding="utf-8")
        gate_pass = self.track2_dir / "gate_pass.sh"
        gate_pass.write_text("#!/bin/sh\ngrep -q 'y = 42' target.py\n", encoding="utf-8")
        gate_pass.chmod(0o755)
        (self.track2_dir / "target.py").write_text("y = 2\n", encoding="utf-8")
        (self.track2_dir / "metadata.json").write_text(
            json.dumps({
                "status": "READY",
                "spec_path": "spec.md",
                "verify_cmd": str(gate_pass),
                "targets": ["target.py"],
            }),
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_metadata_defaults_and_transitions(self):
        # Default when missing
        untracked = self.tracks_dir / "03_empty_track"
        untracked.mkdir()
        meta = read_track_metadata(untracked)
        self.assertEqual(meta.status, "READY")
        self.assertEqual(meta.slug, "03_empty_track")

        # Write transition
        meta.status = "IN_PROGRESS"
        write_track_metadata(untracked, meta)
        meta_read = read_track_metadata(untracked)
        self.assertEqual(meta_read.status, "IN_PROGRESS")
        self.assertIsNotNone(meta_read.updated_at)

    def test_queue_resilience_and_deterministic_order(self):
        """Proves Track 1 failure does NOT abort Queue; Track 2 still runs and passes."""
        # Pre-apply fix for Track 2 during mock mutator simulation
        (self.track2_dir / "target.py").write_text("y = 2\n", encoding="utf-8")

        # In mock mode, we simulate mutator applying the fix for track 2
        # Monkey-patch or hook to apply fix after investigator
        import grounded_kernel.pipeline as gp
        orig_run_mutator = gp.run_mutator_phase
        def mock_mutator_hook(manifest, *args, **kwargs):
            if "02_passing_track" in manifest.spec_path:
                (self.track2_dir / "target.py").write_text("y = 42\n", encoding="utf-8")
            return orig_run_mutator(manifest, *args, **kwargs)

        gp.run_mutator_phase = mock_mutator_hook
        try:
            results, _ = run_work_order_queue(
                tracks_dir=self.tracks_dir,
                skip_mutations_for_mock=True,
                halt_on_failure=False,
            )
        finally:
            gp.run_mutator_phase = orig_run_mutator

        self.assertEqual(len(results), 2)
        # Track 1 fails because gate always exits 1
        self.assertEqual(results[0].slug, "01_failing_track")
        self.assertEqual(results[0].status, "FAILED")

        # Track 2 succeeds because gate failed first then passed after mutator
        self.assertEqual(results[1].slug, "02_passing_track")
        self.assertEqual(results[1].status, "DONE")
        self.assertIsNotNone(results[1].receipts_path)
        self.assertTrue(Path(results[1].receipts_path).exists())

    def test_format_queue_board(self):
        board = format_queue_board(self.tracks_dir)
        self.assertIn("GKH SOFTWARE FACTORY WORK-ORDER BOARD", board)
        self.assertIn("01_failing_track", board)
        self.assertIn("02_passing_track", board)


if __name__ == "__main__":
    unittest.main()
