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
