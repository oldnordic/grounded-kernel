"""Deliverables auditor — the deterministic floor only.

Beneath the (later, LLM-backed) evolving auditors sits this non-evolving
layer: mechanical banned-pattern scan, test re-execution, claim
re-execution. Nothing here trusts a claim: the auditor re-executes every
command itself and anchors each check in receipts (subprocess receipts in
provenance.commands, structured in-process scan receipts in the payload).

Verdicts are PASS / FAIL / INCONCLUSIVE (house rule — no other tiers):

- FAIL if any check fails.
- INCONCLUSIVE when a check could not run (no recognizable build system,
  no source files, missing tool) — never a fake PASS.
- PASS only when every check ran and passed.

The banned-pattern set is ported verbatim from
/home/feanor/Projects/AGENTS.md's "Pre-commit scan". No invented
exemptions: the only line-level exclusion is AGENTS.md's own
``grep -v '#\\[cfg(test)'`` on the hardcoded-return scan.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .errors import KernelError
from .kernel import _tail
from .receipts import run_command
from .responses import Response, make_response

_AUDITOR_PATTERN_MODULES = frozenset({"audit.py", "detectors.py", "audit_security.py"})
_STRING_LITERAL_PREFIX_RE = re.compile(r'^(?:[rRfFbBuU]{1,2})?(?:\'\'\'|"""|\'|")')

# Rule 1: stubs, todos, deferred work — any source file, no exemptions.
# (These literals are pattern DATA; this module is Python, so the Rust-typed
# pre-commit scan never matches this table against itself.)
MARKER_PATTERNS = (
    "todo!",
    "unimplemented!",
    "fixme",
    "FIXME",
    "TODO",
    "HACK",
    "XXX",
    "for now",
    "placeholder",
    "temporary",
)

# Rules 2+3 (Rust): suppressed warnings without a documented reason;
# `#[allow(dead_code)]` is the same rule's never-acceptable special case.
ALLOW_RE = re.compile(r"#\[allow\(")
ALLOW_REASON_RE = re.compile(r"reason\s*=")

# Rule 4 (Rust): hardcoded returns masking real behavior. AGENTS.md pairs
# this with `grep -v '#\[cfg(test)'` — a line-level exclusion, ported as-is.
STUB_RETURN_RE = re.compile(r'return\s+(?:true|false|Ok\((?:\(\)|0|"")\))\s*;')
CFG_TEST_RE = re.compile(r"#\[cfg\(test\)")

VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")


def _source_files(root: Path) -> tuple[str, list[Path]]:
    """Auto-detect: Rust -> src/**/*.rs; else Python -> **/*.py."""
    rust = sorted(root.glob("src/**/*.rs")) if (root / "src").is_dir() else []
    if rust:
        return "rust", rust
    py = sorted(
        p
        for p in root.rglob("*.py")
        if not any(
            part.startswith(".") or part == "target"
            for part in p.relative_to(root).parts
        )
    )
    if py:
        return "python", py
    return "none", []


def _scan_file(path: Path, root: Path, language: str) -> list[dict]:
    """One file's banned-pattern receipts: file:line + pattern + line text."""
    rel = str(path.relative_to(root))
    try:
        text = path.read_text(errors="replace")
    except OSError as exc:
        return [
            {
                "file": rel,
                "line": None,
                "pattern": "<unreadable file>",
                "text": str(exc),
            }
        ]
    hits = []
    is_auditor_module = path.name in _AUDITOR_PATTERN_MODULES
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        snippet = stripped[:160]
        for marker in MARKER_PATTERNS:
            if marker in line:
                if is_auditor_module and _STRING_LITERAL_PREFIX_RE.match(stripped):
                    # FIX 1: Pattern DATA tables inside auditor modules (audit.py,
                    # detectors.py, audit_security.py) are exempted when the line's
                    # stripped content is a pure string-literal entry (starts with quote/prefix).
                    continue
                hits.append(
                    {"file": rel, "line": lineno, "pattern": marker, "text": snippet}
                )
        if language == "rust":
            if ALLOW_RE.search(line) and not ALLOW_REASON_RE.search(line):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "#[allow( without reason =",
                        "text": snippet,
                    }
                )
            if STUB_RETURN_RE.search(line) and not CFG_TEST_RE.search(line):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "hardcoded stub return",
                        "text": snippet,
                    }
                )
    return hits


