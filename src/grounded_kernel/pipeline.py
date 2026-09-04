"""GKH Software Factory Pipeline Spine (P1).

Implements the four-phase flow:
  Director -> Investigator -> Mutator -> QA
State passes strictly via HandoffManifest to guarantee context reset.
Stage templates are loaded dynamically from pipeline_templates/<phase>.md.
All phase refusal rules are strictly enforced in code.
"""

import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple

from .errors import KernelError
from .kernel import VERBS, connect
from .llm import is_local_endpoint
from .receipts import run_command
from .tool_schemas import PHASE_VERBS


def _default_turns_per_gen() -> int:
    """Returns local-friendly unbounded turn count on local models, or standard 4 for cloud."""
    if "GKH_TURNS_PER_GEN" in os.environ:
        try:
            return int(os.environ["GKH_TURNS_PER_GEN"])
        except ValueError:
            pass
    if is_local_endpoint():
        return 25  # Local models: electricity, not money. Unblock exploration.
    return 4


@dataclass
class HandoffManifest:
    task_id: str
    spec_path: str
    verify_cmd: str
    targets: List[str]
    bars: Dict[str, Any] = field(default_factory=dict)
    fail_first_receipt: Optional[str] = None
    repo: Optional[str] = None
    cwd: Optional[str] = None
    status: str = "READY"  # READY, IN_PROGRESS, DONE, FAILED
    mutations_count: int = 0
    git_head: Optional[str] = None
    qa_verdict: Optional[str] = None
    receipt_path: Optional[str] = None
    track_type: str = "feature"  # port, bug-hunt, improvement, refactor, feature
    baseline_metric: Optional[float] = None
    target_metric: Optional[float] = None
    metric_direction: str = "higher"
    feature_green_start: bool = False  # feature/port track that started on a green gate — QA must require new test files in the diff
    mock_run: bool = False  # mutator phase was skipped for a mock dry-run — QA summary audit is explicitly skipped, never passed on fake evidence
    llm_max_tokens: Optional[int] = None  # C5: mutator's last known-good (possibly truncation-escalated) generation budget, carried across phase checkpoints and resumes
    scope_contract: Dict[str, Any] = field(default_factory=dict)
    kernel_patterns: Optional[List[str]] = None
    divergence_model: Optional[str] = None
    divergence_threshold: Optional[float] = None
    divergence_status: Optional[str] = None  # VERIFIED, NOT_INDEPENDENTLY_VERIFIED, SKIPPED_NON_KERNEL, FAILED
    divergence_metrics: Optional[Dict[str, Any]] = None

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def from_dict(cls, data: dict) -> "HandoffManifest":
        return cls(**data)

    @classmethod
    def from_json(cls, data: str) -> "HandoffManifest":
        obj = json.loads(data)
        return cls.from_dict(obj)


def load_phase_template(phase_name: str, custom_templates_dir: Optional[Path] = None) -> str:
    """Loads the phase template from pipeline_templates/<phase_name>.md and
    appends the exact sandbox verb signatures scoped to this phase.

    The .md file on disk is the source of truth for phase rules; kernel.VERBS
    is the source of truth for verb signatures. A model given this prompt
    guessed k.read(start_line=...) and hit a TypeError because the .md files
    never carried a verb signature at all - rendering from VERBS here (never
    hand-copying a signature into the .md text) keeps the two from drifting.
    """
    candidates = []
    if custom_templates_dir is not None:
        candidates.append(custom_templates_dir / f"{phase_name}.md")
    # Repo root
    repo_root = Path(__file__).resolve().parent.parent.parent
    candidates.append(repo_root / "pipeline_templates" / f"{phase_name}.md")
    # Package root
    pkg_root = Path(__file__).resolve().parent / "pipeline_templates"
    candidates.append(pkg_root / f"{phase_name}.md")

    for p in candidates:
        if p.exists():
            template_text = p.read_text(encoding="utf-8")
            phase_key = phase_name.upper().replace("-", "_")
            scoped_verb_names = PHASE_VERBS.get(phase_key, PHASE_VERBS["MUTATOR"])
            verb_lines = "\n".join(f"- {VERBS[v]}" for v in scoped_verb_names if v in VERBS)
            return (
                f"{template_text}\n"
                f"Available verbs on `k` (scoped to this phase):\n{verb_lines}\n"
            )
    raise FileNotFoundError(f"Pipeline phase template '{phase_name}.md' not found in: {candidates}")


