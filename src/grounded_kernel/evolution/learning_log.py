"""GKH Evolutionary Learning Log and Lineage Tracker.

Ported and extended from darwinian_evolver for benchmark problem solving.
Maintains a persistent SQLite lineage of candidate strategies, reproduction scripts,
patches, fitness scores, and post-mortem reflections.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


@dataclass
class EpisodeOrganism:
    """Represents a single candidate strategy / episode attempt."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    parent_id: Optional[str] = None
    task_id: str = ""
    iteration: int = 0
    strategy_summary: str = ""
    target_files: list[str] = field(default_factory=list)
    reproduction_code: str = ""
    reproduction_passed: bool = False
    patch_diff: str = ""
    test_output: str = ""
    fitness: float = 0.0
    status: str = "pending"  # "pending", "resolved", "failed", "rejected"
    reflection: str = ""
    tokens_used: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def compute_fitness(self, tests_passed: int = 0, total_tests: int = 1) -> float:
        """Computes fitness: 0.3 * repro + 0.3 * patch + 0.4 * (passed/total)."""
        repro_score = 0.3 if self.reproduction_passed else 0.0
        patch_score = 0.3 if bool(self.patch_diff and self.patch_diff.strip()) else 0.0
        test_ratio = (tests_passed / max(1, total_tests)) * 0.4
        self.fitness = round(repro_score + patch_score + test_ratio, 4)
        return self.fitness


class EvolutionaryLog:
    """SQLite-backed persistent lineage tree for task strategies."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            db_dir = Path.home() / ".atheneum"
            db_dir.mkdir(parents=True, exist_ok=True)
            db_path = db_dir / "evolution_log.db"
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS organisms (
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
                    created_at TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_task ON organisms(task_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_parent ON organisms(parent_id)")

    def add_organism(self, org: EpisodeOrganism) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO organisms VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
            """, (
                org.id,
                org.parent_id,
                org.task_id,
                org.iteration,
                org.strategy_summary,
                json.dumps(org.target_files),
                org.reproduction_code,
                1 if org.reproduction_passed else 0,
                org.patch_diff,
                org.test_output,
                org.fitness,
                org.status,
                org.reflection,
                org.tokens_used,
                org.created_at,
            ))

    def get_organism(self, org_id: str) -> Optional[EpisodeOrganism]:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT * FROM organisms WHERE id = ?", (org_id,)).fetchone()
            if not row:
                return None
            return self._row_to_org(row)

    def get_lineage(self, org_id: str) -> list[EpisodeOrganism]:
        """Traverse from org_id up to the root parent."""
        lineage = []
        curr_id = org_id
        while curr_id:
            org = self.get_organism(curr_id)
            if not org:
                break
            lineage.append(org)
            curr_id = org.parent_id
        return lineage

    def get_task_population(self, task_id: str, limit: int = 20) -> list[EpisodeOrganism]:
        """Fetch organisms for a specific task ordered by fitness descending."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM organisms WHERE task_id = ? ORDER BY fitness DESC, iteration ASC LIMIT ?",
                (task_id, limit),
            ).fetchall()
            return [self._row_to_org(r) for r in rows]

    def _row_to_org(self, row: tuple) -> EpisodeOrganism:
        return EpisodeOrganism(
            id=row[0],
            parent_id=row[1],
            task_id=row[2],
            iteration=row[3],
            strategy_summary=row[4],
            target_files=json.loads(row[5]) if row[5] else [],
            reproduction_code=row[6],
            reproduction_passed=bool(row[7]),
            patch_diff=row[8],
            test_output=row[9],
            fitness=row[10],
            status=row[11],
            reflection=row[12],
            tokens_used=row[13],
            created_at=row[14],
        )


class LearningLogView:
    """Formats evolutionary lineage and historical discoveries into compact prompt sections."""

    def __init__(self, log: EvolutionaryLog) -> None:
        self.log = log

    def render_context(self, task_id: str, current_parent_id: Optional[str] = None, max_chars: int = 5000) -> str:
        """Renders lineage guidance for the next worker episode.
        Scoped to the current lineage (ancestors of current_parent_id) when a parent is given,
        otherwise falls back to the task's overall population."""
        if current_parent_id:
            pop = self.log.get_lineage(current_parent_id)
        else:
            pop = self.log.get_task_population(task_id, limit=10)
        if not pop:
            return ""

        sections = []
        # 1. Best ancestor / parent reproduction script
        best_with_repro = next((o for o in pop if o.reproduction_passed and o.reproduction_code), None)
        if best_with_repro:
            sections.append(
                f"### [PROVEN REPRODUCTION SCRIPT (Fitness: {best_with_repro.fitness})]\n"
                f"```python\n{best_with_repro.reproduction_code[:500]}\n```"
            )

        # 2. Top target files confirmed in population
        all_targets = set()
        for o in pop:
            all_targets.update(o.target_files)
        if all_targets:
            sections.append(f"### [CONFIRMED TARGET FILES]: {', '.join(sorted(all_targets))}")

        # 3. Fatal dead ends / anti-patterns from failed attempts
        failures = [o for o in pop if o.fitness < 0.6 and o.reflection]
        if failures:
            notes = [f"- Attempt {f.iteration} ({f.status}): {f.reflection[:120]}" for f in failures[:3]]
            sections.append("### [ANTI-PATTERNS / DEAD ENDS TO AVOID]:\n" + "\n".join(notes))

        # 4. Most recent failed attempt failure details (test output tail and patch diff)
        failed_candidates = [o for o in pop if o.status != "resolved"]
        if failed_candidates:
            if current_parent_id:
                recent_failed = failed_candidates[0]
            else:
                recent_failed = max(failed_candidates, key=lambda o: o.iteration)
        else:
            recent_failed = None

        if recent_failed:
            if recent_failed.test_output and recent_failed.test_output.strip():
                test_tail = recent_failed.test_output.strip()[-1500:]
                sections.append(
                    f"### [MOST RECENT TEST FAILURE OUTPUT (Attempt {recent_failed.iteration})]:\n"
                    f"```\n{test_tail}\n```"
                )
            if recent_failed.patch_diff and recent_failed.patch_diff.strip():
                diff_sample = recent_failed.patch_diff.strip()[:2000]
                sections.append(
                    f"### [MOST RECENT FAILED PATCH (Attempt {recent_failed.iteration})]:\n"
                    f"```diff\n{diff_sample}\n```"
                )

        out = "\n\n".join(sections)
        return out[:max_chars]
