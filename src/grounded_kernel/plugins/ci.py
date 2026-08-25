"""GKH CI Plugin (ci).

Provides `k.ci(path=None, verify_cmd=None, budget=600)`:
- Resolves repo and verification command from registry
- Executes gate, streams full output to persistent log file
- Returns compact digest (pass/fail, counts, top-5 failure signatures, log path)
- Ensures output bounded by budget regardless of log size
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Dict, Any, List, Optional

from ..responses import Response
from ..registry import RepoRegistry, get_registry_path


_MANIFEST = {
    "name": "ci",
    "purpose": "ci gate runner with compact digest and failure signatures",
}

VERBS = {
    "ci": "ci(path: str = None, verify_cmd: str = None) -> compact gate digest with failure signatures",
}


def manifest() -> Dict[str, str]:
    return dict(_MANIFEST)


def _extract_test_counts(output: str) -> tuple[int, int, int, float]:
    """Extract total, passed, failed, duration from test output."""
    total = 0
    passed = 0
    failed = 0
    duration = 0.0

    # Python unittest: "Ran 12 tests in 0.045s"
    m_ran = re.search(r"Ran (\d+) tests? in ([\d\.]+)s", output)
    if m_ran:
        total = int(m_ran.group(1))
        duration = float(m_ran.group(2))
        if "OK" in output:
            passed = total
            failed = 0
        else:
            m_fail = re.search(r"FAILED \((?:failures=(\d+))?(?:, )?(?:errors=(\d+))?\)", output)
            f_count = int(m_fail.group(1) or 0) if m_fail else 0
            e_count = int(m_fail.group(2) or 0) if m_fail else 0
            failed = f_count + e_count
            passed = max(0, total - failed)
        return total, passed, failed, duration

    # Cargo test: "test result: ok. 15 passed; 0 failed; 0 ignored"
    m_cargo = re.search(r"test result: (ok|FAILED)\. (\d+) passed; (\d+) failed", output)
    if m_cargo:
        passed = int(m_cargo.group(2))
        failed = int(m_cargo.group(3))
        total = passed + failed
        return total, passed, failed, duration

    return total, passed, failed, duration


def _extract_failure_signatures(output: str, limit: int = 5) -> List[str]:
    """Extract up to top-N failure signatures."""
    signatures = []
    lines = output.splitlines()
    for i, line in enumerate(lines):
        line_s = line.strip()
        if line_s.startswith("FAIL:") or line_s.startswith("ERROR:") or "AssertionError:" in line_s or line_s.startswith("error[E") or "panicked at" in line_s:
            if line_s not in signatures:
                signatures.append(line_s[:200])
        if len(signatures) >= limit:
            break
    return signatures


def ci(
    ctx,
    path: Optional[str] = None,
    verify_cmd: Optional[str] = None,
    budget: int = 600,
) -> Response:
    """Execute repository CI gate, log full output to disk, and return compact digest."""
    receipts: list = []
    p = Path(path).resolve() if path else Path(ctx._kernel._cwd).resolve()

    # 1. Resolve verification command
    cmd_str = verify_cmd
    if not cmd_str:
        reg = RepoRegistry(get_registry_path())
        for entry in reg.list_all().values():
            entry_p = Path(entry.get("path", "")).resolve()
            if entry_p == p:
                cmd_str = entry.get("verify_cmd")
                break

    if not cmd_str:
        if (p / "Cargo.toml").exists():
            cmd_str = "cargo test --lib"
        elif (p / ".venv").exists():
            cmd_str = ".venv/bin/python -m unittest"
        else:
            cmd_str = "python3 -m unittest"

    # 2. Run verification command
    res = ctx.run(["bash", "-c", cmd_str], receipts, cwd=str(p))

    # 3. Log full output to disk
    log_dir = Path.home() / ".gkh" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = int(time.time() * 1000)
    log_file = log_dir / f"ci_{p.name}_{ts}.log"

    combined_output = f"CMD: {cmd_str}\nRETURNCODE: {res.returncode}\n--- STDOUT ---\n{res.stdout}\n--- STDERR ---\n{res.stderr}\n"
    log_file.write_text(combined_output, encoding="utf-8")

    # 4. Parse digest
    full_output = f"{res.stdout}\n{res.stderr}"
    total_tests, passed_tests, failed_tests, duration = _extract_test_counts(full_output)
    failure_sigs = _extract_failure_signatures(full_output, limit=5)

    verdict = "pass" if res.returncode == 0 else "fail"
    payload = {
        "available": True,
        "verdict": verdict,
        "path": str(p),
        "verify_cmd": cmd_str,
        "total_tests": total_tests,
        "passed_tests": passed_tests,
        "failed_tests": failed_tests,
        "duration_s": duration,
        "failure_signatures": failure_sigs,
        "log_path": str(log_file),
    }

    return ctx.respond(payload, receipts, budget=budget)