def _read_gitignore_patterns(cwd: Path) -> List[str]:
    gitignore = cwd / ".gitignore"
    if not gitignore.exists():
        return []
    patterns: List[str] = []
    for raw in gitignore.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            patterns.append(line)
    return patterns


def derive_scope_contract(cwd: Path | str, verify_cmd: str, targets: List[str]) -> Dict[str, Any]:
    """Capture repo-declared scope and baseline git state before mutation."""
    root = Path(cwd)
    baseline_status = ""
    baseline_untracked: List[str] = []

    try:
        status_receipt = run_command(["git", "status", "--porcelain"], cwd=str(root), timeout=30)
        if status_receipt.returncode == 0:
            baseline_status = status_receipt.stdout
    except Exception:
        baseline_status = ""

    try:
        untracked_receipt = run_command(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=str(root),
            timeout=30,
        )
        if untracked_receipt.returncode == 0:
            baseline_untracked = [
                line.strip()
                for line in untracked_receipt.stdout.splitlines()
                if line.strip()
            ]
    except Exception:
        baseline_untracked = []

    return {
        "version": 1,
        "targets": list(targets or []),
        "verify_cmd": verify_cmd,
        "gitignore_patterns": _read_gitignore_patterns(root),
        "baseline_status_porcelain": baseline_status,
        "baseline_untracked": baseline_untracked,
    }


def run_director_phase(
    manifest: HandoffManifest,
    task_text: Optional[str] = None,
    templates_dir: Optional[Path] = None,
) -> HandoffManifest:
    """Director phase: Validates or initializes the track spec using director.md template."""
    _ = load_phase_template("director", custom_templates_dir=templates_dir)
    cwd = Path(manifest.cwd) if manifest.cwd else Path.cwd()
    spec_file = cwd / manifest.spec_path if not Path(manifest.spec_path).is_absolute() else Path(manifest.spec_path)

    if not spec_file.exists():
        if task_text:
            spec_file.parent.mkdir(parents=True, exist_ok=True)
            spec_content = f"# Spec — Task {manifest.task_id}\n\n## Goal\n{task_text}\n\n## Verification\n`{manifest.verify_cmd}`\n"
            spec_file.write_text(spec_content, encoding="utf-8")
        else:
            raise FileNotFoundError(f"Spec file not found: {spec_file}")

    manifest.status = "IN_PROGRESS"
    return manifest