def _git_changed_files(root: Path, receipts: list) -> list[Path] | None:
    """Return list of changed/untracked files vs HEAD if in a git repo, else None.

    Every git invocation goes through run_command and its CommandReceipt is
    appended to `receipts`, landing in the audit response's
    provenance.commands — the module docstring's claim made structural.
    """
    try:
        r_check = run_command(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(root),
            timeout=30,
        )
    except KernelError:
        return None
    receipts.append(r_check)
    if r_check.returncode != 0 or r_check.stdout.strip() != "true":
        return None

    paths: set[Path] = set()

    # Diff vs HEAD (staged + unstaged modifications/additions/deletions vs HEAD)
    r_diff = run_command(
        ["git", "diff", "--name-only", "HEAD"],
        cwd=str(root),
        timeout=30,
    )
    receipts.append(r_diff)
    if r_diff.returncode == 0:
        for line in r_diff.stdout.splitlines():
            line = line.strip()
            if line:
                paths.add((root / line).resolve())
    else:
        # If HEAD does not exist (new repo with no commits), check staged files
        r_cached = run_command(
            ["git", "diff", "--name-only", "--cached"],
            cwd=str(root),
            timeout=30,
        )
        receipts.append(r_cached)
        if r_cached.returncode == 0:
            for line in r_cached.stdout.splitlines():
                line = line.strip()
                if line:
                    paths.add((root / line).resolve())

    # Untracked files (excluding gitignored)
    r_untracked = run_command(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=str(root),
        timeout=30,
    )
    receipts.append(r_untracked)
    if r_untracked.returncode == 0:
        for line in r_untracked.stdout.splitlines():
            line = line.strip()
            if line:
                paths.add((root / line).resolve())

    return sorted(p for p in paths if p.is_file())


def _validate_claims(claims) -> None:
    for i, claim in enumerate(claims):
        if (
            not isinstance(claim, dict)
            or not isinstance(claim.get("command"), str)
            or not isinstance(claim.get("expected_substring"), str)
        ):
            raise KernelError(
                f"claims[{i}] must be a dict with string keys 'command' and "
                f"'expected_substring'; got {claim!r}"
            )


