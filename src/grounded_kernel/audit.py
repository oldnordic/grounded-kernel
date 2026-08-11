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

import re
from pathlib import Path

from .errors import KernelError
from .kernel import _tail
from .responses import Response, make_response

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
    for lineno, line in enumerate(text.splitlines(), start=1):
        snippet = line.strip()[:160]
        for marker in MARKER_PATTERNS:
            if marker in line:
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
    kernel, path: str, claims: list[dict] | None = None, budget: int = 1200
) -> Response:
    """k.audit_deliverables — the deterministic floor of the deliverables auditor."""
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise KernelError(f"audit target is not a directory: {root}")
    if claims is not None:
        _validate_claims(claims)
    receipts: list = []

    # -- Check 1: banned-pattern scan (in-process; receipts = hit list) ----
    language, files = _source_files(root)
    if language == "none":
        scan_check = {
            "status": "INCONCLUSIVE",
            "language": "none",
            "files_scanned": 0,
            "note": "no Rust (src/**/*.rs) or Python (**/*.py) source files "
            "found; the banned-pattern scan covered nothing.",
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

    # -- Check 2: test re-execution — the auditor runs the tests itself ----
    if (root / "Cargo.toml").exists():
        try:
            r = kernel._run(
                ["cargo", "test", "--lib"],
                receipts,
                cwd=str(root),
                timeout=kernel._gate_timeout,
            )
        except KernelError as exc:
            # cargo itself is missing: cannot re-execute, so no verdict.
            test_check = {
                "status": "INCONCLUSIVE",
                "note": f"cannot re-execute tests: {exc}",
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
            test_check = {
                "status": "FAIL"
                if (r.returncode != 0 or r.timed_out)
                else "PASS",
                "argv": list(r.argv),
                "returncode": r.returncode,
                "timed_out": r.timed_out,
                "result_line": result_line or "(no 'test result:' line in stdout)",
                "stdout_tail": out_tail,
                "stderr_tail": err_tail,
                "output_truncated": out_cut or err_cut,
                "raw_output": "full output in provenance.commands",
            }
    else:
        test_check = {
            "status": "INCONCLUSIVE",
            "note": f"no Cargo.toml in {root}; no recognized build system — "
            "tests were NOT re-executed. No success is claimed.",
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
        failures.append(
            f"cargo test --lib failed (rc={test_check['returncode']}"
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
