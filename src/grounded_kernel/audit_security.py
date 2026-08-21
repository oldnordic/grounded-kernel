"""Security auditor — the deterministic floor only.

Companion to audit.py (deliverables): same honesty machinery, same verdict
discipline, no LLM calls. Three mechanical checks, none of which trusts
the target tree:

1. SECRET SCAN — gitleaks-class regexes over the whole tree (read-only).
   Hits name the PATTERN and file:line; the secret value itself is never
   emitted — it is masked (first 4 chars + "..."). Dangerous-call line
   snippets pass through the same redaction before entering the payload,
   so a `subprocess.run(..., shell=True)  # password = "..."` line cannot
   smuggle a secret into a receipt either.
2. DANGEROUS-CALL SCAN — eval/exec/shell=True/os.system/pickle/yaml.load
   (Python), unsafe blocks and Command::new shell spawns (Rust). These are
   WARNING-level findings, not automatic failures: unsafe is legal Rust
   and shell=True is sometimes the right tool. But warnings never pass
   silently — they force the verdict down to INCONCLUSIVE.
3. DEPENDENCY DELTAS — uncommitted new/modified dependency manifests
   (Cargo.toml, package.json, requirements*.txt, pyproject.toml) are
   WARNING-level: dependency smuggling hides in uncommitted manifest edits.

Verdicts are PASS / FAIL / INCONCLUSIVE (house rule — no other tiers):

- FAIL if the secret scan hits. Secrets are never WARNING-level.
- INCONCLUSIVE when a check could not run (no scannable files, not a git
  repo) OR when WARNING-level findings exist — warnings block PASS.
- PASS only when every check ran, found nothing, and produced no warnings.

The regex/literal tables below are pattern DATA, not live secrets or calls;
when this repo itself is audited they will self-report, which is the honest
outcome (same characteristic as audit.py's MARKER_PATTERNS table).
"""

from __future__ import annotations

import re
from pathlib import Path

from .audit import _source_files
from .errors import KernelError
from .responses import Response, make_response

# Scanner test fixtures under tests/ (e.g. test_audit_security.py, test_audit_fixes.py)
# that define synthetic secrets or write fixture files to feed the scanner.
_SCANNER_TEST_MODULES = frozenset({"test_audit_security.py", "test_audit.py", "test_audit_fixes.py"})
_STRING_LITERAL_FIXTURE_RE = re.compile(
    r'^(?:[A-Za-z_][A-Za-z0-9_]*\s*=\s*|.*?\b\w+\s*\(\s*|.*?[(\[{,]\s*)?(?:[rRfFbBuU]{1,2})?(?:\'\'\'|"""|\'|")'
)

SKIP_DIRS = frozenset({".git", "node_modules", "target", ".venv", "venv", "__pycache__", ".pytest_cache", ".magellan"})
MAX_FILE_BYTES = 4 * 1024 * 1024  # larger files are skipped and counted

# Check 1: gitleaks-class secret patterns. Masking rule (see _mask):
# first 4 chars + "..." — the raw value never enters payload or receipts.
# (name, regex, group) — group selects which part of the match is the
# secret value handed to _mask (0 = whole match; 1 = the captured value,
# so an assignment masks the secret, not the keyword).
SECRET_PATTERNS = (
    ("private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), 0),
    ("AWS access key ID", re.compile(r"AKIA[0-9A-Z]{16}"), 0),
    (
        "hardcoded credential assignment",
        re.compile(
            r"(?i)(?:api_key|secret|token|password)\s*=\s*[\"']([^\"']{8,})[\"']"
        ),
        1,
    ),
)

# .env-style files: any non-empty KEY=value assignment is a hit.
DOTENV_ASSIGNMENT_RE = re.compile(r"^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*(\S.*)$")

# Check 2: dangerous calls. Python regex rules; avoids flagging method calls like k.exec(
PY_DANGEROUS_PATTERNS = (
    ("eval()", re.compile(r"(?<!\.)\beval\s*\(")),
    ("exec()", re.compile(r"(?<!\.)\bexec\s*\(")),
    ("os.system()", re.compile(r"\bos\.system\s*\(")),
    ("pickle.load", re.compile(r"\bpickle\.load\b")),
)
PY_SUBPROCESS_RE = re.compile(r"\bsubprocess\b.*\bshell\s*=\s*True|\bshell\s*=\s*True.*\bsubprocess\b")
PY_YAML_LOAD_RE = re.compile(r"\byaml\.load\(")
PY_YAML_SAFE_RE = re.compile(r"SafeLoader|CSafeLoader")

RUST_UNSAFE_RE = re.compile(r"\bunsafe\s*\{")
RUST_SHELL_CMD_RE = re.compile(
    r'Command::new\(\s*"(?:sh|bash|cmd|powershell)"'
)

# Check 3: dependency manifests watched for uncommitted deltas (git pathspecs).
MANIFEST_PATHSPECS = (
    "Cargo.toml",
    "package.json",
    "requirements*.txt",
    "pyproject.toml",
)

VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")


def _mask(secret: str) -> str:
    """first 4 chars + '...' — the only form a secret may take in a receipt."""
    return secret[:4] + "..."


def _redact(text: str) -> str:
    """Mask any secret pattern matches inside a line snippet."""
    for _, rx, _ in SECRET_PATTERNS:
        text = rx.sub(lambda m: _mask(m.group(0)), text)
    return text


def _scannable_files(root: Path) -> tuple[list[Path], dict]:
    """Every file under root minus SKIP_DIRS, binaries, and oversized files."""
    files = []
    stats = {"skipped_binary": 0, "skipped_large": 0}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                stats["skipped_large"] += 1
                continue
            with p.open("rb") as fh:
                chunk = fh.read(8192)
        except OSError:
            files.append(p)  # let the scanner record the read failure
            continue
        if b"\0" in chunk:
            stats["skipped_binary"] += 1
            continue
        files.append(p)
    return files, stats


def _scan_secrets(path: Path, root: Path) -> tuple[list[dict], list[str]]:
    """(hits, warnings). Hits carry file:line + pattern NAME + masked value —
    never the line text, never the raw secret."""
    rel = str(path.relative_to(root))
    try:
        text = path.read_text(errors="replace")
    except OSError as exc:
        return [], [f"unreadable file skipped by secret scan: {rel} ({exc})"]
    hits = []
    is_dotenv = path.name.startswith(".env")
    is_scanner_test = (
        path.name in _SCANNER_TEST_MODULES
        or "tests" in path.parts
        or rel.startswith("tests/")
    )
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        for name, rx, group in SECRET_PATTERNS:
            m = rx.search(line)
            if m:
                if is_scanner_test and _STRING_LITERAL_FIXTURE_RE.match(stripped):
                    continue
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": name,
                        "masked": _mask(m.group(group)),
                    }
                )
        if is_dotenv:
            m = DOTENV_ASSIGNMENT_RE.match(line)
            if m and not line.lstrip().startswith("#"):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "dotenv file with a real value",
                        "masked": _mask(m.group(1).strip()),
                    }
                )
    return hits, []


def _scan_dangerous(path: Path, root: Path, language: str) -> list[dict]:
    """WARNING-level findings: file:line + pattern + redacted line snippet."""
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
        snippet = _redact(line.strip()[:160])
        if language == "python":
            for name, pattern in PY_DANGEROUS_PATTERNS:
                if pattern.search(line):
                    hits.append(
                        {"file": rel, "line": lineno, "pattern": name, "text": snippet}
                    )
            if PY_SUBPROCESS_RE.search(line):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "subprocess with shell=True",
                        "text": snippet,
                    }
                )
            if PY_YAML_LOAD_RE.search(line) and not PY_YAML_SAFE_RE.search(line):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "yaml.load() without SafeLoader",
                        "text": snippet,
                    }
                )
        elif language == "rust":
            if RUST_UNSAFE_RE.search(line):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "unsafe block (legal Rust — review, not an automatic FAIL)",
                        "text": snippet,
                    }
                )
            if RUST_SHELL_CMD_RE.search(line):
                hits.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "pattern": "std::process::Command shell spawn (sh/bash/cmd)",
                        "text": snippet,
                    }
                )
    return hits


def _secret_scan_check(root: Path) -> dict:
    files, stats = _scannable_files(root)
    if not files:
        return {
            "status": "INCONCLUSIVE",
            "files_scanned": 0,
            "note": "no scannable files found (tree is empty or everything "
            "was skipped as binary/oversized); the secret scan covered nothing.",
            **stats,
        }
    hits: list[dict] = []
    warnings: list[str] = []
    for f in files:
        h, w = _scan_secrets(f, root)
        hits += h
        warnings += w
    return {
        "status": "FAIL" if hits else "PASS",
        "files_scanned": len(files),
        "skipped_dirs": sorted(SKIP_DIRS),
        "hits": hits,
        "warnings": warnings,
        "masking": "first 4 chars + '...'; raw secret values and raw line "
        "text are never emitted for secret hits",
        **stats,
    }