def run_investigator_phase(
    manifest: HandoffManifest,
    auto_scaffold: bool = True,
    templates_dir: Optional[Path] = None,
) -> HandoffManifest:
    """Investigator phase: Selects target files and proves the gate is failing BEFORE mutations.
    
    STAGE-CHECK REFUSAL:
    1. Rejects spec without parseable verify_cmd.
    2. MANDATORY INVARIANT: The verification gate MUST be seen failing first (or green before for refactor)!
    """
    _ = load_phase_template("investigator", custom_templates_dir=templates_dir)
    cwd = Path(manifest.cwd) if manifest.cwd else Path.cwd()
    manifest.scope_contract = derive_scope_contract(cwd, manifest.verify_cmd or "", manifest.targets)

    # 1. Refusal check: verify_cmd must be present and parseable
    if not manifest.verify_cmd or not manifest.verify_cmd.strip():
        raise ValueError("Investigator refusal: Director spec output missing verify_cmd")
    try:
        tokens = shlex.split(manifest.verify_cmd)
        if not tokens:
            raise ValueError("empty tokens")
    except Exception as ex:
        raise ValueError(f"Investigator refusal: Director verify_cmd is unparseable ({ex})")

    # 2. Execute verify_cmd to capture evidence (argv form via sh -c so the
    # receipt records exactly what ran)
    gate_receipt = run_command(["sh", "-c", manifest.verify_cmd], cwd=str(cwd), timeout=180)
    if gate_receipt.timed_out:
        raise subprocess.TimeoutExpired(manifest.verify_cmd, 180)
    proc_rc = gate_receipt.returncode
    proc_out = gate_receipt.stdout + gate_receipt.stderr

    if manifest.track_type == "refactor":
        # Refactor tracks require the gate to be green BEFORE mutations (behavior-preserving)
        if proc_rc != 0:
            raise ValueError(
                f"Refactor refusal: Gate must be green BEFORE refactoring starts, but `{manifest.verify_cmd}` exited non-zero ({proc_rc})!\nOutput:\n{proc_out}"
            )
        manifest.fail_first_receipt = (
            f"--- REFACTOR BASELINE VERIFICATION (GREEN) ---\n"
            f"Command: {manifest.verify_cmd}\n"
            f"Exit code: 0\n"
            f"Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Output:\n{proc_out}\n"
        )
    elif manifest.track_type == "improvement":
        # Improvement tracks capture and freeze baseline metric
        manifest.fail_first_receipt = (
            f"--- IMPROVEMENT BASELINE RECORDING ---\n"
            f"Command: {manifest.verify_cmd}\n"
            f"Exit code: {proc_rc}\n"
            f"Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Output:\n{proc_out}\n"
        )
        if manifest.baseline_metric is None:
            m_val = re.search(r"(?:FITNESS|TOK_S|METRIC|SCORE)[_A-Z]*=(?:[\"'])?([\d\.]+)", proc_out, re.IGNORECASE)
            if m_val:
                manifest.baseline_metric = float(m_val.group(1))
        # Speed measurement discipline (Requirement 4):
        m_runs = re.search(r"(?:SPEED_RUNS|RUN_SPEEDS|TOK_S_RUNS)=\[([0-9.,\s]+)\]", proc_out)
        if m_runs:
            try:
                runs = [float(x.strip()) for x in m_runs.group(1).split(",") if x.strip()]
                if len(runs) >= 3 and manifest.baseline_metric is None:
                    manifest.baseline_metric = sorted(runs)[len(runs) // 2]
            except Exception:
                pass
    else:
        # Standard fail-first invariant — BUT feature/port tracks on a green
        # repo are legitimate TDD: the failing artifact is the NEW test the
        # worker writes first (user's track-type design, memory 943099).
        if proc_rc == 0:
            if manifest.track_type in ("feature", "port"):
                manifest.feature_green_start = True
                manifest.fail_first_receipt = (
                    f"--- FEATURE-MODE BASELINE (GREEN — new work, TDD required) ---\n"
                    f"Command: {manifest.verify_cmd}\n"
                    f"Exit code: 0\n"
                    f"Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"NOTE: gate green at baseline. The track's fail-first proof is the NEW failing test the mutator must add; QA requires new test files in the final diff.\n"
                    f"Output:\n{proc_out}\n"
                )
            else:
                raise ValueError(
                    f"Gate must be watched failing before work starts, but `{manifest.verify_cmd}` exited 0 immediately!\nOutput:\n{proc_out}"
                )
        else:
            # Record fail-first evidence
            manifest.fail_first_receipt = (
                f"--- FAIL-FIRST VERIFICATION RECEIPT ---\n"
                f"Command: {manifest.verify_cmd}\n"
                f"Exit code: {proc_rc}\n"
                f"Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"Output:\n{proc_out}\n"
            )

        # Port track invariant: check test output for 0 tests skipped
        if manifest.track_type == "port":
            m_skip = re.search(r"(\d+)\s+skipped", proc_out, re.IGNORECASE)
            if m_skip and int(m_skip.group(1)) > 0:
                raise ValueError(f"Port track refusal: 0-tests-skipped invariant violated ({m_skip.group(1)} tests skipped in baseline)")

    return manifest


def _feature_mode_new_test_files(cwd, baseline: Optional[str] = None) -> list:
    """New/modified test artifacts vs HEAD. Accepts both new test FILES and
    in-module Rust tests (#[test]/#[cfg(test)] additions in src files — the
    Rust idiom; phase2a evidence: model wrote in-module tests and the
    file-only check refused a real deliverable).

    When `baseline` (the campaign's starting commit, manifest.git_head) is
    given, test files ADDED in `git diff --name-status <baseline>..HEAD` are
    unioned in: after a keep-commit the worktree is clean, and a
    worktree-only check false-fails a campaign whose TDD deliverable was
    already committed (2026-09-02 phase2d1 evidence: QA FAILed a track whose
    keep committed tests/parity_verb_registry.rs, 3 tests green). Without a
    baseline the worktree-only behavior is unchanged.
    """
    try:
        r_diff_names = run_command(["git", "diff", "--name-only"], cwd=str(cwd), timeout=15)
        if r_diff_names.returncode != 0:
            raise KernelError(f"git diff --name-only failed (rc={r_diff_names.returncode}): {r_diff_names.stderr.strip()}")
        r_untracked = run_command(["git", "ls-files", "--others", "--exclude-standard"], cwd=str(cwd), timeout=15)
        if r_untracked.returncode != 0:
            raise KernelError(f"git ls-files failed (rc={r_untracked.returncode}): {r_untracked.stderr.strip()}")
        changed = set(r_diff_names.stdout.split()) | set(r_untracked.stdout.split())
        if baseline and baseline.strip():
            r_since = run_command(
                ["git", "diff", "--name-status", f"{baseline.strip()}..HEAD"],
                cwd=str(cwd), timeout=15,
            )
            if r_since.returncode == 0:
                for line in r_since.stdout.splitlines():
                    parts = line.split("\t")
                    if len(parts) >= 2 and parts[0].startswith("A"):
                        changed.add(parts[-1].strip())
        test_files = [f for f in changed if f.startswith(("tests/", "test/", "gates/")) or f.split("/")[-1].startswith("test_")]
        if test_files:
            return test_files
        # In-module test artifacts: any changed .rs file with new #[test] / #[cfg(test)] content
        r_diff = run_command(["git", "diff"], cwd=str(cwd), timeout=15)
        if r_diff.returncode != 0:
            raise KernelError(f"git diff failed (rc={r_diff.returncode}): {r_diff.stderr.strip()}")
        diff_text = r_diff.stdout
        for f in changed:
            fp = Path(cwd) / f
            if f.endswith(".rs") and fp.exists():
                try:
                    content = fp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "#[test]" in content or "#[cfg(test)]" in content:
                    test_files.append(f + " (in-module tests)")
        if test_files:
            return test_files
        if "#[test]" in diff_text or "#[cfg(test)]" in diff_text:
            return ["(in-module test additions in diff)"]
        return []
    except Exception:
        return []


def _is_gate_or_test_file(path_str: str, verify_cmd: str, cwd: Optional[Path] = None) -> bool:
    """Returns True if the path targets the verification gate or test harness.

    The verify_cmd gate script itself is ABSOLUTELY protected — new or
    existing, a campaign must never target the gate it is measured by.

    Test-directory paths are refused only when the file EXISTS on disk at
    check time: existing test/gate files are immutable to campaigns, but a
    not-yet-existing path under tests/ is a legitimate TDD deliverable
    (2026-09-02 phase2d1 evidence: this refusal blocked a test-first port
    track whose deliverable is tests/parity_verb_registry.rs, while
    feature-mode green-start REQUIRES new test files and the diff-level
    gate-gaming guard already refuses keeps touching existing test files).
    """
    p = Path(path_str)
    # Check if verify_cmd explicitly mentions this file name or path
    try:
        cmd_tokens = shlex.split(verify_cmd)
        for token in cmd_tokens:
            if token in (str(p), p.name, str(p.as_posix())):
                return True
    except Exception:
        pass

    # Check common test directories and prefixes — existing files only.
    parts = p.parts
    if any(part in ("tests", "test", "gates") or part.startswith("test_") or part.endswith("_test.py") or part.endswith("_test.rs") for part in parts):
        on_disk = p if p.is_absolute() else (cwd / p if cwd is not None else p)
        return on_disk.exists()
    return False


def _provision_magellan_db(repo_root: Path, target_db: Path, timeout_seconds: int = 15) -> bool:
    """Self-provision a magellan code-graph index for a target repo instead of
    silently falling back to an empty placeholder DB.

    Found live 2026-08-27: gkh-rust ran an entire campaign with k.investigate()
    silently degraded to a weaker native AST scan, because no magellan index
    existed at the canonical path this function now provisions - the harness had
    real graph-backed lookup available and never used it, purely from a missing
    one-time setup step. Fails open (returns False) on any error: a missing
    magellan binary, a slow/large repo, or an unexpected daemon response must
    never block a campaign from starting - the existing empty-placeholder path
    remains the fallback exactly as before this fix.
    """
    magellan_bin = shutil.which("magellan")
    if not magellan_bin:
        return False
    try:
        if not (repo_root / ".magellan.toml").exists():
            run_command(
                [magellan_bin, "init", "--path", str(repo_root)],
                cwd=os.getcwd(), timeout=10,
            )
        run_command(
            [magellan_bin, "watch", "--root", str(repo_root), "--db", str(target_db)],
            cwd=os.getcwd(), timeout=10,
        )
        # watch dispatches to a background daemon and returns immediately - poll
        # briefly for the file to actually land rather than assume success.
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            if target_db.exists() and target_db.stat().st_size > 0:
                return True
            time.sleep(1)
        return False
    except Exception:
        return False


def run_mutator_phase(
    manifest: HandoffManifest,
    max_iterations: int = 5,
    max_stagnation_per_target: int = 2,
    skip_mutations_for_mock: bool = False,
    templates_dir: Optional[Path] = None,
    turns_per_generation: Optional[int] = None,
) -> HandoffManifest:
    """Mutator phase: Invokes the core GKH supervisor evolution loop.
    
    STAGE-CHECK REFUSAL:
    1. Rejects handoff if fail_first_receipt is missing/empty.
    2. Rejects any mutation candidate that attempts to modify the gate or test files (frozen gate).
    """
    _ = load_phase_template("mutator", custom_templates_dir=templates_dir)
    eff_turns = turns_per_generation if turns_per_generation is not None else _default_turns_per_gen()

    # 1. Refusal check: Handoff must include fail_first_receipt
    if not manifest.fail_first_receipt or not manifest.fail_first_receipt.strip():
        raise ValueError("Mutator refusal: Investigator handoff missing or empty fail_first_receipt (no fail-first proof)")

    cwd = Path(manifest.cwd) if manifest.cwd else Path.cwd()
    target_paths = [Path(t) if Path(t).is_absolute() else cwd / t for t in manifest.targets]

    # 2. Refusal check: Frozen gate enforcement at pipeline level. Existing
    # test/gate files are immutable; not-yet-existing test paths are
    # legitimate TDD deliverables (see _is_gate_or_test_file docstring).
    for t in manifest.targets:
        if _is_gate_or_test_file(t, manifest.verify_cmd, cwd=cwd):
            raise ValueError(f"Mutator refusal: Target '{t}' touches the frozen verification gate. Modifying the gate is strictly forbidden.")

    if skip_mutations_for_mock:
        manifest.mutations_count = 1
        manifest.mock_run = True
        # Record git head if in repo; a mock run outside a repo has no head
        # and the manifest says so (None) rather than carrying a fake one.
        try:
            head_receipt = run_command(["git", "rev-parse", "HEAD"], cwd=str(cwd), timeout=10)
            manifest.git_head = head_receipt.stdout.strip() if head_receipt.returncode == 0 else None
        except Exception:
            manifest.git_head = None
        manifest.status = "DONE"
        return manifest

    from grounded_kernel.evolution.supervisor import SupervisorMetaAgent

    ath_db = Path.home() / ".atheneum" / "atheneum.db"

    # Robust code-index DB resolution
    db_path = None
    if manifest.repo:
        candidate_db = Path.home() / ".magellan" / manifest.repo / f"{manifest.repo}.db"
        if candidate_db.exists():
            db_path = candidate_db
    if not db_path:
        candidate_db = Path.home() / ".magellan" / cwd.name / f"{cwd.name}.db"
        if candidate_db.exists():
            db_path = candidate_db
        elif _provision_magellan_db(cwd, candidate_db):
            db_path = candidate_db
        else:
            gkh_dir = cwd / ".gkh"
            gkh_dir.mkdir(parents=True, exist_ok=True)
            db_path = gkh_dir / "kernel.db"
            if not db_path.exists() or db_path.stat().st_size == 0:
                with closing(sqlite3.connect(str(db_path))) as conn:
                    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT, val TEXT)")
                    conn.commit()

    k = connect(
        str(db_path),
        cwd=str(cwd),
        atheneum_db=str(ath_db) if ath_db.exists() else None,
        timeout=60,
        gate_timeout=60,
    )
    supervisor = SupervisorMetaAgent()

    def verify_fn() -> Tuple[bool, int, int, str]:
        v_resp = k.exec(manifest.verify_cmd, budget=1200)
        rc = v_resp.payload.get("returncode", -1)
        stdout = v_resp.payload.get("stdout", "")
        stderr = v_resp.payload.get("stderr", "")
        passed = (rc == 0)
        out = stdout if stdout else stderr
        # Feature-mode green-start: a green gate alone proves NOTHING — the
        # generation must also have produced new test files (the TDD artifact).
        # Without this, a do-nothing generation "resolves" on the pre-existing
        # green baseline (plan run-2's vacuous-keep evidence).
        if passed and getattr(manifest, "feature_green_start", False):
            test_files = _feature_mode_new_test_files(cwd)
            if not test_files:
                return False, 0, 1, out + "\nFEATURE-MODE: green gate but no new test files — TDD artifact missing, keep refused."
        return passed, 1 if passed else 0, 1, out

    primary_target = str(target_paths[0]) if target_paths else None
    target_files_str = [str(t) for t in target_paths]

    supervisor._active_kernel_patterns = getattr(manifest, "kernel_patterns", None)
    supervisor._active_divergence_model = getattr(manifest, "divergence_model", None)
    supervisor._active_divergence_threshold = getattr(manifest, "divergence_threshold", None)

    mutations = supervisor.evolve_solution_forever(
        k=k,
        task_id=manifest.task_id,
        problem_statement=f"Implement changes according to spec {manifest.spec_path}",
        turns_per_generation=eff_turns,
        verify_fn=verify_fn,
        target_file=primary_target,
        target_files=target_files_str,
        max_stagnation_per_target=max_stagnation_per_target,
        max_total_iterations=max_iterations,
        verify_cmd=manifest.verify_cmd,
        initial_max_tokens=manifest.llm_max_tokens,
        scope_contract=manifest.scope_contract,
    )
    manifest.mutations_count = mutations.get("generations_run", 1) if isinstance(mutations, dict) else len(mutations)
    if isinstance(mutations, dict) and mutations.get("max_tokens") is not None:
        manifest.llm_max_tokens = mutations["max_tokens"]
    try:
        head_receipt = run_command(["git", "rev-parse", "HEAD"], cwd=str(cwd), timeout=10)
        manifest.git_head = head_receipt.stdout.strip() if head_receipt.returncode == 0 else None
    except Exception:
        manifest.git_head = None  # honest: no HEAD readable — never a placeholder string

    return manifest


def run_gkh_pipeline(
    spec_path: Optional[str] = None,
    verify_cmd: Optional[str] = None,
    targets: Optional[List[str]] = None,
    task_id: str = "pipeline_task",
    task_text: Optional[str] = None,
    cwd: Optional[str] = None,
    max_iterations: int = 5,
    skip_mutations_for_mock: bool = False,
    cited_symbols: Optional[List[str]] = None,
    templates_dir: Optional[Path] = None,
    turns_per_generation: Optional[int] = None,
    track_type: str = "feature",
    baseline_metric: Optional[float] = None,
    target_metric: Optional[float] = None,
    metric_direction: str = "higher",
    campaign_id: Optional[str] = None,
    resume_from: Optional[str] = None,
    checkpoint_dir: Optional[Path | str] = None,
    kernel_patterns: Optional[List[str]] = None,
    divergence_model: Optional[str] = None,
    divergence_threshold: Optional[float] = None,
) -> HandoffManifest:
    """Executes the complete four-phase GKH pipeline with versioned, atomic episode checkpointing and resumption."""
    from grounded_kernel.qa import run_qa_phase, QAVerdict
    from .checkpoint import CheckpointManager, EpisodeCheckpoint

    eff_cwd = cwd or str(Path.cwd())

    # Handle Resumption
    if resume_from:
        cp_path = CheckpointManager.resolve_checkpoint_file(resume_from, eff_cwd)
        cp = EpisodeCheckpoint.load(cp_path)
        manifest = HandoffManifest.from_dict(cp.manifest)
        eff_campaign_id = cp.campaign_id
        checkpoint_mgr = CheckpointManager(eff_campaign_id, manifest.cwd or eff_cwd, checkpoint_dir)
        current_phase = cp.phase.upper()
        print(f"🔄 [GKH RESUME] Resuming campaign '{eff_campaign_id}' from phase {current_phase} (turn {cp.turn})")
    else:
        eff_campaign_id = campaign_id or f"campaign_{task_id}_{int(time.time())}"
        checkpoint_mgr = CheckpointManager(eff_campaign_id, eff_cwd, checkpoint_dir)
        manifest = HandoffManifest(
            task_id=task_id,
            spec_path=spec_path or "spec.md",
            verify_cmd=verify_cmd or "cargo test --lib",
            targets=targets or [],
            cwd=eff_cwd,
            receipt_path=str(Path(eff_cwd) / f"qa_receipt_{task_id}.md"),
            track_type=track_type,
            baseline_metric=baseline_metric,
            target_metric=target_metric,
            metric_direction=metric_direction,
            kernel_patterns=kernel_patterns,
            divergence_model=divergence_model,
            divergence_threshold=divergence_threshold,
        )
        current_phase = "DIRECTOR"

    # 1. Director Phase
    if current_phase == "DIRECTOR":
        manifest = run_director_phase(manifest, task_text=task_text, templates_dir=templates_dir)
        checkpoint_mgr.checkpoint_turn(
            phase="INVESTIGATOR",
            turn=0,
            spec_path=manifest.spec_path,
            verify_cmd=manifest.verify_cmd,
            targets=manifest.targets,
            manifest=manifest.to_dict(),
            messages=[],
            receipts=[],
        )
        current_phase = "INVESTIGATOR"

    # 2. Investigator Phase (Watch it fail first)
    if current_phase == "INVESTIGATOR":
        manifest = run_investigator_phase(manifest, templates_dir=templates_dir)
        checkpoint_mgr.checkpoint_turn(
            phase="MUTATOR",
            turn=0,
            spec_path=manifest.spec_path,
            verify_cmd=manifest.verify_cmd,
            targets=manifest.targets,
            manifest=manifest.to_dict(),
            messages=[],
            receipts=[],
        )
        current_phase = "MUTATOR"

    # 3. Mutator Phase (Evolve solution)
    if current_phase == "MUTATOR":
        manifest = run_mutator_phase(
            manifest,
            max_iterations=max_iterations,
            skip_mutations_for_mock=skip_mutations_for_mock,
            templates_dir=templates_dir,
            turns_per_generation=turns_per_generation,
        )
        checkpoint_mgr.checkpoint_turn(
            phase="QA",
            turn=0,
            spec_path=manifest.spec_path,
            verify_cmd=manifest.verify_cmd,
            targets=manifest.targets,
            manifest=manifest.to_dict(),
            messages=[],
            receipts=[],
        )
        current_phase = "QA"

    # 4. QA Phase (Independent gate + audits + receipts)
    if current_phase == "QA":
        qa_res = run_qa_phase(manifest, cited_symbols=cited_symbols, templates_dir=templates_dir)
        manifest.qa_verdict = qa_res.verdict.value
        manifest.divergence_status = qa_res.divergence_status
        manifest.divergence_metrics = qa_res.divergence_metrics
        if qa_res.verdict == QAVerdict.PASS:
            manifest.status = "DONE"
        else:
            manifest.status = "FAILED"

        checkpoint_mgr.checkpoint_turn(
            phase=manifest.status,
            turn=0,
            spec_path=manifest.spec_path,
            verify_cmd=manifest.verify_cmd,
            targets=manifest.targets,
            manifest=manifest.to_dict(),
            messages=[],
            receipts=[],
        )

    # Write final handoff manifest to disk (subsumed by checkpoints during flight, written at completion)
    manifest_path = (Path(manifest.cwd) if manifest.cwd else Path.cwd()) / "handoff_manifest.json"
    manifest_path.write_text(manifest.to_json(), encoding="utf-8")

    return manifest
