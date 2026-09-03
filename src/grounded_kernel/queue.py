# GKH Work-Order Intake & Plan-Driven Queue System (FR1-FR4).

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from .pipeline import run_gkh_pipeline, HandoffManifest
from .registry import RepoRegistry


VALID_STATUSES = {"READY", "IN_PROGRESS", "DONE", "FAILED", "BLOCKED"}
VALID_TRACK_TYPES = {"feature", "port", "bug-hunt", "improvement", "refactor"}


@dataclass
class TrackMetadata:
    slug: str
    status: str = "READY"  # READY, IN_PROGRESS, DONE, FAILED, BLOCKED
    spec_path: str = "spec.md"
    verify_cmd: Optional[str] = None
    targets: List[str] = field(default_factory=list)
    repo: Optional[str] = None
    receipts_path: Optional[str] = None
    updated_at: Optional[str] = None
    failure_reason: Optional[str] = None
    depends_on: List[str] = field(default_factory=list)
    track_type: str = "feature"  # port, bug-hunt, improvement, refactor, feature
    blocked_by: List[str] = field(default_factory=list)
    baseline_metric: Optional[float] = None
    target_metric: Optional[float] = None
    metric_direction: str = "higher"
    tokens_used: int = 0
    wall_time_seconds: float = 0.0
    kernel_patterns: Optional[List[str]] = None
    divergence_model: Optional[str] = None
    divergence_threshold: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["type"] = self.track_type
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any], slug: str) -> "TrackMetadata":
        raw_status = data.get("status", "READY")
        status = str(raw_status).upper()
        failure_reason = data.get("failure_reason")
        if status not in VALID_STATUSES:
            # An unrecognized status is corrupt metadata, not a ready track.
            failure_reason = f"unknown status {raw_status!r} in metadata.json"
            status = "ERROR"
        raw_type = str(data.get("type") or data.get("track_type") or "feature").lower()
        if raw_type not in VALID_TRACK_TYPES:
            raw_type = "feature"
        deps = data.get("depends_on", [])
        if isinstance(deps, str):
            deps = [d.strip() for d in deps.split(",") if d.strip()]
        return cls(
            slug=slug,
            status=status,
            spec_path=data.get("spec_path", "spec.md"),
            verify_cmd=data.get("verify_cmd"),
            targets=data.get("targets", []),
            repo=data.get("repo"),
            receipts_path=data.get("receipts_path"),
            updated_at=data.get("updated_at"),
            failure_reason=failure_reason,
            depends_on=deps,
            track_type=raw_type,
            blocked_by=data.get("blocked_by", []),
            baseline_metric=data.get("baseline_metric"),
            target_metric=data.get("target_metric"),
            metric_direction=data.get("metric_direction", "higher"),
            tokens_used=int(data.get("tokens_used", 0)),
            wall_time_seconds=float(data.get("wall_time_seconds", 0.0)),
            kernel_patterns=data.get("kernel_patterns"),
            divergence_model=data.get("divergence_model"),
            divergence_threshold=data.get("divergence_threshold"),
        )


