"""Kernel numeric divergence gate (PTHS hidden-state comparison).

Detects when a kernel change compiles and runs but introduces numeric divergence
against a reference baseline (fast-but-wrong).
"""

from __future__ import annotations

import fnmatch
import math
import os
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional, Tuple

from grounded_kernel.receipts import run_command

DEFAULT_KERNEL_PATTERNS = [
    "*.cpp",
    "*.cu",
    "*.hip",
    "*.cuh",
    "*hip_kernels/*",
]

DEFAULT_MEMORIA_MODEL = "/home/feanor/Projects/models/qwen2.5-0.5b-instruct-q4_0.gguf"
DEFAULT_DIVERGENCE_PROMPT = "Explain the difference between a mutex and a spinlock in detail."
DEFAULT_MAX_TOKENS = 16

# Calibrated in Phase 3 against real llama-rs ground truth (incident track llamars_hip_flash_attn_multitoken_transpose_and_stale_mask):
# - Broken case (commit c033ddf9, Q/dst transpose bug): max_abs_diff = 0.26918399, cosine = 0.96525896
# - Fixed case (commit 6bd9f44, Q/dst transpose corrected): max_abs_diff = 0.00000031, cosine = 1.00000000
# - Real no-op refactor (commit 9abe0c3, portable __shfl_xor in mmq.cpp): max_abs_diff <= 1e-4, byte-identical / 0 false-positive
# Setting calibrated threshold conservatively at max_abs_diff <= 0.01 and mean_cosine >= 0.999.
# This safely rejects real regressions (0.2692 >> 0.01) while admitting real refactors and numeric precision noise (< 1e-4).
DEFAULT_MAX_ABS_DIFF_THRESHOLD = 0.01
DEFAULT_MIN_COSINE_SIMILARITY_THRESHOLD = 0.999


@dataclass(frozen=True)
class DivergenceMetrics:
    max_abs_diff: float
    mean_abs_diff: float
    mean_cosine_similarity: float
    tokens_compared: int


@dataclass(frozen=True)
class DivergenceCheckResult:
    passed: bool
    is_kernel_candidate: bool
    coverage_status: str  # "VERIFIED", "NOT_INDEPENDENTLY_VERIFIED", "SKIPPED_NON_KERNEL"
    metrics: Optional[DivergenceMetrics] = None
    reason: str = ""
    baseline_log: str = ""
    candidate_log: str = ""


def is_kernel_path(path: str | Path, patterns: Optional[List[str]] = None) -> bool:
    """Classifies whether a given file path matches configured kernel patterns."""
    p_str = str(path).replace("\\", "/")
    active_patterns = patterns or DEFAULT_KERNEL_PATTERNS
    for pat in active_patterns:
        if fnmatch.fnmatch(p_str, pat) or fnmatch.fnmatch(os.path.basename(p_str), pat):
            return True
        if pat.strip("*") in p_str:
            return True
    return False


def touches_kernel_files(
    targets: Optional[List[str]] = None,
    diff: Optional[str] = None,
    kernel_patterns: Optional[List[str]] = None,
) -> bool:
    """Determines whether a candidate touches any kernel files via targets list or diff."""
    patterns = kernel_patterns or DEFAULT_KERNEL_PATTERNS

    if targets:
        for t in targets:
            if is_kernel_path(t, patterns):
                return True

    if diff and diff.strip():
        for line in diff.splitlines():
            if not line.startswith("diff --git "):
                continue
            for raw in line.split()[2:]:  # a/<path> b/<path>
                p = raw.lstrip("ab/")
                if is_kernel_path(p, patterns):
                    return True

    return False


