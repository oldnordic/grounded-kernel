#!/usr/bin/env python3
"""Structural banned-pattern linter for grounded-kernel.

Enforces the AGENTS.md zero-tolerance code quality contract:
- Zero stubs, todos, fixmes, or deferred work markers in production paths.
- Zero undocumented warning suppressions.
- Zero hardcoded stub returns masking real behavior.

Exits 0 on clean code; exits 1 with line-by-line violation reports on failure.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Excluded paths (tests/fixtures legitimately construct/assert against test patterns)
EXCLUDE_PARTS = frozenset({
    "tests",
    ".pytest_cache",
    ".git",
    "target",
    "__pycache__",
    ".venv",
    "evals",
    "data",
    # CI clones the magellan repo into the repo root for the test gate
    # (.github/workflows/gate.yml); it is a vendored tool, not our production
    # code — scanning it produced 125 false violations on run 33617333151.
    "magellan",
})

# Modules that define detector data tables or AST rule definitions
PATTERN_RULE_MODULES = frozenset({
    "audit.py",
    "audit_security.py",
    "detectors.py",
    "rules.py",
    "qa.py",
    "gate.py",
    "invariants.py",
    "gitops.py",
    "mutator.py",
})

# Production banned patterns (comments / code markers)
COMMENT_BANNED_RE = re.compile(
    r"(?://|#)\s*(TODO|FIXME|HACK|XXX|todo|fixme|for now|will fix|temporary hack|will fix later)",
    re.IGNORECASE,
)
RUST_TODO_RE = re.compile(r"\b(?:todo|unimplemented)!")
RUST_ALLOW_RE = re.compile(r"#\[allow\(")
RUST_ALLOW_REASON_RE = re.compile(r"reason\s*=")
RUST_ALLOW_DEAD_CODE_RE = re.compile(r"#\[allow\(dead_code\)\]")
STUB_RETURN_RE = re.compile(r'return\s+(?:true|false|Ok\((?:\(\)|0|"")\))\s*;')


def find_source_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for ext in ("*.py", "*.rs"):
        for p in root.rglob(ext):
            rel = p.relative_to(root)
            if any(part in EXCLUDE_PARTS or part.startswith(".") for part in rel.parts):
                continue
            files.append(p)
    return sorted(files)


def scan_file(path: Path, root: Path) -> list[dict]:
    rel = str(path.relative_to(root))
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [{"file": rel, "line": None, "pattern": "<unreadable>", "text": str(exc)}]

    hits = []
    is_rule_mod = path.name in PATTERN_RULE_MODULES
    is_rust = path.suffix == ".rs"

    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()

        # If it's a rule/detector module, skip string literal lines in data tables
        if is_rule_mod:
            if stripped.startswith(('"', "'", "r'", 'r"', 're.compile(')) or stripped.endswith((',', '])', '})', '"):')):
                # Data table entries
                continue
            # Also skip comment lines in docstrings or test prompt strings
            if '"""' in stripped or "'''" in stripped:
                continue

        # Check banned comment markers
        m = COMMENT_BANNED_RE.search(line)
        if m:
            hits.append({
                "file": rel,
                "line": lineno,
                "pattern": f"Banned comment '{m.group(1)}'",
                "text": stripped[:120],
            })

        # Check Rust-specific bans
        if is_rust:
            if RUST_TODO_RE.search(line):
                hits.append({
                    "file": rel,
                    "line": lineno,
                    "pattern": "Rust todo!/unimplemented!",
                    "text": stripped[:120],
                })
            if RUST_ALLOW_DEAD_CODE_RE.search(line):
                hits.append({
                    "file": rel,
                    "line": lineno,
                    "pattern": "#[allow(dead_code)] (prohibited)",
                    "text": stripped[:120],
                })
            elif RUST_ALLOW_RE.search(line) and not RUST_ALLOW_REASON_RE.search(line):
                hits.append({
                    "file": rel,
                    "line": lineno,
                    "pattern": "#[allow(...)] without documented reason =",
                    "text": stripped[:120],
                })
            if STUB_RETURN_RE.search(line) and "#[cfg(test)" not in line:
                hits.append({
                    "file": rel,
                    "line": lineno,
                    "pattern": "Hardcoded stub return in production path",
                    "text": stripped[:120],
                })

    return hits


def run_lint(root: Path) -> int:
    files = find_source_files(root)
    all_hits = []
    for f in files:
        hits = scan_file(f, root)
        if hits:
            all_hits.extend(hits)

    if all_hits:
        print(f"❌ [BANNED-PATTERN LINT] Found {len(all_hits)} violation(s):", file=sys.stderr)
        for h in all_hits:
            loc = f"{h['file']}:{h['line']}" if h.get("line") else h['file']
            print(f"  - {loc} [{h['pattern']}]: {h['text']}", file=sys.stderr)
        return 1

    print(f"✅ [BANNED-PATTERN LINT] Scanned {len(files)} production source files — 0 violations.")
    return 0


if __name__ == "__main__":
    sys.exit(run_lint(REPO_ROOT))
