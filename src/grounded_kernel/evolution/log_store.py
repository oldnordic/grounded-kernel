"""SQLite FTS5 Log and Trace Store for Grounded Kernel Harness.

Indexes turn-by-turn sandbox receipts, stdout/stderr, diffs, and reproduction scripts
into a full-text search database so the Meta-Agent can recall proven commands.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class TraceRecord:
    session_id: str
    task_id: str
    turn: int
    command: str
    stdout_sample: str
    stderr_sample: str
    diff_sample: str
    created_at: str


class LogStore:
    """Full-text indexed trace store for past kernel executions."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            db_dir = Path.home() / ".atheneum"
            db_dir.mkdir(parents=True, exist_ok=True)
            db_path = db_dir / "gkh_traces.db"
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS traces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    task_id TEXT,
                    turn INTEGER,
                    command TEXT,
                    stdout_sample TEXT,
                    stderr_sample TEXT,
                    diff_sample TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS traces_fts USING fts5(
                    command,
                    stdout_sample,
                    stderr_sample,
                    diff_sample,
                    content='traces',
                    content_rowid='id'
                )
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS traces_ai AFTER INSERT ON traces BEGIN
                    INSERT INTO traces_fts(rowid, command, stdout_sample, stderr_sample, diff_sample)
                    VALUES (new.id, new.command, new.stdout_sample, new.stderr_sample, new.diff_sample);
                END;
            """)

    def insert_trace(
        self,
        session_id: str,
        task_id: str,
        turn: int,
        command: str,
        stdout_sample: str = "",
        stderr_sample: str = "",
        diff_sample: str = "",
    ) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("""
                INSERT INTO traces (session_id, task_id, turn, command, stdout_sample, stderr_sample, diff_sample)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                session_id,
                task_id,
                turn,
                command[:2000],
                stdout_sample[:2000],
                stderr_sample[:2000],
                diff_sample[:4000],
            ))

    def search_traces(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Run full-text search against historical commands, outputs, and diffs."""
        # Sanitize query for FTS5
        clean_query = "".join(c if c.isalnum() or c in " _-" else " " for c in query).strip()
        if not clean_query:
            return []

        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
                SELECT t.session_id, t.task_id, t.turn, t.command, t.stdout_sample, t.diff_sample
                FROM traces_fts f
                JOIN traces t ON f.rowid = t.id
                WHERE traces_fts MATCH ?
                ORDER BY rank
                LIMIT ?
            """, (clean_query, limit))
            return [dict(row) for row in cursor.fetchall()]