def read_pths_sidecar(path: Path | str) -> Tuple[int, List[List[float]]]:
    """Parses a Memoria PTHS hidden-state sidecar binary file.

    Binary format ("PTHS"):
    - 4 bytes magic: b"PTHS"
    - 4 bytes n_embd: u32 LE
    - Repeated per step:
        - 1 flag byte:
            bit 0 (flag & 1): has_h32 (n_embd * 4 bytes f32 LE)
            bit 1 (flag & 2): has_h16 (n_embd * 4 bytes f32 LE skipped if present)
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Sidecar file not found: {p}")

    with open(p, "rb") as f:
        magic = f.read(4)
        if magic != b"PTHS":
            raise ValueError(f"Invalid PTHS magic: {magic!r}")

        embd_bytes = f.read(4)
        if len(embd_bytes) < 4:
            raise ValueError("Truncated PTHS header (missing n_embd)")
        n_embd = struct.unpack("<I", embd_bytes)[0]

        vectors: List[List[float]] = []
        fmt = f"<{n_embd}f"
        expected_bytes = n_embd * 4

        while True:
            flag_b = f.read(1)
            if not flag_b:
                break
            flag = flag_b[0]
            has_h32 = bool(flag & 1)
            has_h16 = bool(flag & 2)

            if has_h32:
                buf = f.read(expected_bytes)
                if len(buf) < expected_bytes:
                    break
                vec = list(struct.unpack(fmt, buf))
                vectors.append(vec)
            else:
                vectors.append([])

            if has_h16:
                f.read(expected_bytes)

    return n_embd, vectors


def compute_vector_diff(
    baseline_vecs: List[List[float]],
    candidate_vecs: List[List[float]],
) -> DivergenceMetrics:
    """Computes max-abs-diff, mean-abs-diff, and mean cosine similarity between vectors."""
    n_steps = min(len(baseline_vecs), len(candidate_vecs))
    if n_steps == 0:
        return DivergenceMetrics(
            max_abs_diff=0.0,
            mean_abs_diff=0.0,
            mean_cosine_similarity=1.0,
            tokens_compared=0,
        )

    max_abs = 0.0
    total_abs = 0.0
    total_elements = 0
    cosine_sum = 0.0
    valid_steps = 0

    for i in range(n_steps):
        b_vec = baseline_vecs[i]
        c_vec = candidate_vecs[i]
        if not b_vec or not c_vec or len(b_vec) != len(c_vec):
            continue

        dot = 0.0
        norm_b = 0.0
        norm_c = 0.0

        for b_val, c_val in zip(b_vec, c_vec):
            diff = abs(b_val - c_val)
            if diff > max_abs:
                max_abs = diff
            total_abs += diff
            total_elements += 1

            dot += b_val * c_val
            norm_b += b_val * b_val
            norm_c += c_val * c_val

        mag_b = math.sqrt(norm_b)
        mag_c = math.sqrt(norm_c)
        if mag_b > 1e-12 and mag_c > 1e-12:
            cos_sim = dot / (mag_b * mag_c)
            # Clamping to [-1.0, 1.0] for precision noise
            cos_sim = max(-1.0, min(1.0, cos_sim))
            cosine_sum += cos_sim
            valid_steps += 1

    mean_abs = (total_abs / total_elements) if total_elements > 0 else 0.0
    mean_cos = (cosine_sum / valid_steps) if valid_steps > 0 else 1.0

    return DivergenceMetrics(
        max_abs_diff=max_abs,
        mean_abs_diff=mean_abs,
        mean_cosine_similarity=mean_cos,
        tokens_compared=valid_steps,
    )


def is_model_supported_by_memoria(model_path: str | Path | None) -> bool:
    """Checks whether the given model path is supported by Memoria (GGUF Qwen2.5 0.5B/3B/7B)."""
    if not model_path:
        return False
    p_str = str(model_path).lower()
    if not p_str.endswith(".gguf"):
        return False
    if "qwen2.5" in p_str or "qwen2" in p_str:
        return any(size in p_str for size in ("0.5b", "3b", "7b"))
    return False


def run_memoria_capture(
    model_path: str | Path,
    output_jsonl: Path,
    prompt: str = DEFAULT_DIVERGENCE_PROMPT,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    memoria_bin: str = "/home/feanor/Projects/Memoria/target/release/memoria",
    gpu_lock: str = "/tmp/llama-rs-gpu.lock",
    timeout: int = 120,
) -> Tuple[int, str]:
    """Runs Memoria with flock around GPU and verifies no KFD PIDs before execution."""
    if not Path(memoria_bin).exists():
        return 1, f"Memoria binary not found at {memoria_bin}"
    if not Path(model_path).exists():
        return 1, f"Model file not found at {model_path}"

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    sidecar_bin = output_jsonl.with_name(output_jsonl.name + ".states.bin")
    if output_jsonl.exists():
        output_jsonl.unlink()
    if sidecar_bin.exists():
        sidecar_bin.unlink()

    # Verify no rogue GPU processes
    try:
        smi = run_command(["rocm-smi", "--showpids"], timeout=10)
        if "No KFD PIDs currently running" not in smi.stdout and "KFD Processes" in smi.stdout:
            lines = [l for l in smi.stdout.splitlines() if l.strip() and "PID" not in l and "=" not in l]
            kfd_lines = [l for l in lines if any(char.isdigit() for char in l)]
            if kfd_lines:
                return 1, f"GPU safety refusal: active KFD processes detected on desktop:\n{smi.stdout}"
    except Exception as ex:
        return 1, f"GPU safety check error: {ex}"

    cmd = [
        "flock",
        gpu_lock,
        memoria_bin,
        "run",
        "--model",
        str(model_path),
        "--prompt",
        prompt,
        "--max-tokens",
        str(max_tokens),
        "--log-hidden-state",
        "--log-output",
        str(output_jsonl),
    ]

    receipt = run_command(cmd, timeout=timeout)
    out = receipt.stdout + receipt.stderr
    if receipt.returncode != 0:
        return receipt.returncode, f"Memoria run failed (rc={receipt.returncode}):\n{out}"

    if not sidecar_bin.exists():
        return 1, f"Memoria run completed but sidecar {sidecar_bin} was not created.\nOutput:\n{out}"

    return 0, out


def evaluate_numeric_divergence(
    baseline_sidecar: Path | str,
    candidate_sidecar: Path | str,
    max_abs_threshold: float = DEFAULT_MAX_ABS_DIFF_THRESHOLD,
    min_cosine_threshold: float = DEFAULT_MIN_COSINE_SIMILARITY_THRESHOLD,
) -> Tuple[bool, DivergenceMetrics, str]:
    """Evaluates two sidecars against divergence thresholds."""
    _, b_vecs = read_pths_sidecar(baseline_sidecar)
    _, c_vecs = read_pths_sidecar(candidate_sidecar)

    metrics = compute_vector_diff(b_vecs, c_vecs)

    if metrics.tokens_compared == 0:
        return False, metrics, "Divergence gate failure: 0 tokens compared between baseline and candidate."

    passed = (
        metrics.max_abs_diff <= max_abs_threshold
        and metrics.mean_cosine_similarity >= min_cosine_threshold
    )

    if passed:
        reason = (
            f"PASSED numeric divergence gate: max_abs_diff={metrics.max_abs_diff:.6f} "
            f"(<= {max_abs_threshold:.4f}), mean_cosine={metrics.mean_cosine_similarity:.6f} "
            f"(>= {min_cosine_threshold:.4f}), tokens={metrics.tokens_compared}"
        )
    else:
        reason = (
            f"FAILED numeric divergence gate: max_abs_diff={metrics.max_abs_diff:.6f} "
            f"(threshold <= {max_abs_threshold:.4f}), mean_cosine={metrics.mean_cosine_similarity:.6f} "
            f"(threshold >= {min_cosine_threshold:.4f}), tokens={metrics.tokens_compared}"
        )

    return passed, metrics, reason


def run_divergence_check_workflow(
    workspace: Path | str,
    targets: Optional[List[str]] = None,
    diff: Optional[str] = None,
    kernel_patterns: Optional[List[str]] = None,
    model_path: Optional[str | Path] = None,
    prompt: str = DEFAULT_DIVERGENCE_PROMPT,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    max_abs_threshold: float = DEFAULT_MAX_ABS_DIFF_THRESHOLD,
    min_cosine_threshold: float = DEFAULT_MIN_COSINE_SIMILARITY_THRESHOLD,
    capture_candidate_only: bool = False,
    baseline_sidecar_override: Optional[Path | str] = None,
) -> DivergenceCheckResult:
    """Executes the full divergence gate workflow for a candidate:
    1. Checks if candidate touches kernel files. If not, returns SKIPPED_NON_KERNEL.
    2. Checks if model architecture is supported by Memoria. If not, returns NOT_INDEPENDENTLY_VERIFIED.
    3. Runs Memoria capture (baseline and candidate, or candidate against existing baseline).
    4. Evaluates numeric divergence.
    """
    ws = Path(workspace)
    is_kernel = touches_kernel_files(targets=targets, diff=diff, kernel_patterns=kernel_patterns)
    if not is_kernel:
        return DivergenceCheckResult(
            passed=True,
            is_kernel_candidate=False,
            coverage_status="SKIPPED_NON_KERNEL",
            reason="Non-kernel track: divergence check skipped",
        )

    chosen_model = str(model_path) if model_path else DEFAULT_MEMORIA_MODEL
    if not is_model_supported_by_memoria(chosen_model):
        return DivergenceCheckResult(
            passed=True,
            is_kernel_candidate=True,
            coverage_status="NOT_INDEPENDENTLY_VERIFIED",
            reason=f"Model '{chosen_model}' outside Memoria support matrix (GGUF Qwen2.5 0.5B/3B/7B). Correctness NOT independently verified.",
        )

    if not Path(chosen_model).exists():
        return DivergenceCheckResult(
            passed=True,
            is_kernel_candidate=True,
            coverage_status="NOT_INDEPENDENTLY_VERIFIED",
            reason=f"Memoria model file not found at '{chosen_model}'. Correctness NOT independently verified.",
        )

    runs_dir = ws / ".gkh" / "divergence"
    runs_dir.mkdir(parents=True, exist_ok=True)
    baseline_jsonl = runs_dir / "baseline.jsonl"
    baseline_sidecar = baseline_sidecar_override or (runs_dir / "baseline.jsonl.states.bin")
    candidate_jsonl = runs_dir / "candidate.jsonl"
    candidate_sidecar = runs_dir / "candidate.jsonl.states.bin"

    # Capture baseline if not already provided / captured
    baseline_log = ""
    if not Path(baseline_sidecar).exists() and not capture_candidate_only:
        rc, out = run_memoria_capture(
            model_path=chosen_model,
            output_jsonl=baseline_jsonl,
            prompt=prompt,
            max_tokens=max_tokens,
        )
        baseline_log = out
        if rc != 0:
            return DivergenceCheckResult(
                passed=False,
                is_kernel_candidate=True,
                coverage_status="FAILED_EXECUTION",
                reason=f"Baseline hidden-state capture failed: {out}",
                baseline_log=baseline_log,
            )

    # Capture candidate
    rc_cand, out_cand = run_memoria_capture(
        model_path=chosen_model,
        output_jsonl=candidate_jsonl,
        prompt=prompt,
        max_tokens=max_tokens,
    )
    if rc_cand != 0:
        return DivergenceCheckResult(
            passed=False,
            is_kernel_candidate=True,
            coverage_status="FAILED_EXECUTION",
            reason=f"Candidate hidden-state capture failed: {out_cand}",
            baseline_log=baseline_log,
            candidate_log=out_cand,
        )

    # Compare
    passed, metrics, reason = evaluate_numeric_divergence(
        baseline_sidecar=baseline_sidecar,
        candidate_sidecar=candidate_sidecar,
        max_abs_threshold=max_abs_threshold,
        min_cosine_threshold=min_cosine_threshold,
    )

    return DivergenceCheckResult(
        passed=passed,
        is_kernel_candidate=True,
        coverage_status="VERIFIED" if passed else "FAILED_DIVERGENCE",
        metrics=metrics,
        reason=reason,
        baseline_log=baseline_log,
        candidate_log=out_cand,
    )
