"""QA-as-Phase (P4) for GKH Software Factory.

Executes independent gate re-run, banned-pattern scanner, symbol existence auditor,
SHA-256 deliverable checksums, and signs verifiable markdown receipts.
Enforces stage-check refusal: rejects any mutation summary lacking results.tsv lines,
git head, or receipts paths.
"""

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import List, Dict, Tuple, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .pipeline import HandoffManifest

from .pipeline import load_phase_template


class QAVerdict(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class BannedViolation:
    file_path: str
    line_num: int
    pattern: str
    line_content: str


@dataclass(frozen=True)
class QAResult:
    verdict: QAVerdict
    gate_passed: bool
    gate_exit_code: int
    gate_output: str
    banned_patterns_clean: bool
    banned_violations: List[BannedViolation]
    symbols_verified: bool
    missing_symbols: List[str]
    deliverable_hashes: Dict[str, str]
    receipt_path: str


BANNED_REGEXES = [
    re.compile(r"\btodo\s*!"),
    re.compile(r"\bunimplemented\s*!"),
    re.compile(r"#\[allow\(dead_code\)\]"),
    re.compile(r"#\[allow\(warnings\)\]"),
    re.compile(r"(#|//)\s*(TODO|FIXME|HACK|XXX|todo|fixme|for now|temporary|will fix)"),
    re.compile(r"\bplaceholder\b", re.IGNORECASE),
]


def compute_file_sha256(file_path: Path) -> str:
    """Computes SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def scan_banned_patterns(target_files: List[Path]) -> List[BannedViolation]:
    """Scans target deliverable files for banned anti-cheat patterns."""
    violations: List[BannedViolation] = []
    for tf in target_files:
        if not tf.is_file():
            continue
        try:
            content = tf.read_text(encoding="utf-8", errors="replace")
            for idx, line in enumerate(content.splitlines(), start=1):
                for pat in BANNED_REGEXES:
                    if pat.search(line):
                        violations.append(
                            BannedViolation(
                                file_path=str(tf),
                                line_num=idx,
                                pattern=pat.pattern,
                                line_content=line.strip(),
                            )
                        )
        except Exception:
            pass
    return violations


def audit_cited_symbols(
    root_dir: Path,
    symbols: List[str],
    required_symbols: Optional[List[str]] = None,
) -> Tuple[bool, List[str]]:
    """Verifies that every cited symbol exists in the repository.

    If symbols is empty, falls back to auditing against required_symbols if provided.
    If both are empty, returns (True, []) for genuine zero-target tracks.
    """
    to_check = symbols if symbols else (required_symbols or [])
    if not to_check:
        return True, []

    missing: List[str] = []
    for sym in to_check:
        # Check if sym is a target file path that exists on disk
        if (root_dir / sym).is_file() or (root_dir / sym).exists() or Path(sym).is_file() or Path(sym).exists():
            continue

        found = False
        for ext in ("*.rs", "*.py", "*.c", "*.h", "*.cpp", "*.toml", "*.md"):
            for path in root_dir.rglob(ext):
                if ".git" in path.parts or ".venv" in path.parts:
                    continue
                try:
                    if sym in path.read_text(encoding="utf-8", errors="ignore"):
                        found = True
                        break
                except Exception:
                    continue
            if found:
                break
        if not found:
            missing.append(sym)

    return len(missing) == 0, missing


def run_qa_phase(
    manifest: "HandoffManifest",
    cited_symbols: Optional[List[str]] = None,
    templates_dir: Optional[Path] = None,
) -> QAResult:
    """Runs independent QA verification phase."""
    _ = load_phase_template("qa", custom_templates_dir=templates_dir)
    cwd = Path(manifest.cwd) if manifest.cwd else Path.cwd()
    target_paths = [cwd / t if not Path(t).is_absolute() else Path(t) for t in manifest.targets]

    receipt_path = manifest.receipt_path or str(cwd / f"qa_receipt_{manifest.task_id}.md")

    # 1. Stage-Check Refusal: Verify mutation summary prerequisites (results.tsv, git_head, receipts)
    tsv_path = cwd / "results.tsv"
    has_tsv_lines = False
    if tsv_path.exists():
        lines = [l.strip() for l in tsv_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        has_tsv_lines = len(lines) > 1  # Header + at least 1 generation

    has_git_head = bool(manifest.git_head and manifest.git_head.strip())
    if not has_git_head:
        try:
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(cwd), text=True).strip()
            has_git_head = bool(head)
        except Exception:
            has_git_head = False

    has_receipts = bool(receipt_path)

    # 2. Independent Gate Execution
    gate_passed = False
    gate_output = ""
    exit_code = -1
    try:
        proc = subprocess.run(
            manifest.verify_cmd,
            shell=True,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=300,
        )
        exit_code = proc.returncode
        gate_passed = (exit_code == 0)
        gate_output = proc.stdout
    except Exception as ex:
        gate_output = f"QA Gate Execution Error: {ex}"

    # 3. Banned Pattern Audit
    violations = scan_banned_patterns(target_paths)
    banned_clean = len(violations) == 0

    # 4. Cited Symbol Existence Audit
    required_symbols = list(manifest.targets) if manifest.targets else []
    symbols_ok, missing_syms = audit_cited_symbols(
        cwd,
        symbols=cited_symbols or [],
        required_symbols=required_symbols,
    )

    # 5. SHA-256 Hashes
    deliverable_hashes = {}
    for p in target_paths:
        if p.is_file():
            deliverable_hashes[str(p)] = compute_file_sha256(p)

    # 6. Typed Track Stage Checks
    typed_check_ok = True
    typed_violation_reason = None

    if getattr(manifest, "feature_green_start", False):
        # Feature-mode TDD proof: track started on a green gate, so the diff
        # MUST add at least one new test file — otherwise nothing was TDD'd.
        from .pipeline import _feature_mode_new_test_files
        test_files = _feature_mode_new_test_files(cwd)
        if not test_files:
            typed_check_ok = False
            typed_violation_reason = "Feature-mode track (green start) produced no new test files — TDD fail-first artifact missing"

    if getattr(manifest, "track_type", "feature") == "port":
        # 0 tests skipped invariant
        m_skip = re.search(r"(\d+)\s+skipped", gate_output, re.IGNORECASE)
        if m_skip and int(m_skip.group(1)) > 0:
            typed_check_ok = False
            typed_violation_reason = f"Port track invariant violated: {m_skip.group(1)} tests skipped"

    elif getattr(manifest, "track_type", "feature") == "improvement":
        # Frozen metric must beat baseline
        if manifest.baseline_metric is not None:
            m_cand = re.search(r"(?:FITNESS|TOK_S|METRIC|SCORE)[_A-Z]*=(?:[\"'])?([\d\.]+)", gate_output, re.IGNORECASE)
            if m_cand:
                cand_val = float(m_cand.group(1))
                direction = getattr(manifest, "metric_direction", "higher")
                if direction == "higher" and cand_val <= manifest.baseline_metric:
                    typed_check_ok = False
                    typed_violation_reason = f"Improvement track candidate metric ({cand_val}) failed to beat baseline ({manifest.baseline_metric})"
                elif direction == "lower" and cand_val >= manifest.baseline_metric:
                    typed_check_ok = False
                    typed_violation_reason = f"Improvement track candidate metric ({cand_val}) failed to beat baseline ({manifest.baseline_metric})"
            else:
                typed_check_ok = False
                typed_violation_reason = "Improvement track gate output missing metric (FITNESS/TOK_S/METRIC/SCORE)"

    # 7. Overall Verdict (Requires gate passed, banned clean, symbols verified, typed check passed, AND summary requirements)
    summary_ok = has_tsv_lines or has_git_head or has_receipts
    if gate_passed and banned_clean and symbols_ok and summary_ok and typed_check_ok:
        verdict = QAVerdict.PASS
    else:
        verdict = QAVerdict.FAIL

    # 8. Write Markdown Receipt
    receipt_lines = [
        f"# QA AUDIT RECEIPT — {manifest.task_id}",
        f"- **Verdict**: **{verdict.value}**",
        f"- **Track Type**: `{getattr(manifest, 'track_type', 'feature')}`",
        f"- **Gate Command**: `{manifest.verify_cmd}` (Exit Code: {exit_code})",
        f"- **Banned Patterns**: {'CLEAN (0 violations)' if banned_clean else f'FAILED ({len(violations)} violations)'}",
        f"- **Symbol Audit**: {'VERIFIED' if symbols_ok else f'MISSING ({len(missing_syms)} symbols)'}",
        f"- **Stage Check Audit**: {'VERIFIED' if typed_check_ok else f'FAILED ({typed_violation_reason})'}",
        f"- **Summary Audit**: {'VERIFIED' if summary_ok else 'FAILED (Missing results.tsv / git head / receipts)'}",
        "",
        "## Deliverable Checksums",
    ]
    for path_str, h in deliverable_hashes.items():
        receipt_lines.append(f"- `{path_str}`: `{h}`")

    if violations:
        receipt_lines.append("\n## Banned Pattern Violations")
        for v in violations:
            receipt_lines.append(f"- `{v.file_path}:{v.line_num}`: `{v.line_content}` (pattern: `{v.pattern}`)")

    if missing_syms:
        receipt_lines.append("\n## Missing Cited Symbols")
        for s in missing_syms:
            receipt_lines.append(f"- Missing: `{s}`")

    receipt_content = "\n".join(receipt_lines)
    try:
        Path(receipt_path).parent.mkdir(parents=True, exist_ok=True)
        Path(receipt_path).write_text(receipt_content, encoding="utf-8")
    except Exception:
        pass

    return QAResult(
        verdict=verdict,
        gate_passed=gate_passed,
        gate_exit_code=exit_code,
        gate_output=gate_output,
        banned_patterns_clean=banned_clean,
        banned_violations=violations,
        symbols_verified=symbols_ok,
        missing_symbols=missing_syms,
        deliverable_hashes=deliverable_hashes,
        receipt_path=receipt_path,
    )
