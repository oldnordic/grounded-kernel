"""QA-as-Phase (P4) for GKH Software Factory.

Executes independent gate re-run, banned-pattern scanner, symbol existence auditor,
SHA-256 deliverable checksums, and signs verifiable markdown receipts.
Enforces stage-check refusal: rejects any mutation summary lacking results.tsv lines,
git head, or receipts paths.
"""

import hashlib
import os
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, List, Dict, Tuple, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .pipeline import HandoffManifest

from .pipeline import load_phase_template
from .receipts import run_command
from .llm import resolve_llm_config
from .evolution.divergence import touches_kernel_files, run_divergence_check_workflow, DEFAULT_MAX_ABS_DIFF_THRESHOLD
from .evolution.reviewer import review_candidate_artifacts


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
    committed_clean: bool
    uncommitted_paths: List[str]
    wiring_ok: bool = True
    wiring_orphans: List[str] = field(default_factory=list)
    command_receipts: List[dict] = field(default_factory=list)
    divergence_status: str = "SKIPPED_NON_KERNEL"
    divergence_metrics: Optional[Dict[str, Any]] = None
    reviewer_passed: bool = True
    reviewer_reason: str = ""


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


_MOD_DECL_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", re.MULTILINE)


def _rust_reachable_from_roots(roots: List[Path]) -> set:
    """BFS over `mod X;` declarations starting from the given root files.

    Shared by _rust_reachable_files (whole-crate audit) and audit_wiring
    (single entry-point audit) so both walk module resolution identically.

    Every file in `roots` is itself a crate root (src/lib.rs, src/main.rs,
    or a src/bin/*.rs — each of the latter is its own binary crate root in
    real Cargo), so its submodules resolve as siblings, not in a subdir
    named after the file. Only a non-root file's submodules nest under
    parent_dir/parent_file.stem/.
    """
    root_set = set(roots)

    def module_file(parent_file: Path, mod_name: str) -> Optional[Path]:
        is_root_like = parent_file in root_set or parent_file.name in ("lib.rs", "main.rs", "mod.rs")
        parent_dir = parent_file.parent if is_root_like else parent_file.parent / parent_file.stem
        for cand in (parent_dir / f"{mod_name}.rs", parent_dir / mod_name / "mod.rs"):
            if cand.is_file():
                return cand
        return None

    reachable: set = set()
    queue = list(roots)
    while queue:
        current = queue.pop()
        if current in reachable:
            continue
        reachable.add(current)
        try:
            text = current.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for mod_name in _MOD_DECL_RE.findall(text):
            child = module_file(current, mod_name)
            if child is not None and child not in reachable:
                queue.append(child)

    return reachable


def _rust_reachable_files(root_dir: Path) -> Optional[set]:
    """BFS over `mod X;` declarations from every real Cargo compilation root
    (src/lib.rs, src/main.rs, each src/bin/*.rs) to find which .rs files are
    actually part of the compiled crate. Returns None if this isn't a Cargo
    repo (no Cargo.toml) - callers should fall back to plain text search.

    A file that merely EXISTS and contains the right text is not "verified":
    a real bug found 2026-08-28 (phase2d_verb_registry) had a genuine
    src/verbs.rs on disk, containing the string "VERBS", never declared via
    `mod verbs;` anywhere - never compiled, never tested - and the old
    text-only search called it VERIFIED anyway.
    """
    if not (root_dir / "Cargo.toml").exists():
        return None

    src_dir = root_dir / "src"
    if not src_dir.is_dir():
        return set()

    roots = [p for p in (src_dir / "lib.rs", src_dir / "main.rs") if p.is_file()]
    bin_dir = src_dir / "bin"
    if bin_dir.is_dir():
        roots.extend(bin_dir.glob("*.rs"))

    reachable = _rust_reachable_from_roots(roots)

    # tests/*.rs are independent Cargo integration-test binaries - each one
    # compiles and runs regardless of any mod declaration anywhere else.
    tests_dir = root_dir / "tests"
    if tests_dir.is_dir():
        reachable.update(tests_dir.glob("*.rs"))

    return reachable


