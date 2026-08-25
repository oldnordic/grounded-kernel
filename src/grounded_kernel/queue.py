"""GKH Work-Order Intake & Queue System (P2).

Scans conductor/tracks/<slug>/ for READY work orders, dispatches the four-phase
factory pipeline, records verifiable receipts, and maintains queue status.
Guarantees resilience: a failure in one track never aborts remaining queue items.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional

from .pipeline import run_gkh_pipeline, HandoffManifest
from .registry import RepoRegistry


VALID_STATUSES = {"READY", "IN_PROGRESS", "DONE", "FAILED"}


@dataclass
class TrackMetadata:
    slug: str
    status: str = "READY"  # READY, IN_PROGRESS, DONE, FAILED
    spec_path: str = "spec.md"
    verify_cmd: Optional[str] = None
    targets: List[str] = field(default_factory=list)
    repo: Optional[str] = None
    receipts_path: Optional[str] = None
    updated_at: Optional[str] = None
    failure_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], slug: str) -> "TrackMetadata":
        status = data.get("status", "READY").upper()
        if status not in VALID_STATUSES:
            status = "READY"
        return cls(
            slug=slug,
            status=status,
            spec_path=data.get("spec_path", "spec.md"),
            verify_cmd=data.get("verify_cmd"),
            targets=data.get("targets", []),
            repo=data.get("repo"),
            receipts_path=data.get("receipts_path"),
            updated_at=data.get("updated_at"),
            failure_reason=data.get("failure_reason"),
        )


def read_track_metadata(track_dir: Path) -> TrackMetadata:
    """Reads metadata.json from track_dir or defaults to READY if missing."""
    meta_file = track_dir / "metadata.json"
    slug = track_dir.name
    if meta_file.exists():
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            return TrackMetadata.from_dict(data, slug=slug)
        except Exception:
            pass
    return TrackMetadata(slug=slug, status="READY")


def write_track_metadata(track_dir: Path, meta: TrackMetadata) -> None:
    """Writes updated track metadata to disk."""
    meta_file = track_dir / "metadata.json"
    meta.updated_at = datetime.now(timezone.utc).isoformat()
    meta_file.write_text(json.dumps(meta.to_dict(), indent=2), encoding="utf-8")


def scan_tracks(tracks_dir: Path) -> List[Tuple[Path, TrackMetadata]]:
    """Scans and returns all track directories and their metadata, sorted by path."""
    if not tracks_dir.exists():
        return []
    items: List[Tuple[Path, TrackMetadata]] = []
    for entry in sorted(tracks_dir.iterdir()):
        if entry.is_dir() and not entry.name.startswith("."):
            meta = read_track_metadata(entry)
            items.append((entry, meta))
    return items


def run_work_order_queue(
    tracks_dir: Path,
    once: bool = False,
    max_iterations: int = 5,
    skip_mutations_for_mock: bool = False,
    registry: Optional[RepoRegistry] = None,
) -> List[TrackMetadata]:
    """Scans for READY work orders and runs the P1 factory pipeline on each.
    
    CRITICAL INVARIANT: One track's failure does not abort the queue.
    """
    reg = registry or RepoRegistry()
    tracks = scan_tracks(tracks_dir)
    results: List[TrackMetadata] = []

    ready_tracks = [(td, meta) for td, meta in tracks if meta.status == "READY"]

    for track_dir, meta in ready_tracks:
        print(f"\n🚀 [GKH QUEUE] Picking up work-order track: {meta.slug}")
        meta.status = "IN_PROGRESS"
        write_track_metadata(track_dir, meta)

        spec_file = track_dir / meta.spec_path if not Path(meta.spec_path).is_absolute() else Path(meta.spec_path)
        if not spec_file.exists():
            spec_file = track_dir / "spec.md"

        # Determine target repository & working directory
        work_cwd = track_dir.resolve()
        verify_cmd = meta.verify_cmd or "cargo test --lib"
        if meta.repo:
            try:
                repo_info = reg.get(meta.repo)
                work_cwd = Path(repo_info["path"])
                if not meta.verify_cmd:
                    verify_cmd = repo_info.get("verify_cmd", verify_cmd)
            except Exception as ex:
                meta.status = "FAILED"
                meta.failure_reason = f"Repo resolution error: {ex}"
                write_track_metadata(track_dir, meta)
                results.append(meta)
                continue

        try:
            manifest = run_gkh_pipeline(
                spec_path=str(spec_file),
                verify_cmd=verify_cmd,
                targets=meta.targets or ["src/lib.rs"],
                task_id=f"track_{meta.slug}",
                cwd=str(work_cwd),
                max_iterations=max_iterations,
                skip_mutations_for_mock=skip_mutations_for_mock,
            )

            if manifest.status == "DONE":
                meta.status = "DONE"
                meta.receipts_path = manifest.receipt_path
                meta.failure_reason = None
                print(f"✅ [GKH QUEUE] Track '{meta.slug}' SUCCEEDED (QA: {manifest.qa_verdict})")
            else:
                meta.status = "FAILED"
                meta.receipts_path = manifest.receipt_path
                meta.failure_reason = f"Pipeline returned status {manifest.status} (QA: {manifest.qa_verdict})"
                print(f"❌ [GKH QUEUE] Track '{meta.slug}' FAILED (QA: {manifest.qa_verdict})")

        except Exception as ex:
            meta.status = "FAILED"
            meta.failure_reason = f"Pipeline execution error: {ex}"
            print(f"❌ [GKH QUEUE] Track '{meta.slug}' threw exception: {ex}")

        write_track_metadata(track_dir, meta)
        results.append(meta)

        if once:
            break

    return results


def format_queue_board(tracks_dir: Path) -> str:
    """Renders formatted queue board table for CLI status readout."""
    tracks = scan_tracks(tracks_dir)
    lines = [
        "============================================================",
        "=== GKH SOFTWARE FACTORY WORK-ORDER BOARD ===",
        "============================================================",
    ]
    if not tracks:
        lines.append(f"No tracks found in {tracks_dir}")
    else:
        counts = {"READY": 0, "IN_PROGRESS": 0, "DONE": 0, "FAILED": 0}
        for _, meta in tracks:
            counts[meta.status] = counts.get(meta.status, 0) + 1

        lines.append(f"Summary: READY: {counts['READY']} | IN_PROGRESS: {counts['IN_PROGRESS']} | DONE: {counts['DONE']} | FAILED: {counts['FAILED']}")
        lines.append("------------------------------------------------------------")
        for track_dir, meta in tracks:
            status_icon = {
                "READY": "⏳ READY",
                "IN_PROGRESS": "⚙️ IN_PROGRESS",
                "DONE": "✅ DONE",
                "FAILED": "❌ FAILED",
            }.get(meta.status, meta.status)
            lines.append(f"• [{status_icon}] {meta.slug}")
            if meta.repo:
                lines.append(f"  Repo:     {meta.repo}")
            if meta.receipts_path:
                lines.append(f"  Receipts: {meta.receipts_path}")
            if meta.failure_reason:
                lines.append(f"  Error:    {meta.failure_reason}")
            if meta.updated_at:
                lines.append(f"  Updated:  {meta.updated_at}")
    lines.append("============================================================")
    return "\n".join(lines)