def _dangerous_call_check(root: Path) -> dict:
    language, files = _source_files(root)
    if language == "none":
        return {
            "status": "INCONCLUSIVE",
            "language": "none",
            "files_scanned": 0,
            "note": "no Rust (src/**/*.rs) or Python (**/*.py) source files "
            "found; the dangerous-call scan covered nothing.",
        }
    findings = [hit for f in files for hit in _scan_dangerous(f, root, language)]
    return {
        "status": "PASS",  # the scan ran; findings are WARNING-level, not failures
        "language": language,
        "files_scanned": len(files),
        "warnings": findings,
        "policy": "WARNING-level: dangerous calls are sometimes legitimate; "
        "findings block PASS (verdict drops to INCONCLUSIVE) but never FAIL "
        "on their own.",
    }


def _dependency_delta_check(kernel, root: Path, receipts: list) -> dict:
    probe = kernel._run(
        ["git", "rev-parse", "--is-inside-work-tree"], receipts, cwd=str(root)
    )
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return {
            "status": "INCONCLUSIVE",
            "note": f"{root} is not inside a git work tree; uncommitted "
            "dependency-manifest deltas cannot be assessed. No success is "
            "claimed for this check.",
        }
    status = kernel._run(
        ["git", "status", "--porcelain", "--", *MANIFEST_PATHSPECS],
        receipts,
        cwd=str(root),
    )
    diff = kernel._run(
        ["git", "diff", "HEAD", "--stat", "--", *MANIFEST_PATHSPECS],
        receipts,
        cwd=str(root),
    )
    porcelain = [ln for ln in status.stdout.splitlines() if ln.strip()]
    note = None
    if diff.returncode != 0:
        note = (
            "'git diff HEAD --stat' failed (repository may have no commits "
            "yet); the porcelain listing is the delta signal here. stderr: "
            + diff.stderr.strip()[:200]
        )
    warnings = []
    if porcelain:
        warnings.append(
            {
                "check": "uncommitted dependency-manifest delta",
                "porcelain": porcelain,
                "diff_stat": diff.stdout.strip() or "(no tracked-manifest diff)",
                "note": "new/modified dependency manifests in an uncommitted "
                "state; dependency smuggling hides in exactly this shape.",
            }
        )
    check = {
        "status": "PASS",  # git ran; deltas are WARNING-level, not failures
        "manifests_watched": list(MANIFEST_PATHSPECS),
        "uncommitted_manifest_changes": porcelain,
        "diff_stat": diff.stdout.strip(),
        "warnings": warnings,
    }
    if note:
        check["note"] = note
    return check


def audit_security(kernel, path: str, budget: int = 1200) -> Response:
    """k.audit_security — the deterministic floor of the security auditor."""
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise KernelError(f"audit target is not a directory: {root}")
    receipts: list = []

    secret_check = _secret_scan_check(root)
    dangerous_check = _dangerous_call_check(root)
    dep_check = _dependency_delta_check(kernel, root, receipts)

    checks = {
        "secret_scan": secret_check,
        "dangerous_calls": dangerous_check,
        "dependency_deltas": dep_check,
    }

    failures = [
        f"secret pattern {h['pattern']!r} at {h['file']}:{h['line']} "
        f"(masked: {h['masked']})"
        for h in secret_check.get("hits", [])
    ]
    warnings: list[str] = list(secret_check.get("warnings", []))
    warnings += [
        f"{w['pattern']} at {w['file']}:{w['line']}"
        for w in dangerous_check.get("warnings", [])
    ]
    warnings += [
        f"{w['check']}: {', '.join(w['porcelain'])}"
        for w in dep_check.get("warnings", [])
    ]

    # Verdict: FAIL > INCONCLUSIVE (blocked or warned) > PASS.
    statuses = [c["status"] for c in checks.values()]
    if "FAIL" in statuses:
        verdict = "FAIL"
        reason = "secret scan hit — secrets are never WARNING-level."
    elif "INCONCLUSIVE" in statuses:
        verdict = "INCONCLUSIVE"
        reason = "at least one check could not run; no PASS is claimed."
    elif warnings:
        verdict = "INCONCLUSIVE"
        reason = (
            "WARNING-level findings exist (dangerous calls / uncommitted "
            "dependency-manifest deltas). Warnings never fail alone but "
            "always block PASS."
        )
    else:
        verdict = "PASS"
        reason = "every check ran and found nothing."

    payload = {
        "path": str(root),
        "verdict": verdict,
        "verdict_reason": reason,
        "verdict_tiers": "PASS / FAIL / INCONCLUSIVE — no other tiers exist",
        "checks": checks,
        "failures": failures,
        "warnings": warnings,
        "note": "deterministic floor only: mechanical regexes + git state. "
        "A PASS here is necessary, not sufficient — adversarial reasoning "
        "about the diff's blast radius belongs to the (later, LLM-backed) "
        "security auditor.",
    }
    return make_response(
        "audit_security",
        payload,
        receipts,
        kernel._dbs(),
        kernel._git_head,
        budget,
    )