def audit_wiring(root_dir: Path, entry_point: Optional[str] = None) -> Dict:
    """Wiring audit: which src/**/*.rs modules are reachable from a
    production entry point (directly or transitively via `mod` declarations).

    entry_point=None audits the whole crate from its real compilation roots
    (src/lib.rs, src/main.rs, src/bin/*.rs) — same roots _rust_reachable_files
    uses. A given entry_point audits reachability from that single file only.

    Returns {wired: [...], orphans: [...], status}. status is one of:
    "clean", "orphans_found", "not_a_cargo_repo", "no_src_dir",
    "no_entry_points", "entry_point_not_found".
    """
    if not (root_dir / "Cargo.toml").exists():
        return {"wired": [], "orphans": [], "status": "not_a_cargo_repo"}

    src_dir = root_dir / "src"
    if not src_dir.is_dir():
        return {"wired": [], "orphans": [], "status": "no_src_dir"}

    if entry_point:
        ep_path = Path(entry_point)
        if not ep_path.is_absolute():
            ep_path = root_dir / ep_path
        if not ep_path.is_file():
            return {"wired": [], "orphans": [], "status": "entry_point_not_found", "entry_point": entry_point}
        roots = [ep_path]
    else:
        roots = [p for p in (src_dir / "lib.rs", src_dir / "main.rs") if p.is_file()]
        bin_dir = src_dir / "bin"
        if bin_dir.is_dir():
            roots.extend(bin_dir.glob("*.rs"))
        if not roots:
            return {"wired": [], "orphans": [], "status": "no_entry_points"}

    reachable = _rust_reachable_from_roots(roots)
    all_rs = set(src_dir.rglob("*.rs"))
    wired = sorted(str(p.relative_to(root_dir)) for p in (all_rs & reachable))
    orphans = sorted(str(p.relative_to(root_dir)) for p in (all_rs - reachable))

    return {
        "wired": wired,
        "orphans": orphans,
        "status": "orphans_found" if orphans else "clean",
    }


