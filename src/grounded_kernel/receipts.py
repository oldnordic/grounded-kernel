"""Command execution and receipts.

Every external command the kernel runs produces a CommandReceipt: exact argv,
cwd, return code, full raw stdout/stderr, timestamp, duration. Receipts are
the anchor of the honesty pillar — a verdict is only as good as the receipt
behind it, and `Kernel.rerun` re-executes them.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import signal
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
    sha256: str = ""
    prev_sha256: str = ""

    def seal(self, prev_sha256: str = "") -> "CommandReceipt":
        """Deterministically seal this receipt with a SHA-256 hash chaining to prev_sha256."""
        body = {
            "argv": list(self.argv),
            "cwd": self.cwd,
            "returncode": self.returncode,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "started_at": self.started_at,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "stdin": self.stdin,
            "sha256": "",
            "prev_sha256": prev_sha256,
        }
        canonical = json.dumps(body, separators=(",", ":"), sort_keys=True)
        h = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return dataclasses.replace(self, sha256=h, prev_sha256=prev_sha256)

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
            "sha256": self.sha256,
            "prev_sha256": self.prev_sha256,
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
    proc = None
    try:
        proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.PIPE if input_text is not None else None,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        stdout, stderr = proc.communicate(input=input_text, timeout=timeout)
        receipt = CommandReceipt(
            argv=tuple(argv),
            cwd=str(cwd),
            returncode=proc.returncode,
            stdout=stdout,
            stderr=stderr,
            started_at=started.isoformat(),
            duration_ms=int((time.monotonic() - t0) * 1000),
            stdin=input_text or "",
        )
        return receipt.seal()
    except subprocess.TimeoutExpired as exc:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                stdout, stderr = proc.communicate(timeout=1.0)
            except Exception:
                stdout = _as_text(exc.stdout)
                stderr = _as_text(exc.stderr)
        else:
            stdout = _as_text(exc.stdout)
            stderr = _as_text(exc.stderr)
        receipt = CommandReceipt(
            argv=tuple(argv),
            cwd=str(cwd),
            returncode=-1,
            stdout=_as_text(stdout),
            stderr=_as_text(stderr)
            + f"\n[grounded-kernel] TIMEOUT after {timeout}s; output above is partial.",
            started_at=started.isoformat(),
            duration_ms=int((time.monotonic() - t0) * 1000),
            timed_out=True,
            stdin=input_text or "",
        )
        return receipt.seal()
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
    except BaseException:
        # Interrupted by something other than the command's own timeout (for
        # example a guard deadline signal). Never leave the child tree running.
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                proc.communicate(timeout=1.0)
            except Exception:
                pass
        raise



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