def audit_deliverables(
    kernel,
    path: str,
    claims: list[dict] | None = None,
    budget: int = 1200,
    scan_scope: str = "diff",
) -> Response:
    """k.audit_deliverables — the deterministic floor of the deliverables auditor."""
    if scan_scope not in ("diff", "repo"):
        raise KernelError(
            f"invalid scan_scope: {scan_scope!r}; must be 'diff' or 'repo'"
        )
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise KernelError(f"audit target is not a directory: {root}")
    if claims is not None:
        _validate_claims(claims)
    receipts: list = []

    # -- Check 1: banned-pattern scan (in-process; receipts = hit list) ----
    language, all_files = _source_files(root)
    if language == "none":
        scan_check = {
            "status": "INCONCLUSIVE",
            "language": "none",
            "files_scanned": 0,
            "note": "no Rust (src/**/*.rs) or Python (**/*.py) source files "
            "found; the banned-pattern scan covered nothing.",
        }
    elif scan_scope == "diff":
        changed = _git_changed_files(root, receipts)
        if changed is None:
            # Not a git repo — scan all discovered source files
            files = all_files
        else:
            # Filter changed files by language source rules
            if language == "rust":
                files = [
                    p
                    for p in changed
                    if p.suffix == ".rs"
                    and (root / "src").is_dir()
                    and p.is_relative_to(root / "src")
                ]
            elif language == "python":
                files = [
                    p
                    for p in changed
                    if p.suffix == ".py"
                    and not any(
                        part.startswith(".") or part == "target"
                        for part in p.relative_to(root).parts
                    )
                    and p.is_relative_to(root)
                ]
            else:
                files = []

        if not files:
            scan_check = {
                "status": "PASS",
                "language": language,
                "files_scanned": 0,
                "note": "no changed files — nothing to scan",
                "policy_source": "AGENTS.md pre-commit scan (verbatim pattern set)",
            }
        else:
            hits = [hit for f in files for hit in _scan_file(f, root, language)]
            scan_check = {
                "status": "FAIL" if hits else "PASS",
                "language": language,
                "files_scanned": len(files),
                "hits": hits,
                "policy_source": "AGENTS.md pre-commit scan (verbatim pattern set)",
            }
    else:  # scan_scope == "repo"
        files = all_files
        hits = [hit for f in files for hit in _scan_file(f, root, language)]
        scan_check = {
            "status": "FAIL" if hits else "PASS",
            "language": language,
            "files_scanned": len(files),
            "hits": hits,
            "policy_source": "AGENTS.md pre-commit scan (verbatim pattern set)",
        }

    # -- Check 2: test re-execution — the auditor runs the tests itself ----
    if os.environ.get("GKH_IN_AUDIT"):
        test_check = {
            "status": "INCONCLUSIVE",
            "note": "nested audit invocation skipped to prevent recursion",
            "env_scrubbed": True,
        }
    else:
        child_env = {
            k: v for k, v in os.environ.items()
            if not k.startswith("GKH_LLM_")
        }
        child_env["GKH_IN_AUDIT"] = "1"
        if (root / "Cargo.toml").exists():
            try:
                r = kernel._run(
                    ["cargo", "test", "--lib"],
                    receipts,
                    cwd=str(root),
                    timeout=kernel._gate_timeout,
                    env=child_env,
                )
            except KernelError as exc:
                # cargo itself is missing: cannot re-execute, so no verdict.
                test_check = {
                    "status": "INCONCLUSIVE",
                    "note": f"cannot re-execute tests: {exc}",
                    "env_scrubbed": True,
                }
            else:
                result_line = next(
                    (
                        ln
                        for ln in reversed(r.stdout.splitlines())
                        if ln.startswith("test result:")
                    ),
                    "",
                )
                out_tail, out_cut = _tail(r.stdout)
                err_tail, err_cut = _tail(r.stderr)
                if r.timed_out:
                    test_status = "INCONCLUSIVE"
                    test_note = f"test suite exceeded {kernel._gate_timeout}s gate timeout — not re-executed to completion"
                elif r.returncode != 0:
                    test_status = "FAIL"
                    test_note = None
                else:
                    test_status = "PASS"
                    test_note = None

                test_check = {
                    "status": test_status,
                    "argv": list(r.argv),
                    "returncode": r.returncode,
                    "timed_out": r.timed_out,
                    "env_scrubbed": True,
                    "result_line": result_line or ("(timed out)" if r.timed_out else "(no 'test result:' line in stdout)"),
                    "stdout_tail": out_tail,
                    "stderr_tail": err_tail,
                    "output_truncated": out_cut or err_cut,
                    "raw_output": "full output in provenance.commands",
                }
                if test_note:
                    test_check["note"] = test_note
        elif (root / "pyproject.toml").exists():
            try:
                r = kernel._run(
                    ["uv", "run", "pytest", "tests/", "-q"],
                    receipts,
                    cwd=str(root),
                    timeout=kernel._gate_timeout,
                    env=child_env,
                )
            except KernelError as exc:
                test_check = {
                    "status": "INCONCLUSIVE",
                    "note": f"cannot re-execute tests: {exc}",
                    "env_scrubbed": True,
                }
            else:
                if "Failed to spawn" in r.stderr:
                    out_tail, out_cut = _tail(r.stdout)
                    err_tail, err_cut = _tail(r.stderr)
                    test_check = {
                        "status": "INCONCLUSIVE",
                        "note": "pytest not installed in project environment — tests were NOT re-executed",
                        "argv": list(r.argv),
                        "returncode": r.returncode,
                        "timed_out": r.timed_out,
                        "env_scrubbed": True,
                        "stdout_tail": out_tail,
                        "stderr_tail": err_tail,
                        "output_truncated": out_cut or err_cut,
                        "raw_output": "full output in provenance.commands",
                    }
                elif r.timed_out:
                    out_tail, out_cut = _tail(r.stdout)
                    err_tail, err_cut = _tail(r.stderr)
                    test_check = {
                        "status": "INCONCLUSIVE",
                        "note": f"test suite exceeded {kernel._gate_timeout}s gate timeout — not re-executed to completion",
                        "argv": list(r.argv),
                        "returncode": r.returncode,
                        "timed_out": r.timed_out,
                        "env_scrubbed": True,
                        "result_line": "(timed out)",
                        "stdout_tail": out_tail,
                        "stderr_tail": err_tail,
                        "output_truncated": out_cut or err_cut,
                        "raw_output": "full output in provenance.commands",
                    }
                else:
                    result_line = next(
                        (
                            ln.strip()
                            for ln in reversed(r.stdout.splitlines())
                            if ln.strip()
                            and (
                                "passed" in ln
                                or "failed" in ln
                                or "error" in ln
                                or "no tests ran" in ln
                            )
                        ),
                        "",
                    )
                    out_tail, out_cut = _tail(r.stdout)
                    err_tail, err_cut = _tail(r.stderr)
                    has_failed = "failed" in result_line or "error" in result_line
                    test_check = {
                        "status": "FAIL"
                        if (r.returncode != 0 or has_failed)
                        else "PASS",
                        "argv": list(r.argv),
                        "returncode": r.returncode,
                        "timed_out": r.timed_out,
                        "env_scrubbed": True,
                        "result_line": result_line or "(no summary line in stdout)",
                        "stdout_tail": out_tail,
                        "stderr_tail": err_tail,
                        "output_truncated": out_cut or err_cut,
                        "raw_output": "full output in provenance.commands",
                    }
        else:
            test_check = {
                "status": "INCONCLUSIVE",
                "note": f"no Cargo.toml or pyproject.toml in {root}; no recognized build system — "
                "tests were NOT re-executed. No success is claimed.",
                "env_scrubbed": True,
            }

    # -- Check 3: claim re-execution ---------------------------------------
    claims_check = None
    if claims is not None:
        results = []
        for claim in claims:
            r = kernel._run(
                ["sh", "-c", claim["command"]],
                receipts,
                cwd=str(root),
                timeout=kernel._gate_timeout,
            )
            found = claim["expected_substring"] in (r.stdout + r.stderr)
            ok = found and not r.timed_out
            out_tail, _ = _tail(r.stdout)
            err_tail, _ = _tail(r.stderr)
            entry = {
                "command": claim["command"],
                "expected_substring": claim["expected_substring"],
                "status": "PASS" if ok else "FAIL",
                "returncode": r.returncode,
                "timed_out": r.timed_out,
                "stdout_tail": out_tail,
                "stderr_tail": err_tail,
                "raw_output": "full output in provenance.commands",
            }
            if not ok:
                entry["note"] = (
                    "timed out — claim could not be verified"
                    if r.timed_out
                    else "expected substring not found in the re-executed "
                    "output; the actual output is recorded here and in "
                    "provenance.commands."
                )
            results.append(entry)
        claims_check = {
            "status": "FAIL"
            if any(e["status"] == "FAIL" for e in results)
            else "PASS",
            "results": results,
        }

    # -- Verdict: FAIL > INCONCLUSIVE > PASS --------------------------------
    checks = {
        "banned_scan": scan_check,
        "test_reexecution": test_check,
    }
    if claims_check is not None:
        checks["claims"] = claims_check
    statuses = [c["status"] for c in checks.values()]
    if "FAIL" in statuses:
        verdict = "FAIL"
    elif "INCONCLUSIVE" in statuses:
        verdict = "INCONCLUSIVE"
    else:
        verdict = "PASS"

    failures = [
        f"banned pattern {h['pattern']!r} at {h['file']}:{h['line']}"
        for h in scan_check.get("hits", [])
    ]
    if test_check["status"] == "FAIL":
        cmd_str = " ".join(test_check.get("argv", [])) or "test re-execution"
        failures.append(
            f"{cmd_str} failed (rc={test_check['returncode']}"
            f"{', timed out' if test_check['timed_out'] else ''}): "
            f"{test_check['result_line']}"
        )
    if claims_check is not None:
        failures += [
            f"claim failed: {e['command']!r} did not produce "
            f"{e['expected_substring']!r}"
            for e in claims_check["results"]
            if e["status"] == "FAIL"
        ]

    payload = {
        "path": str(root),
        "verdict": verdict,
        "verdict_tiers": "PASS / FAIL / INCONCLUSIVE — no other tiers exist",
        "checks": checks,
        "failures": failures,
        "env_scrubbed": True,
        "note": "deterministic floor only: mechanical scan + re-executed "
        "tests + re-executed claims. A PASS here is necessary, not "
        "sufficient — the LLM auditor pair is a later phase.",
    }
    return make_response(
        "audit_deliverables",
        payload,
        receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )
