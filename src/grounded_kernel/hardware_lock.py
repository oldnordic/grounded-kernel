"""Hardware Lock & GPU Mutex Leasing for Distributed/Local Execution."""

from __future__ import annotations

import contextlib
import fcntl
import os
import time
from pathlib import Path
from typing import Generator


class HardwareLock:
    """Non-blocking/timed file lock manager for GPU and hardware leasing."""

    def __init__(self, lock_file: str = "/tmp/gkh-gpu.lock", timeout_seconds: float = 30.0) -> None:
        self.lock_file = str(lock_file)
        self.timeout_seconds = timeout_seconds
        self._fd: int | None = None
        self.is_locked = False

    def __enter__(self) -> "HardwareLock":
        self._cm = self.acquire()
        return self._cm.__enter__()

    def __exit__(self, exc_type, exc_val, exc_tb):
        if hasattr(self, "_cm"):
            return self._cm.__exit__(exc_type, exc_val, exc_tb)

    @contextlib.contextmanager
    def acquire(self) -> Generator[HardwareLock, None, None]:
        """Acquires exclusive lock with timeout; releases reliably on context exit."""
        Path(self.lock_file).parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.lock_file, os.O_CREAT | os.O_RDWR, 0o666)
        start_time = time.time()

        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._fd = fd
                    self.is_locked = True
                    break
                except (BlockingIOError, OSError):
                    if time.time() - start_time >= self.timeout_seconds:
                        raise TimeoutError(
                            f"Timed out after {self.timeout_seconds:.1f}s waiting for hardware lock on '{self.lock_file}'"
                        )
                    time.sleep(0.05)

            yield self

        finally:
            if self._fd is not None:
                try:
                    fcntl.flock(self._fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                self._fd = None
                self.is_locked = False


def gpu_lease(timeout_seconds: float = 30.0) -> HardwareLock:
    """Standard GPU lease helper for ROCm/HIP benchmarks."""
    return HardwareLock(lock_file="/tmp/gkh-gpu.lock", timeout_seconds=timeout_seconds)
