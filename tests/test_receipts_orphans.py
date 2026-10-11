"""Fail-first test verifying that command timeouts kill the entire process group without leaving orphaned grandchildren."""

import os
import subprocess
import time
from grounded_kernel.receipts import run_command


def test_command_timeout_kills_orphaned_grandchildren():
    """Verify that a process tree (e.g. bash spawning a grandchild process) is killed on timeout."""
    marker = f"test_orphan_leak_{os.getpid()}_{int(time.time())}"
    # Spawn bash which starts a detached background Python process and waits
    cmd = ["bash", "-c", f"(python3 -c 'import time; time.sleep(45)' {marker}) & wait"]
    
    receipt = run_command(cmd, cwd="/tmp", timeout=1)
    assert receipt.timed_out is True
    
    # Wait a brief moment to allow signal delivery
    time.sleep(0.3)
    
    # Check if the grandchild process is still alive
    check = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
    pids = check.stdout.strip().split()
    
    # Clean up any leaked processes if assertion fails
    if pids:
        for p in pids:
            try:
                os.kill(int(p), 9)
            except OSError:
                pass
                
    # Strict fail-first assertion: NO grandchild processes should survive
    assert len(pids) == 0, f"Found leaked orphan grandchild PIDs: {pids} for marker {marker}"


def test_exception_interrupting_run_command_kills_process_group():
    """A non-timeout interruption (e.g. a guard deadline signal) must not leak the child tree."""
    import signal

    marker = f"test_interrupt_leak_{os.getpid()}_{int(time.time())}"
    cmd = ["bash", "-c", f"(python3 -c \"import time; time.sleep(45)\" {marker}) & wait"]

    class Interrupted(BaseException):
        pass

    def raise_interrupt(signum, frame):
        raise Interrupted()

    old = signal.signal(signal.SIGALRM, raise_interrupt)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    try:
        try:
            run_command(cmd, cwd="/tmp", timeout=30)
        except Interrupted:
            pass
        else:
            raise AssertionError("interruption was swallowed")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, old)

    time.sleep(0.3)
    check = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
    pids = check.stdout.strip().split()
    for p in pids:
        try:
            os.kill(int(p), 9)
        except OSError:
            pass
    assert len(pids) == 0, f"Found leaked orphan PIDs after interruption: {pids}"
