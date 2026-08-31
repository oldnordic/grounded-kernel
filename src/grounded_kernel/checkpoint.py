"""GKH Episode State Persistence & Resumption Contract (Q13).

Provides versioned, atomic checkpointing of in-flight pipeline and driver state:
- Message history & compacted cards
- Current phase (DIRECTOR, INVESTIGATOR, MUTATOR, QA)
- Turn counter
- Provenance receipts so far
- Worktree diff & git head state
- Underlying HandoffManifest state

Guarantees contract integrity: stale/incompatible versions fail loudly.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .errors import KernelError
from .receipts import run_command

CHECKPOINT_CONTRACT_VERSION = 1


class CheckpointError(KernelError):
    """Base error for checkpoint serialization and loading failures."""
    pass


class CheckpointIncompatibleError(CheckpointError):
    """Raised when checkpoint format version does not match the contract version."""
    pass


@dataclass
class EpisodeCheckpoint:
    """Contract representation of an in-flight GKH episode checkpoint."""

    version: int
    campaign_id: str
    phase: str
    turn: int
    created_at: str
    updated_at: str
    spec_path: str
    verify_cmd: str
    targets: List[str]
    cwd: str
    manifest: Dict[str, Any]
    messages: List[Dict[str, Any]] = field(default_factory=list)
    receipts: List[Dict[str, Any]] = field(default_factory=list)
    worktree_diff: str = ""
    git_head: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> EpisodeCheckpoint:
        if not isinstance(data, dict):
            raise CheckpointError(f"Checkpoint data must be a JSON object, got {type(data).__name__}")

        version = data.get("version")
        if version != CHECKPOINT_CONTRACT_VERSION:
            raise CheckpointIncompatibleError(
                f"Incompatible checkpoint version: {version} (current contract version: {CHECKPOINT_CONTRACT_VERSION}). "
                "Checkpoints cannot be silently converted or resumed across incompatible schema versions."
            )

        required_fields = ["campaign_id", "phase", "turn", "spec_path", "verify_cmd", "targets", "cwd", "manifest"]
        missing = [f for f in required_fields if f not in data]
        if missing:
            raise CheckpointError(f"Checkpoint data is missing required fields: {', '.join(missing)}")

        return cls(
            version=version,
            campaign_id=data["campaign_id"],
            phase=data["phase"],
            turn=int(data["turn"]),
            created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
            updated_at=data.get("updated_at", datetime.now(timezone.utc).isoformat()),
            spec_path=data["spec_path"],
            verify_cmd=data["verify_cmd"],
            targets=list(data["targets"]),
            cwd=data["cwd"],
            manifest=dict(data["manifest"]),
            messages=list(data.get("messages", [])),
            receipts=list(data.get("receipts", [])),
            worktree_diff=data.get("worktree_diff", ""),
            git_head=data.get("git_head"),
            metadata=dict(data.get("metadata", {})),
        )

    @classmethod
    def from_json(cls, text: str) -> EpisodeCheckpoint:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as ex:
            raise CheckpointError(f"Failed to parse checkpoint JSON: {ex}") from ex
        return cls.from_dict(data)

    def save_atomic(self, path: Path) -> None:
        """Saves checkpoint to disk atomically using write-to-temp + fsync + atomic rename."""
        path = Path(path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.parent / f".tmp_{path.name}_{os.getpid()}_{int(time.time() * 1000)}"

        content = self.to_json(indent=2)
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    @classmethod
    def load(cls, path: Path | str) -> EpisodeCheckpoint:
        """Loads a checkpoint from disk, enforcing contract validation."""
        path = Path(path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Checkpoint file does not exist: {path}")
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as ex:
            if isinstance(ex, CheckpointError):
                raise
            raise CheckpointError(f"Failed to read checkpoint at {path}: {ex}") from ex
        return cls.from_json(text)


class CheckpointManager:
    """Manages in-flight episode checkpointing per campaign."""

    def __init__(self, campaign_id: str, cwd: Path | str, checkpoint_dir: Optional[Path | str] = None):
        self.campaign_id = campaign_id
        self.cwd = Path(cwd).resolve()
        if checkpoint_dir:
            self.checkpoint_dir = Path(checkpoint_dir).resolve()
        else:
            self.checkpoint_dir = self.cwd / "data" / "episodes"
        self.checkpoint_path = self.checkpoint_dir / f"{self.campaign_id}.json"
        self.created_at = datetime.now(timezone.utc).isoformat()

    def capture_worktree_diff(self) -> tuple[str, Optional[str]]:
        """Captures git diff and current git HEAD safely via run_command."""
        diff_text = ""
        git_head = None
        try:
            r_diff = run_command(["git", "diff", "HEAD"], cwd=str(self.cwd), timeout=10)
            if r_diff.returncode == 0:
                diff_text = r_diff.stdout
            r_head = run_command(["git", "rev-parse", "HEAD"], cwd=str(self.cwd), timeout=5)
            if r_head.returncode == 0:
                git_head = r_head.stdout.strip()
        except Exception:
            pass
        return diff_text, git_head

    def checkpoint_turn(
        self,
        phase: str,
        turn: int,
        spec_path: str,
        verify_cmd: str,
        targets: List[str],
        manifest: Dict[str, Any],
        messages: List[Dict[str, Any]],
        receipts: List[Dict[str, Any]],
        metadata: Optional[Dict[str, Any]] = None,
        max_tokens: Optional[int] = None,
    ) -> EpisodeCheckpoint:
        """Atomically persists a checkpoint after a turn completes.

        max_tokens, when given, is the driver's current (possibly
        length-truncation-escalated) generation budget. It rides in the
        free-form `metadata` field rather than a new dataclass field so
        older checkpoints without it still load under the same contract
        version - no schema bump needed for an additive, optional value.
        """
        diff_text, git_head = self.capture_worktree_diff()
        effective_metadata = dict(metadata or {})
        if max_tokens is not None:
            effective_metadata["llm_max_tokens"] = max_tokens
        cp = EpisodeCheckpoint(
            version=CHECKPOINT_CONTRACT_VERSION,
            campaign_id=self.campaign_id,
            phase=phase,
            turn=turn,
            created_at=self.created_at,
            updated_at=datetime.now(timezone.utc).isoformat(),
            spec_path=spec_path,
            verify_cmd=verify_cmd,
            targets=targets,
            cwd=str(self.cwd),
            manifest=manifest,
            messages=messages,
            receipts=receipts,
            worktree_diff=diff_text,
            git_head=git_head,
            metadata=effective_metadata,
        )
        cp.save_atomic(self.checkpoint_path)
        return cp

    @classmethod
    def resolve_checkpoint_file(cls, resume_target: str, cwd: Path | str) -> Path:
        """Resolves a resume argument (file path or campaign ID) to an absolute checkpoint path."""
        p = Path(resume_target)
        if p.is_file():
            return p.resolve()

        cwd_path = Path(cwd).resolve()
        candidates = [
            cwd_path / "data" / "episodes" / f"{resume_target}.json",
            cwd_path / "data" / "episodes" / resume_target,
            cwd_path / ".gkh" / "episodes" / f"{resume_target}.json",
            cwd_path / ".gkh" / "episodes" / resume_target,
            cwd_path / f"{resume_target}.json",
            cwd_path / resume_target,
        ]
        for c in candidates:
            if c.is_file():
                return c.resolve()

        candidate_strs = "\n".join(f" - {c}" for c in candidates)
        raise FileNotFoundError(
            f"Could not locate checkpoint for '{resume_target}'. Checked:\n{candidate_strs}"
        )
