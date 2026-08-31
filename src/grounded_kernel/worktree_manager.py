"""Ephemeral Worktree Sandbox Manager for Distributed/Concurrent Executions."""

from __future__ import annotations

import contextlib
import os
import shutil
from pathlib import Path
from typing import Generator

from .receipts import run_command


class EphemeralWorktreeManager:
    """Provisions and reliably tears down isolated git worktrees."""

    def __init__(self, repo_root: str, base_dir: str | None = None) -> None:
        self.repo_root = str(Path(repo_root).resolve())
        repo_name = Path(self.repo_root).name
        self.base_dir = str(Path(base_dir).resolve()) if base_dir else f"/tmp/gkh-worktrees/{repo_name}"
        Path(self.base_dir).mkdir(parents=True, exist_ok=True)

    def create_worktree(self, session_id: str, base_ref: str = "HEAD") -> Path:
        """Creates an ephemeral git worktree branched from base_ref."""
        wt_path = Path(self.base_dir) / session_id
        if wt_path.exists():
            self.remove_worktree(session_id)

        branch_name = f"gkh-ephemeral-{session_id}"
        res = run_command(
            ["git", "worktree", "add", "-b", branch_name, str(wt_path), base_ref],
            cwd=self.repo_root,
            timeout=30,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Failed to create git worktree at '{wt_path}': {res.stderr or res.stdout}")
        return wt_path

    def remove_worktree(self, session_id: str) -> None:
        """Forcibly removes an ephemeral git worktree and deletes its tracking branch."""
        wt_path = Path(self.base_dir) / session_id
        branch_name = f"gkh-ephemeral-{session_id}"

        # 1. git worktree remove
        if wt_path.exists():
            run_command(["git", "worktree", "remove", "--force", str(wt_path)], cwd=self.repo_root, timeout=30)
            if wt_path.exists():
                shutil.rmtree(wt_path, ignore_errors=True)

        # 2. git branch deletion
        run_command(["git", "branch", "-D", branch_name], cwd=self.repo_root, timeout=15)
        run_command(["git", "worktree", "prune"], cwd=self.repo_root, timeout=15)

    @contextlib.contextmanager
    def lease(self, session_id: str, base_ref: str = "HEAD") -> Generator[Path, None, None]:
        """Context manager leasing an ephemeral worktree, guaranteed cleanup on exit."""
        wt_path = self.create_worktree(session_id, base_ref=base_ref)
        try:
            yield wt_path
        finally:
            self.remove_worktree(session_id)

    def scavenge_stale_worktrees(self) -> list[str]:
        """Cleans up all leftover ephemeral worktrees in base_dir."""
        cleaned = []
        base = Path(self.base_dir)
        if not base.exists():
            return cleaned

        for child in base.iterdir():
            if child.is_dir():
                session_id = child.name
                try:
                    self.remove_worktree(session_id)
                    cleaned.append(session_id)
                except Exception:
                    pass
        return cleaned
