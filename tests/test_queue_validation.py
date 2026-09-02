"""F-e / F-c detectors (2026-09-02 gkh-rust phase2d/d1 queue forensics).

F-e: a track dir with spec.md but missing/invalid metadata.json (or metadata
declaring no targets) crashed the queue AFTER a 28-minute campaign
(FileNotFoundError writing conductor/tracks/phase2d1_registry_minimal/
metadata.json — setup error discovered at write time). Validation must fire
at load time: the track is surfaced as ERROR, named, before any campaign
starts.

F-c: the queue retried an August-stale FAILED track (phase2_verb_dispatch)
ahead of a READY one and halt_on_failure stopped the queue before the READY
track ran. A FAILED track with unmet dependencies must transition to BLOCKED
(parked), while a FAILED track whose deps are all DONE stays retry-eligible.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grounded_kernel.queue import (
    TrackMetadata,
    run_work_order_queue,
    scan_tracks,
    write_track_metadata,
)


class TestFailFastTrackValidation(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tracks_dir = Path(self.tmp_dir.name) / "conductor" / "tracks"
        self.tracks_dir.mkdir(parents=True)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _mk_track(self, slug: str, with_spec: bool = True, with_meta: bool = True, **meta_kw) -> Path:
        d = self.tracks_dir / slug
        d.mkdir()
        if with_spec:
            (d / "spec.md").write_text(f"# Spec for {slug}\n", encoding="utf-8")
        if with_meta:
            write_track_metadata(d, TrackMetadata(slug=slug, **meta_kw))
        return d

    def test_spec_only_track_is_error_at_load_time(self):
        self._mk_track("phase2d1_registry_minimal", with_meta=False)

        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["phase2d1_registry_minimal"].status, "ERROR")
        self.assertIn("metadata.json", meta_map["phase2d1_registry_minimal"].failure_reason)

        # And the queue refuses to run anything: the offending track is named
        # in the plan receipt, no campaign executes.
        with patch("grounded_kernel.queue.run_gkh_pipeline") as mock_pipeline:
            results, receipt = run_work_order_queue(self.tracks_dir, halt_on_failure=False)
        mock_pipeline.assert_not_called()
        self.assertFalse(receipt.all_passed)
        self.assertIn("phase2d1_registry_minimal", receipt.per_phase_metrics)
        self.assertEqual(receipt.per_phase_metrics["phase2d1_registry_minimal"]["status"], "ERROR")

    def test_spec_track_with_empty_targets_is_error(self):
        self._mk_track("no_targets_track", targets=[])
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["no_targets_track"].status, "ERROR")
        self.assertIn("targets", meta_map["no_targets_track"].failure_reason)

    def test_track_without_spec_is_not_subject_to_validation(self):
        """Metadata-only fixture dirs (board/test scaffolding) are tolerated —
        the pipeline initializes a spec for them at run time."""
        self._mk_track("scaffold_track", with_spec=False)
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["scaffold_track"].status, "READY")

    def test_legacy_schema_done_track_stays_done(self):
        """Legacy DONE tracks (metadata predates the slug-bearing schema: no
        'slug' key, no 'targets' key) are historical records, never executed
        again — fail-fast validation must not rewrite them to ERROR and lie
        about history (live evidence: gkh queue --status on gkh-rust showed
        ERROR: 6 for legitimately-DONE legacy tracks, 2026-09-02)."""
        import json as _json

        legacy = self.tracks_dir / "phase1_legacy_done"
        legacy.mkdir()
        (legacy / "spec.md").write_text("# Legacy spec\n", encoding="utf-8")
        (legacy / "metadata.json").write_text(
            _json.dumps({
                # Pre-slug schema: no 'slug', no 'targets', no 'depends_on'.
                "status": "DONE",
                "spec_path": "spec.md",
                "verify_cmd": "cargo test --lib",
                "receipts_path": "receipts/phase1.md",
            }),
            encoding="utf-8",
        )
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["phase1_legacy_done"].status, "DONE")
        self.assertIsNone(meta_map["phase1_legacy_done"].failure_reason)

    def test_non_done_track_with_missing_metadata_still_errors(self):
        """The fail-fast rule still applies to anything that could RUN."""
        self._mk_track("runnable_spec_only", with_meta=False)
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["runnable_spec_only"].status, "ERROR")


class TestFailedTrackDependencySemantics(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tracks_dir = Path(self.tmp_dir.name) / "conductor" / "tracks"
        self.tracks_dir.mkdir(parents=True)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_failed_track_with_missing_dep_becomes_blocked(self):
        """Stale FAILED track whose dependency is gone/archived must park as
        BLOCKED instead of being retried ahead of READY tracks."""
        stale = self.tracks_dir / "phase2_verb_dispatch"
        stale.mkdir()
        write_track_metadata(stale, TrackMetadata(
            slug="phase2_verb_dispatch", status="FAILED",
            failure_reason="Pipeline returned status UNRESOLVED",
            depends_on=["phase2_missing_dep"],
        ))
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["phase2_verb_dispatch"].status, "BLOCKED")
        self.assertEqual(meta_map["phase2_verb_dispatch"].blocked_by, ["phase2_missing_dep"])

    def test_failed_track_with_done_deps_stays_retry_eligible(self):
        dep = self.tracks_dir / "dep_done"
        dep.mkdir()
        write_track_metadata(dep, TrackMetadata(slug="dep_done", status="DONE"))
        failed = self.tracks_dir / "failed_retryable"
        failed.mkdir()
        write_track_metadata(failed, TrackMetadata(
            slug="failed_retryable", status="FAILED",
            failure_reason="Pipeline returned status UNRESOLVED",
            depends_on=["dep_done"],
        ))
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["failed_retryable"].status, "FAILED")
        self.assertEqual(meta_map["failed_retryable"].blocked_by, [])

    def test_failed_track_with_failed_dep_becomes_blocked(self):
        dep = self.tracks_dir / "dep_failed"
        dep.mkdir()
        write_track_metadata(dep, TrackMetadata(slug="dep_failed", status="FAILED", failure_reason="x"))
        child = self.tracks_dir / "child_failed"
        child.mkdir()
        write_track_metadata(child, TrackMetadata(
            slug="child_failed", status="FAILED", failure_reason="y", depends_on=["dep_failed"],
        ))
        tracks = scan_tracks(self.tracks_dir)
        meta_map = {m.slug: m for _, m in tracks}
        self.assertEqual(meta_map["child_failed"].status, "BLOCKED")


if __name__ == "__main__":
    unittest.main()