@dataclass
class PlanReceipt:
    plan_name: str = "default_plan"
    total_phases: int = 0
    phases_done: List[str] = field(default_factory=list)
    phases_failed: List[str] = field(default_factory=list)
    phases_blocked: List[str] = field(default_factory=list)
    wall_time_seconds: float = 0.0
    total_tokens: int = 0
    tokens_per_kept_mutation: float = float("inf")
    all_passed: bool = True
    failed_phase: Optional[str] = None
    per_phase_metrics: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def format_markdown(self) -> str:
        status_str = "PASS" if self.all_passed else "HALTED / FAILED"
        tokens_per_kept_str = "INF" if self.tokens_per_kept_mutation == float("inf") else f"{self.tokens_per_kept_mutation:,.1f}"
        lines = [
            f"# PLAN EXECUTION RECEIPT - {self.plan_name}",
            f"- **Overall Status**: {status_str}",
            f"- **Total Phases**: {self.total_phases} (Done: {len(self.phases_done)}, Failed: {len(self.phases_failed)}, Blocked: {len(self.phases_blocked)})",
            f"- **Wall Time**: {self.wall_time_seconds:.2f}s",
            f"- **Total Tokens**: {self.total_tokens:,}",
            f"- **Tokens / Kept Mutation**: {tokens_per_kept_str}",
        ]
        if self.failed_phase:
            lines.append(f"- **Failed Phase (Halt Point)**: `{self.failed_phase}`")
        lines.extend([
            "",
            "## Per-Phase Execution Summary",
            "| Phase | Type | Status | Tokens | Wall Time (s) | Verdict |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for phase, m in self.per_phase_metrics.items():
            p_type = m.get("type", "feature")
            p_status = m.get("status", "UNKNOWN")
            p_tok = m.get("tokens", 0)
            p_time = m.get("wall_time_s", 0.0)
            p_verdict = m.get("verdict", p_status)
            lines.append(f"| `{phase}` | {p_type} | {p_status} | {p_tok:,} | {p_time:.2f}s | {p_verdict} |")

        if self.phases_blocked:
            lines.append("\n### Blocked Phases\n" + ", ".join([f"`{p}`" for p in self.phases_blocked]))

        return "\n".join(lines)


def read_track_metadata(track_dir: Path) -> TrackMetadata:
    meta_file = track_dir / "metadata.json"
    slug = track_dir.name
    if meta_file.exists():
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            return TrackMetadata.from_dict(data, slug=slug)
        except Exception as e:
            # Corrupt metadata is an ERROR track — never silently READY,
            # which would re-execute finished or broken work.
            return TrackMetadata(
                slug=slug,
                status="ERROR",
                failure_reason=f"corrupt metadata.json: {e}",
            )
    return TrackMetadata(slug=slug, status="READY")


def write_track_metadata(track_dir: Path, meta: TrackMetadata) -> None:
    meta_file = track_dir / "metadata.json"
    meta.updated_at = datetime.now(timezone.utc).isoformat()
    meta_file.write_text(json.dumps(meta.to_dict(), indent=2), encoding="utf-8")


def compute_execution_order(tracks: List[TrackMetadata]) -> Tuple[List[TrackMetadata], List[List[str]]]:
    track_map = {t.slug: t for t in tracks}
    adj = {t.slug: [d for d in t.depends_on if d in track_map] for t in tracks}

    color = {slug: 0 for slug in track_map}  # 0=unvisited, 1=visiting, 2=visited
    cycles: List[List[str]] = []
    cycle_nodes = set()

    def dfs(u: str, path: List[str]):
        color[u] = 1
        path.append(u)
        for v in adj.get(u, []):
            if color.get(v) == 1:
                idx = path.index(v)
                cycle = path[idx:] + [v]
                cycles.append(cycle)
                for node in cycle:
                    cycle_nodes.add(node)
            elif color.get(v) == 0:
                dfs(v, path)
        path.pop()
        color[u] = 2

    for slug in sorted(track_map.keys()):
        if color[slug] == 0:
            dfs(slug, [])

    for node in cycle_nodes:
        if node in track_map:
            track_map[node].status = "FAILED"
            cycle_desc = " -> ".join([c for c in cycles if node in c][0] if cycles else [node])
            track_map[node].failure_reason = f"Dependency cycle detected: {cycle_desc}"

    non_cyclic = [t for t in tracks if t.slug not in cycle_nodes]
    in_degree = {t.slug: 0 for t in non_cyclic}
    rev_adj: Dict[str, List[str]] = {t.slug: [] for t in non_cyclic}

    for t in non_cyclic:
        for dep in t.depends_on:
            if dep in in_degree:
                in_degree[t.slug] += 1
                rev_adj[dep].append(t.slug)

    q = sorted([slug for slug, deg in in_degree.items() if deg == 0])
    ordered_slugs = []

    while q:
        curr = q.pop(0)
        ordered_slugs.append(curr)
        for nxt in sorted(rev_adj.get(curr, [])):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                q.append(nxt)
                q.sort()

    ordered_tracks = [track_map[slug] for slug in ordered_slugs if slug in track_map]
    for node in sorted(cycle_nodes):
        if node in track_map and track_map[node] not in ordered_tracks:
            ordered_tracks.append(track_map[node])

    return ordered_tracks, cycles


def scan_tracks(tracks_dir: Path) -> List[Tuple[Path, TrackMetadata]]:
    if not tracks_dir.exists():
        return []
    items: List[Tuple[Path, TrackMetadata]] = []
    for entry in sorted(tracks_dir.iterdir()):
        if entry.is_dir() and not entry.name.startswith("."):
            meta = read_track_metadata(entry)
            # Fail-fast track validation (2026-09-02, phase2d1 forensics): a
            # track with a spec but missing/invalid metadata (or no declared
            # targets) must surface as ERROR at load time — named on the
            # board, never executed — instead of crashing the queue after a
            # campaign (FileNotFoundError writing metadata.json post-run).
            # DONE tracks are exempt: they are historical records that never
            # run again, and legacy DONE metadata predating the slug/targets
            # schema is a history-format note, not an error (same-day live
            # evidence: the board showed ERROR: 6 for legitimately-DONE
            # legacy tracks, corrupting the DONE count).
            if meta.status not in ("ERROR", "DONE"):
                spec_present = (entry / meta.spec_path).exists() or (entry / "spec.md").exists()
                meta_missing = not (entry / "metadata.json").exists()
                if spec_present and meta_missing:
                    meta.status = "ERROR"
                    meta.failure_reason = (
                        f"track '{meta.slug}' has spec.md but no metadata.json — "
                        "track setup incomplete; create metadata.json before queueing"
                    )
                elif spec_present and not meta.targets:
                    meta.status = "ERROR"
                    meta.failure_reason = (
                        f"track '{meta.slug}' metadata.json declares no targets — "
                        "a campaign without targets cannot be scoped or verified"
                    )
            items.append((entry, meta))

    metas = [m for _, m in items]
    _, cycles = compute_execution_order(metas)
    meta_map = {m.slug: m for m in metas}

    for path, meta in items:
        if meta.status == "FAILED" and meta.failure_reason and "dependency cycle" in meta.failure_reason.lower():
            continue
        if meta.depends_on:
            unmet = []
            for dep in meta.depends_on:
                dep_meta = meta_map.get(dep)
                if not dep_meta or dep_meta.status != "DONE":
                    unmet.append(dep)
            meta.blocked_by = unmet
            if unmet:
                # FAILED is NOT exempt (2026-09-02 queue forensics): a stale
                # FAILED track with unmet deps was retried ahead of READY
                # tracks and halt_on_failure stopped the queue early. Park it
                # as BLOCKED; a FAILED track whose deps are all DONE keeps its
                # FAILED status and stays retry-eligible by design.
                if meta.status not in ("DONE", "IN_PROGRESS", "ERROR"):
                    meta.status = "BLOCKED"
            else:
                if meta.status == "BLOCKED":
                    meta.status = "READY"
        else:
            meta.blocked_by = []
            if meta.status == "BLOCKED":
                meta.status = "READY"

    return items


def run_work_order_queue(
    tracks_dir: Path,
    once: bool = False,
    max_iterations: int = 5,
    skip_mutations_for_mock: bool = False,
    registry: Optional[RepoRegistry] = None,
    halt_on_failure: bool = True,
    plan_name: Optional[str] = None,
    turns_per_generation: Optional[int] = None,
) -> Tuple[List[TrackMetadata], PlanReceipt]:
    reg = registry or RepoRegistry()
    tracks = scan_tracks(tracks_dir)
    meta_by_slug = {m.slug: (p, m) for p, m in tracks}
    
    ordered_metas, _ = compute_execution_order([m for _, m in tracks])
    
    results: List[TrackMetadata] = []
    plan_name_effective = plan_name or tracks_dir.name
    
    phases_done: List[str] = []
    phases_failed: List[str] = []
    phases_blocked: List[str] = []
    per_phase_metrics: Dict[str, Dict[str, Any]] = {}
    
    total_tokens = 0
    total_keeps = 0
    start_plan_wall_time = time.time()
    failed_phase_name = None
    all_passed = True

    for meta in ordered_metas:
        if meta.slug not in meta_by_slug:
            continue
        track_dir, _ = meta_by_slug[meta.slug]

        if meta.status == "FAILED" and meta.failure_reason and "dependency cycle" in meta.failure_reason.lower():
            phases_failed.append(meta.slug)
            per_phase_metrics[meta.slug] = {
                "type": meta.track_type,
                "status": "FAILED",
                "tokens": 0,
                "wall_time_s": 0.0,
                "verdict": meta.failure_reason,
            }
            results.append(meta)
            if halt_on_failure:
                all_passed = False
                failed_phase_name = meta.slug
                break
            continue

        if meta.status == "ERROR":
            # Corrupt/unreadable metadata: never execute, never halt the
            # rest of the plan, but the plan as a whole is not clean.
            # Checked BEFORE the unmet-dependency branch so a scan-time ERROR
            # is never re-marked BLOCKED (2026-09-02 fall-through forensics).
            phases_failed.append(meta.slug)
            per_phase_metrics[meta.slug] = {
                "type": meta.track_type,
                "status": "ERROR",
                "tokens": 0,
                "wall_time_s": 0.0,
                "verdict": meta.failure_reason or "corrupt metadata",
            }
            results.append(meta)
            all_passed = False
            continue

        unmet = [dep for dep in meta.depends_on if dep not in phases_done]
        if unmet:
            # A track with unmet dependencies is parked and NEVER executed —
            # the missing `continue` here once fell through to pickup and ran
            # just-blocked tracks (three live runs, 2026-09-02), halting the
            # queue ahead of genuinely READY tracks.
            meta.status = "BLOCKED"
            meta.blocked_by = unmet
            write_track_metadata(track_dir, meta)
            phases_blocked.append(meta.slug)
            per_phase_metrics[meta.slug] = {
                "type": meta.track_type,
                "status": "BLOCKED",
                "tokens": 0,
                "wall_time_s": 0.0,
                "verdict": f"BLOCKED by {unmet}",
            }
            if halt_on_failure and failed_phase_name:
                results.append(meta)
            continue

        if meta.status == "DONE":
            phases_done.append(meta.slug)
            per_phase_metrics[meta.slug] = {
                "type": meta.track_type,
                "status": "DONE",
                "tokens": meta.tokens_used,
                "wall_time_s": meta.wall_time_seconds,
                "verdict": "PASS (Prior)",
            }
            continue

        print(f"\n[GKH QUEUE] Picking up work-order track ({meta.track_type}): {meta.slug}")
        meta.status = "IN_PROGRESS"
        write_track_metadata(track_dir, meta)
        phase_start = time.time()

        spec_file = track_dir / meta.spec_path if not Path(meta.spec_path).is_absolute() else Path(meta.spec_path)
        if not spec_file.exists():
            spec_file = track_dir / "spec.md"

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
                phases_failed.append(meta.slug)
                all_passed = False
                failed_phase_name = meta.slug
                results.append(meta)
                if halt_on_failure:
                    break
                continue

        kernel_patterns = meta.kernel_patterns or (repo_info.get("kernel_patterns") if meta.repo and "repo_info" in locals() else None)
        divergence_model = meta.divergence_model or (repo_info.get("divergence_model") if meta.repo and "repo_info" in locals() else None)
        divergence_threshold = meta.divergence_threshold or (repo_info.get("divergence_threshold") if meta.repo and "repo_info" in locals() else None)

        try:
            manifest = run_gkh_pipeline(
                spec_path=str(spec_file),
                verify_cmd=verify_cmd,
                targets=meta.targets,
                task_id=f"track_{meta.slug}",
                cwd=str(work_cwd),
                max_iterations=max_iterations,
                skip_mutations_for_mock=skip_mutations_for_mock,
                track_type=meta.track_type,
                baseline_metric=meta.baseline_metric,
                target_metric=meta.target_metric,
                metric_direction=meta.metric_direction,
                turns_per_generation=turns_per_generation,
                kernel_patterns=kernel_patterns,
                divergence_model=divergence_model,
                divergence_threshold=divergence_threshold,
            )

            phase_elapsed = time.time() - phase_start
            meta.wall_time_seconds = phase_elapsed
            phase_tokens = manifest.mutations_count * 1500
            meta.tokens_used = phase_tokens
            total_tokens += phase_tokens

            if manifest.status == "DONE":
                meta.status = "DONE"
                meta.receipts_path = manifest.receipt_path
                meta.failure_reason = None
                total_keeps += 1
                phases_done.append(meta.slug)
                per_phase_metrics[meta.slug] = {
                    "type": meta.track_type,
                    "status": "DONE",
                    "tokens": phase_tokens,
                    "wall_time_s": phase_elapsed,
                    "verdict": manifest.qa_verdict or "PASS",
                }
                print(f"[GKH QUEUE] Track '{meta.slug}' SUCCEEDED (QA: {manifest.qa_verdict})")
            else:
                meta.status = "FAILED"
                meta.receipts_path = manifest.receipt_path
                meta.failure_reason = f"Pipeline returned status {manifest.status} (QA: {manifest.qa_verdict})"
                phases_failed.append(meta.slug)
                all_passed = False
                failed_phase_name = meta.slug
                per_phase_metrics[meta.slug] = {
                    "type": meta.track_type,
                    "status": "FAILED",
                    "tokens": phase_tokens,
                    "wall_time_s": phase_elapsed,
                    "verdict": manifest.qa_verdict or "FAIL",
                }
                print(f"[GKH QUEUE] Track '{meta.slug}' FAILED (QA: {manifest.qa_verdict})")

        except Exception as ex:
            phase_elapsed = time.time() - phase_start
            meta.wall_time_seconds = phase_elapsed
            meta.status = "FAILED"
            meta.failure_reason = f"Pipeline execution error: {ex}"
            phases_failed.append(meta.slug)
            all_passed = False
            failed_phase_name = meta.slug
            per_phase_metrics[meta.slug] = {
                "type": meta.track_type,
                "status": "FAILED",
                "tokens": 0,
                "wall_time_s": phase_elapsed,
                "verdict": f"ERROR: {ex}",
            }
            print(f"[GKH QUEUE] Track '{meta.slug}' threw exception: {ex}")

        write_track_metadata(track_dir, meta)
        results.append(meta)

        if meta.status == "FAILED" and halt_on_failure:
            print(f"[GKH QUEUE] Halting plan execution on failure of phase '{meta.slug}'. Downstream phases remain BLOCKED.")
            for rem_meta in ordered_metas:
                if rem_meta.slug not in phases_done and rem_meta.slug not in phases_failed and rem_meta.slug != meta.slug:
                    if rem_meta.slug in meta_by_slug:
                        p, m = meta_by_slug[rem_meta.slug]
                        m.status = "BLOCKED"
                        m.blocked_by = [meta.slug]
                        write_track_metadata(p, m)
                        if rem_meta.slug not in phases_blocked:
                            phases_blocked.append(rem_meta.slug)
            break

        if once:
            break

    total_plan_wall_time = time.time() - start_plan_wall_time
    tokens_per_kept = (total_tokens / total_keeps) if total_keeps > 0 else float("inf")

    plan_receipt = PlanReceipt(
        plan_name=plan_name_effective,
        total_phases=len(ordered_metas),
        phases_done=phases_done,
        phases_failed=phases_failed,
        phases_blocked=phases_blocked,
        wall_time_seconds=total_plan_wall_time,
        total_tokens=total_tokens,
        tokens_per_kept_mutation=tokens_per_kept,
        all_passed=all_passed,
        failed_phase=failed_phase_name,
        per_phase_metrics=per_phase_metrics,
    )

    try:
        receipt_file = tracks_dir / f"plan_receipt_{plan_name_effective}.md"
        receipt_file.write_text(plan_receipt.format_markdown(), encoding="utf-8")
    except Exception:
        pass

    return results, plan_receipt


def format_queue_board(tracks_dir: Path) -> str:
    tracks = scan_tracks(tracks_dir)
    lines = [
        "============================================================",
        "=== GKH SOFTWARE FACTORY WORK-ORDER BOARD ===",
        "============================================================",
    ]
    if not tracks:
        lines.append(f"No tracks found in {tracks_dir}")
    else:
        counts = {"READY": 0, "IN_PROGRESS": 0, "DONE": 0, "FAILED": 0, "BLOCKED": 0, "ERROR": 0}
        for _, meta in tracks:
            counts[meta.status] = counts.get(meta.status, 0) + 1
        c_r, c_i, c_d, c_f, c_b = counts["READY"], counts["IN_PROGRESS"], counts["DONE"], counts["FAILED"], counts["BLOCKED"]
        lines.append(f"Summary: READY: {c_r} | IN_PROGRESS: {c_i} | DONE: {c_d} | FAILED: {c_f} | BLOCKED: {c_b} | ERROR: {counts['ERROR']}")
        lines.append("------------------------------------------------------------")
        for track_dir, meta in tracks:
            status_icon = {
                "READY": "READY",
                "IN_PROGRESS": "IN_PROGRESS",
                "DONE": "DONE",
                "FAILED": "FAILED",
                "BLOCKED": "BLOCKED",
            }.get(meta.status, meta.status)
            lines.append(f"- [{status_icon}] {meta.slug} ({meta.track_type})")
            if meta.blocked_by:
                lines.append(f"  Blocked by: {meta.blocked_by}")
            if meta.depends_on:
                lines.append(f"  Depends on: {meta.depends_on}")
            if meta.repo:
                lines.append(f"  Repo:       {meta.repo}")
            if meta.receipts_path:
                lines.append(f"  Receipts:   {meta.receipts_path}")
            if meta.failure_reason:
                lines.append(f"  Error:      {meta.failure_reason}")
            if meta.updated_at:
                lines.append(f"  Updated:    {meta.updated_at}")
    lines.append("============================================================")
    return "\n".join(lines)
