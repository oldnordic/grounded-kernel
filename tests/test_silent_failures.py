"""Regression tests: silent failure surfacing (honesty remediation H4).

- queue.read_track_metadata: corrupt metadata.json must become status
  "ERROR" with a failure_reason — never silently "READY" (which would
  re-execute finished or broken work).
- TrackMetadata.from_dict: an unknown status string must not be silently
  coerced to READY.
- rules.seed_rule_graph: atheneum CLI failures must be visible on the
  result (seed_errors), so an empty rule graph from a failed seeding is
  distinguishable from a genuinely empty knowledge base.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.queue import (
    compute_execution_order,
    format_queue_board,
    read_track_metadata,
    scan_tracks,
)
from grounded_kernel.errors import KernelError
from grounded_kernel.rules import seed_rule_graph


class TestCorruptTrackMetadata(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _track(self, slug: str, metadata: str) -> Path:
        track = self.base / slug
        track.mkdir()
        (track / "metadata.json").write_text(metadata, encoding="utf-8")
        return track

    def test_corrupt_metadata_becomes_error_never_ready(self):
        self._track("broken-track", "{not valid json")
        meta = read_track_metadata(self.base / "broken-track")
        self.assertEqual(meta.status, "ERROR")
        self.assertIsNotNone(meta.failure_reason)
        self.assertIn("corrupt", meta.failure_reason.lower())

    def test_unknown_status_string_not_coerced_to_ready(self):
        self._track("weird-track", '{"status": "HALF_DONE_MAYBE"}')
        meta = read_track_metadata(self.base / "weird-track")
        self.assertEqual(meta.status, "ERROR")

    def test_error_track_survives_scan_and_is_reported(self):
        self._track("broken-track", "{corrupt")
        self._track("good-track", '{"status": "READY", "type": "feature"}')
        items = scan_tracks(self.base)
        by_slug = {m.slug: m for _, m in items}
        self.assertEqual(by_slug["broken-track"].status, "ERROR")
        self.assertEqual(by_slug["good-track"].status, "READY")
        board = format_queue_board(self.base)
        self.assertIn("ERROR: 1", board)
        self.assertIn("broken-track", board)

    def test_error_track_excluded_from_execution_order(self):
        self._track("broken-track", "{corrupt")
        self._track("good-track", '{"status": "READY", "type": "feature"}')
        items = scan_tracks(self.base)
        ordered, _ = compute_execution_order([m for _, m in items])
        ordered_statuses = {m.slug: m.status for m in ordered}
        self.assertEqual(ordered_statuses.get("good-track"), "READY")
        self.assertNotEqual(ordered_statuses.get("broken-track"), "READY")


class TestRuleSeedHonesty(unittest.TestCase):
    def test_failed_seeding_is_distinguishable_from_empty_kb(self):
        # The atheneum binary missing is a real seeding failure; the result
        # must carry it instead of looking like an empty knowledge base.
        # run_command raises KernelError (not FileNotFoundError) for a missing
        # executable — the same harness-bug signal at the receipts-layer seam.
        with tempfile.TemporaryDirectory() as tmp:
            with patch(
                "grounded_kernel.rules.run_command",
                side_effect=KernelError("required CLI not found on PATH: 'atheneum'"),
            ):
                result = seed_rule_graph(db_path=Path(tmp) / "x.db")
            self.assertEqual(list(result), [])
            self.assertGreater(len(result.seed_errors), 0)
            self.assertIn("error", result.seed_errors[0])
            self.assertIn("atheneum", result.seed_errors[0]["source"])

    def test_empty_kb_has_no_seed_errors(self):
        # A working CLI over a real (empty) DB seeds zero nodes with zero
        # errors — genuinely empty, honestly reported.
        import shutil

        if not shutil.which("atheneum"):
            self.skipTest("atheneum CLI not on PATH")
        with tempfile.TemporaryDirectory() as tmp:
            result = seed_rule_graph(db_path=Path(tmp) / "empty.db")
            self.assertEqual(list(result), [])
            self.assertEqual(result.seed_errors, [])


if __name__ == "__main__":
    unittest.main()
