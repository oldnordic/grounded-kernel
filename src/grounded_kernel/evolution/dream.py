"""Continuous Memory Dream Consolidation for Grounded Kernel Harness (GKH)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class DreamReport:
    threads_scanned: int
    threads_deduplicated: int
    new_invariants_distilled: list[str] = field(default_factory=list)
    rules_scanned: int = 0
    rules_pruned: list[dict] = field(default_factory=list)
    active_rules_remaining: int = 0
    sqlite_bytes_saved: int = 0
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MemoryDreamer:
    """Offline reflection and memory consolidation engine."""

    @classmethod
    def consolidate_threads(
        cls, threads: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Cluster overlapping threads and distill new invariants."""
        if not threads:
            return [], []

        seen_titles: dict[str, dict[str, Any]] = {}
        deduped_threads: list[dict[str, Any]] = []
        new_invariants: list[str] = []

        for th in threads:
            title_key = th.get("title", "").strip().lower()
            # If title is very similar to an existing one, consolidate
            if title_key and title_key in seen_titles:
                existing = seen_titles[title_key]
                # Merge summary and invariants
                combined_summary = (
                    f"{existing.get('summary', '')} | {th.get('summary', '')}"
                ).strip(" |")
                existing["summary"] = combined_summary
                
                # Combine invariants
                try:
                    inv1 = json.loads(existing.get("invariants", "[]")) if isinstance(existing.get("invariants"), str) else existing.get("invariants", [])
                    inv2 = json.loads(th.get("invariants", "[]")) if isinstance(th.get("invariants"), str) else th.get("invariants", [])
                    merged_inv = list(dict.fromkeys(inv1 + inv2))
                    existing["invariants"] = json.dumps(merged_inv)
                except Exception:
                    pass
            else:
                if title_key:
                    seen_titles[title_key] = th
                deduped_threads.append(th)

            # Invariant distillation heuristic
            summary_text = th.get("summary", "").lower()
            if "fail" in summary_text or "error" in summary_text or "violation" in summary_text:
                if "never" not in summary_text and "must" not in summary_text:
                    inv = f"Verify invariants before closing thread: {th.get('title', 'subtask')}"
                    if inv not in new_invariants:
                        new_invariants.append(inv)

        return deduped_threads, new_invariants

    @classmethod
    def prune_rotted_rules(
        cls, rules: list[dict[str, Any]], min_utility: float = 0.20
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Separate active rules from rotted rules based on utility floor."""
        active: list[dict[str, Any]] = []
        pruned: list[dict[str, Any]] = []

        for r in rules:
            try:
                u = float(r.get("utility", 1.0))
            except (ValueError, TypeError):
                u = 1.0

            if u < min_utility:
                pruned.append(r)
            else:
                active.append(r)

        return active, pruned

    @classmethod
    def run_dream_pass(
        cls,
        kernel: Any,
        min_utility: float = 0.20,
        dry_run: bool = False,
        archive_db_path: str | Path | None = None,
    ) -> DreamReport:
        """Run complete memory consolidation pass over SQLite thread archive and rule seed."""
        # 1. Resolve SQLite archive DB — GKH-owned only. Atheneum's memory DB
        # is daemon-held and CLI-only; the dream pass must never open it.
        db_path = (
            Path(archive_db_path)
            if archive_db_path is not None
            else Path(kernel._cwd) / ".gkh" / "archive.db"
        )

        threads_scanned = 0
        threads_deduped_count = 0
        distilled_invariants: list[str] = []
        bytes_saved = 0

        # Read SQLite threads
        if db_path.exists():
            initial_size = db_path.stat().st_size
            try:
                with closing(sqlite3.connect(str(db_path))) as conn:
                    conn.row_factory = sqlite3.Row
                    # Check if table exists
                    cursor = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name='threads_archive'"
                    )
                    if cursor.fetchone():
                        rows = conn.execute("SELECT * FROM threads_archive").fetchall()
                        raw_threads = [dict(r) for r in rows]
                        threads_scanned = len(raw_threads)
                        
                        deduped_threads, distilled_invariants = cls.consolidate_threads(raw_threads)
                        threads_deduped_count = threads_scanned - len(deduped_threads)

                        if not dry_run and threads_deduped_count > 0:
                            conn.execute("DELETE FROM threads_archive")
                            for th in deduped_threads:
                                conn.execute(
                                    """
                                    INSERT INTO threads_archive
                                    (thread_id, session_id, title, status, summary, invariants, node_ids, created_at, closed_at)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        th.get("thread_id"),
                                        th.get("session_id"),
                                        th.get("title"),
                                        th.get("status"),
                                        th.get("summary"),
                                        th.get("invariants"),
                                        th.get("node_ids"),
                                        th.get("created_at"),
                                        th.get("closed_at"),
                                    ),
                                )
                            conn.commit()
                            conn.execute("VACUUM")
                if not dry_run:
                    final_size = db_path.stat().st_size
                    bytes_saved = max(0, initial_size - final_size)
            except Exception:
                pass

        # 2. Scan and prune rule graph seed
        rules_scanned = 0
        rules_pruned: list[dict[str, Any]] = []
        active_rules_remaining = 0

        seed_path = Path(kernel._cwd) / "data" / "rule_graph_seed.json"
        if seed_path.exists():
            try:
                with open(seed_path, "r", encoding="utf-8") as f:
                    all_rules = json.load(f)
                if isinstance(all_rules, list):
                    rules_scanned = len(all_rules)
                    active_rules, rules_pruned = cls.prune_rotted_rules(
                        all_rules, min_utility=min_utility
                    )
                    active_rules_remaining = len(active_rules)

                    if not dry_run and rules_pruned:
                        with open(seed_path, "w", encoding="utf-8") as f:
                            json.dump(active_rules, f, indent=2)
            except Exception:
                pass

        return DreamReport(
            threads_scanned=threads_scanned,
            threads_deduplicated=threads_deduped_count,
            new_invariants_distilled=distilled_invariants,
            rules_scanned=rules_scanned,
            rules_pruned=rules_pruned,
            active_rules_remaining=active_rules_remaining,
            sqlite_bytes_saved=bytes_saved,
            dry_run=dry_run,
        )
