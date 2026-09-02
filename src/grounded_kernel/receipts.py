"""Command execution and receipts.

Every external command the kernel runs produces a CommandReceipt: exact argv,
cwd, return code, full raw stdout/stderr, timestamp, duration. Receipts are
the anchor of the honesty pillar — a verdict is only as good as the receipt
behind it, and `Kernel.rerun` re-executes them.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from .errors import KernelError


@dataclass(frozen=True)
class CommandReceipt:
    """Immutable record of one executed external command."""

    argv: tuple[str, ...]
    cwd: str
    returncode: int
    stdout: str
    stderr: str
    started_at: str  # ISO-8601 UTC
    duration_ms: int
    timed_out: bool = False
    stdin: str = ""  # exact text piped to the process's stdin ("" = nothing piped)

    def to_dict(self) -> dict:
        return {
            "argv": list(self.argv),
            "cwd": self.cwd,
            "returncode": self.returncode,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "started_at": self.started_at,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "stdin": self.stdin,
        }


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_command(
    argv: list[str],
    cwd: str,
    timeout: int,
    env: dict | None = None,
    input_text: str | None = None,
) -> CommandReceipt:
    """Run argv with a hard timeout. Never raises for a non-zero exit.

    When input_text is given it is piped to the process's stdin and recorded
    verbatim on the receipt's stdin field, so provenance captures what went
    in, not just what came out.

    Raises KernelError only when the executable itself is missing, because
    that is a harness/environment bug the caller must fix, not a result.
    A timeout is a *result*, recorded honestly on the receipt.
    """
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace",
            timeout=timeout, input=input_text,
        )
        return CommandReceipt(
            argv=tuple(argv),
            cwd=str(cwd),
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            started_at=started.isoformat(),
            duration_ms=int((time.monotonic() - t0) * 1000),
            stdin=input_text or "",
        )
    except subprocess.TimeoutExpired as exc:
        return CommandReceipt(
            argv=tuple(argv),
            cwd=str(cwd),
            returncode=-1,
            stdout=_as_text(exc.stdout),
            stderr=_as_text(exc.stderr)
            + f"\n[grounded-kernel] TIMEOUT after {timeout}s; output above is partial.",
            started_at=started.isoformat(),
            duration_ms=int((time.monotonic() - t0) * 1000),
            timed_out=True,
            stdin=input_text or "",
        )
    except FileNotFoundError as exc:
        cmd_name = argv[0] if argv else ""
        hint = ""
        if cmd_name and any(ch in str(cmd_name) for ch in ("|", ">", ";", "&", "'", '"', "(", ")")):
            hint = (
                " The command contains shell syntax (pipes/redirects/quotes) — k.exec does NOT run a shell. "
                "Either pass an argv array (['find', path, '-name', pattern]) or wrap in ['sh', '-c', 'your shell line']."
            )
        raise KernelError(
            f"required CLI not found on PATH: {cmd_name!r} ({exc}). "
            "The kernel orchestrates real local CLIs; install it or fix PATH." + hint
        ) from exc
    except OSError as exc:
        return CommandReceipt(
            argv=tuple(argv),
            cwd=str(cwd),
            returncode=-1,
            stdout="",
            stderr=f"[grounded-kernel] OS ERROR: {exc}",
            started_at=started.isoformat(),
            duration_ms=int((time.monotonic() - t0) * 1000),
            timed_out=False,
            stdin=input_text or "",
        )



def parse_tool_json(stdout: str):
    """Parse JSON out of a tool's stdout, tolerating banner lines.

    magellan prints a `Using SQLite backend: ...` banner before its JSON
    envelope; atheneum may print pretty-printed JSON. Returns the parsed
    object, or None if no JSON value is present.
    """
    for i, ch in enumerate(stdout):
        if ch in "{[":
            try:
                return json.JSONDecoder().raw_decode(stdout[i:])[0]
            except json.JSONDecodeError:
                continue
    return None