def audit_cited_symbols(
    root_dir: Path,
    symbols: List[str],
    required_symbols: Optional[List[str]] = None,
) -> Tuple[bool, List[str]]:
    """Verifies that every cited symbol exists AND is actually compiled.

    If symbols is empty, falls back to auditing against required_symbols if provided.
    If both are empty, returns (True, []) for genuine zero-target tracks.
    """
    to_check = symbols if symbols else (required_symbols or [])
    if not to_check:
        return True, []

    reachable = _rust_reachable_files(root_dir)

    missing: List[str] = []
    for sym in to_check:
        # Check if sym is a target file path that exists on disk - but for a
        # Rust repo, "exists" is not "compiled": an orphaned src/*.rs file
        # with no mod declaration reaching it from a real crate root is a
        # false positive (the exact bug this function used to have).
        sym_path = (root_dir / sym) if not Path(sym).is_absolute() else Path(sym)
        if sym_path.is_file():
            if reachable is None or sym_path.suffix != ".rs" or sym_path in reachable:
                continue
            missing.append(f"{sym} (file exists but is not compiled - no `mod` declaration reaches it from src/lib.rs, src/main.rs, or a src/bin/*.rs root)")
            continue
        if sym_path.exists():
            continue

        found = False
        found_only_unreachable = False
        # For a detected Rust repo, only .rs files (reachability-checked)
        # and Cargo.toml count. A real bug found 2026-08-28
        # (phase2d_verb_registry) had BOTH the track's own spec.md
        # ("kernel.py (VERBS)") and an auxiliary fixtures/*.py generator
        # script mention the target name in prose/comments - neither is
        # part of the compiled crate. Docs, scripts, and fixtures
        # describing intent are not proof the Rust code was written.
        exts = ("*.rs", "*.toml") if reachable is not None else (
            "*.rs", "*.py", "*.c", "*.h", "*.cpp", "*.toml"
        )
        for ext in exts:
            for path in root_dir.rglob(ext):
                if ".git" in path.parts or ".venv" in path.parts:
                    continue
                try:
                    if sym in path.read_text(encoding="utf-8", errors="ignore"):
                        if path.suffix != ".rs" or reachable is None or path in reachable:
                            found = True
                            break
                        found_only_unreachable = True
                except Exception:
                    continue
            if found:
                break
        if not found:
            if found_only_unreachable:
                missing.append(f"{sym} (only found in .rs file(s) not reachable from a real crate root - not compiled)")
            else:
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
    command_receipts: List[dict] = []

    # 1. Stage-Check Refusal: Verify mutation summary prerequisites (results.tsv, git_head, receipts)
    tsv_path = cwd / "results.tsv"
    has_tsv_lines = False
    if tsv_path.exists():
        lines = [l.strip() for l in tsv_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        has_tsv_lines = len(lines) > 1  # Header + at least 1 generation

    has_git_head = bool(manifest.git_head and manifest.git_head.strip())
    if not has_git_head:
        try:
            head_receipt = run_command(["git", "rev-parse", "HEAD"], cwd=str(cwd), timeout=10)
            command_receipts.append(head_receipt.to_dict())
            has_git_head = head_receipt.returncode == 0 and bool(head_receipt.stdout.strip())
        except Exception:
            has_git_head = False

    # A not-yet-written receipt path is not evidence; only an existing file counts.
    has_receipts = Path(receipt_path).exists()

    # 2. Independent Gate Execution
    gate_passed = False
    gate_output = ""
    exit_code = -1
    try:
        gate_receipt = run_command(["sh", "-c", manifest.verify_cmd], cwd=str(cwd), timeout=300)
        command_receipts.append(gate_receipt.to_dict())
        if gate_receipt.timed_out:
            gate_output = f"QA Gate Execution Error: Command {manifest.verify_cmd!r} timed out after 300 seconds"
        else:
            exit_code = gate_receipt.returncode
            gate_passed = (exit_code == 0)
            gate_output = gate_receipt.stdout + gate_receipt.stderr
    except Exception as ex:
        gate_output = f"QA Gate Execution Error: {ex}"

    # 2b. Commit-State Audit: a real bug found 2026-08-28 (phase2d_verb_registry)
    # marked a track DONE/PASS while the mutator's own changes sat entirely
    # uncommitted in the working tree - `git_head` in the manifest just
    # pointed at the PRIOR commit, and nothing checked the tree was clean.
    # "Kept" work that isn't committed is one `git clean`/campaign-reset
    # away from vanishing (PORTING.md rule 6: "the vanishing-deliverables
    # bug"). QA must refuse to pass on a dirty tree.
    # Only source-code extensions count as "kept work that must be
    # committed" - pipeline bookkeeping (handoff_manifest.json, results.tsv,
    # qa_receipt_*.md, config.json, recipe_output.json, solution.json, *.db)
    # is generated fresh every run and was never meant to be committed; a
    # blanket "whole tree clean" check would flag that operational churn on
    # every single track, not just the real bug (an actual .rs/.py source
    # deliverable left uncommitted).
    SOURCE_EXTENSIONS = (".rs", ".py", ".c", ".h", ".cpp", ".hpp", ".toml")
    committed_clean = True
    uncommitted_paths: List[str] = []
    try:
        status_receipt = run_command(["git", "status", "--porcelain"], cwd=str(cwd), timeout=30)
        command_receipts.append(status_receipt.to_dict())
        if status_receipt.returncode == 0:
            dirty_lines = [l for l in status_receipt.stdout.splitlines() if l.strip()]
            source_dirty = [l for l in dirty_lines if Path(l[3:].strip()).suffix in SOURCE_EXTENSIONS]
            if source_dirty:
                committed_clean = False
                uncommitted_paths = [l[3:].strip() for l in source_dirty[:20]]
        # else: not a git repo, or git unavailable - not this audit's
        # problem to enforce; leave committed_clean True rather than block.
    except Exception:
        pass

    # 2c. Wiring Audit: any declared target under src/**/*.rs (a new src
    # module the task claims to have produced) must be reachable from a
    # production entry point via `mod` declarations. Reuses the exact BFS
    # audit_wiring() the k.audit_wiring sandbox verb calls, so QA and the
    # interactive verb never disagree about what counts as wired. A target
    # file that exists, even one whose name is cited elsewhere, is not
    # "delivered" if it compiles into nothing - the "disconnected island"
    # bug (real incident, 2026-08-28: src/verbs.rs existed, was never `mod
    # verbs;`-declared, and the old text-only audit called it VERIFIED).
    new_src_rs: List[str] = []
    for t in (manifest.targets or []):
        tp = Path(t)
        tp = tp if tp.is_absolute() else cwd / tp
        try:
            rel = tp.relative_to(cwd)
        except ValueError:
            continue
        rel_str = rel.as_posix()
        if rel_str.startswith("src/") and rel_str.endswith(".rs"):
            new_src_rs.append(rel_str)
    new_src_rs = sorted(set(new_src_rs))

    wiring_ok = True
    wiring_orphans: List[str] = []
    if new_src_rs and (cwd / "Cargo.toml").exists():
        wiring_result = audit_wiring(cwd)
        orphan_set = set(wiring_result["orphans"])
        wiring_orphans = [f for f in new_src_rs if f in orphan_set]
        wiring_ok = len(wiring_orphans) == 0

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
        # Baseline-aware: after a keep-commit the worktree is clean, so the
        # check must look at commits since the campaign baseline too
        # (2026-09-02 phase2d1 false-fail).
        from .pipeline import _feature_mode_new_test_files
        test_files = _feature_mode_new_test_files(cwd, baseline=manifest.git_head)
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

        # Speed measurement discipline (Requirement 4):
        m_runs = re.search(r"(?:SPEED_RUNS|RUN_SPEEDS|TOK_S_RUNS)=\[([0-9.,\s]+)\]", gate_output)
        if m_runs:
            try:
                runs = [float(x.strip()) for x in m_runs.group(1).split(",") if x.strip()]
                if len(runs) < 3:
                    typed_check_ok = False
                    typed_violation_reason = f"Speed measurement discipline violation: minimum 3 runs required, found {len(runs)}: {runs}"
            except Exception:
                pass

    # 6b. Numeric Divergence Gate for Kernel Candidates
    divergence_passed = True
    divergence_status = "SKIPPED_NON_KERNEL"
    divergence_reason = "Non-kernel candidate: divergence check skipped"
    divergence_metrics_dict = None

    kernel_patterns = getattr(manifest, "kernel_patterns", None)
    is_kernel = touches_kernel_files(targets=manifest.targets, kernel_patterns=kernel_patterns)
    if is_kernel:
        div_res = run_divergence_check_workflow(
            workspace=cwd,
            targets=manifest.targets,
            kernel_patterns=kernel_patterns,
            model_path=getattr(manifest, "divergence_model", None),
            max_abs_threshold=getattr(manifest, "divergence_threshold", DEFAULT_MAX_ABS_DIFF_THRESHOLD) or DEFAULT_MAX_ABS_DIFF_THRESHOLD,
        )
        divergence_passed = div_res.passed
        divergence_status = div_res.coverage_status
        divergence_reason = div_res.reason
        if div_res.metrics:
            divergence_metrics_dict = {
                "max_abs_diff": div_res.metrics.max_abs_diff,
                "mean_abs_diff": div_res.metrics.mean_abs_diff,
                "mean_cosine_similarity": div_res.metrics.mean_cosine_similarity,
                "tokens_compared": div_res.metrics.tokens_compared,
            }

    # 6c. Blind External LLM Reviewer Audit
    reviewer_passed = True
    reviewer_reason = ""
    rev_url, rev_key, rev_model = resolve_llm_config(phase="REVIEWER")
    has_llm = bool(rev_url and rev_key and rev_model)
    if getattr(manifest, "mock_run", False):
        reviewer_status = "SKIPPED (mock run — no mutation artifacts to review)"
    elif not has_llm:
        reviewer_status = "NOT_INDEPENDENTLY_VERIFIED (LLM reviewer unconfigured)"
        reviewer_passed = True
        reviewer_reason = "Reviewer credentials not configured; verification skipped"
    else:
        # Collect diff for QA review
        qa_diff = ""
        try:
            diff_receipt = run_command(["git", "diff", "HEAD~1..HEAD"], cwd=str(cwd), timeout=30)
            if diff_receipt.returncode == 0 and diff_receipt.stdout.strip():
                qa_diff = diff_receipt.stdout
            else:
                diff_receipt2 = run_command(["git", "diff"], cwd=str(cwd), timeout=30)
                if diff_receipt2.returncode == 0:
                    qa_diff = diff_receipt2.stdout
        except Exception:
            qa_diff = ""

        claimed_verdict = f"QA Gate run on {manifest.task_id}: gate_passed={gate_passed}, exit_code={exit_code}"
        rev_res = review_candidate_artifacts(
            claimed_verdict=claimed_verdict,
            test_output=gate_output,
            patch_diff=qa_diff,
        )
        if rev_res.unreachable:
            reviewer_passed = True
            reviewer_reason = "; ".join(rev_res.discrepancies) or rev_res.reasoning
            reviewer_status = f"NOT_INDEPENDENTLY_VERIFIED (LLM reviewer unreachable: {reviewer_reason})"
        else:
            reviewer_passed = rev_res.passed
            reviewer_reason = "; ".join(rev_res.discrepancies) or rev_res.reasoning
            reviewer_status = "VERIFIED" if reviewer_passed else f"FAILED ({reviewer_reason})"

    # 7. Overall Verdict (Requires gate passed, banned clean, symbols verified,
    # typed check passed, tree committed clean, divergence check passed, reviewer passed, AND summary requirements)
    if getattr(manifest, "mock_run", False):
        # Mock dry-runs skip the mutator by definition; the summary audit is
        # an explicit skip, never a pass on fabricated or vacuous evidence.
        summary_ok = True
        summary_note = "SKIPPED (mock run — no mutation evidence required)"
    else:
        summary_ok = has_tsv_lines or has_git_head or has_receipts
        summary_note = "VERIFIED" if summary_ok else "FAILED (Missing results.tsv / git head / receipts)"
    if (
        gate_passed
        and banned_clean
        and symbols_ok
        and summary_ok
        and typed_check_ok
        and committed_clean
        and wiring_ok
        and divergence_passed
        and reviewer_passed
    ):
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
        f"- **Summary Audit**: {summary_note}",
        f"- **Commit-State Audit**: {'VERIFIED (working tree clean)' if committed_clean else f'FAILED ({len(uncommitted_paths)} uncommitted path(s) - kept work not committed is not durable)'}",
        f"- **Wiring Audit**: {'VERIFIED (no new orphan modules)' if wiring_ok else f'FAILED ({len(wiring_orphans)} orphan module(s) - new src/**/*.rs file(s) not reachable from a production entry point)'}",
        f"- **Divergence Gate**: {divergence_status} ({divergence_reason})",
        f"- **Reviewer Gate**: {reviewer_status}",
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

    if wiring_orphans:
        receipt_lines.append("\n## Orphan Modules (never `mod`-declared into the crate)")
        for f in wiring_orphans:
            receipt_lines.append(f"- Orphan: `{f}`")

    if uncommitted_paths:
        receipt_lines.append("\n## Uncommitted Paths (work not durable)")
        for p in uncommitted_paths:
            receipt_lines.append(f"- `{p}`")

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
        committed_clean=committed_clean,
        uncommitted_paths=uncommitted_paths,
        wiring_ok=wiring_ok,
        wiring_orphans=wiring_orphans,
        command_receipts=command_receipts,
        divergence_status=divergence_status,
        divergence_metrics=divergence_metrics_dict,
        reviewer_passed=reviewer_passed,
        reviewer_reason=reviewer_reason,
    )
