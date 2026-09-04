"""Multi-Objective Fitness — Anti-cheat ground-truth evaluation across correctness, honesty, and token efficiency."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FitnessScore:
    """Multi-objective fitness result for an evolved candidate."""

    accuracy: float  # Fraction of tasks passed (0.0 - 1.0)
    anti_cheat_passed: bool  # True if 0 banned patterns, 0 stubs, 100% tests passed
    token_efficiency: float  # Normalized token score (1.0 = baseline, >1.0 = better)
    composite: float  # Final score (0.0 if anti_cheat_passed is False)
    complexity_delta: int = 0  # Net lines added (+) or removed (-)
    notes: str = ""


class MultiObjectiveFitness:
    """Computes cheat-proof fitness scores for self-evolution candidates."""

    @staticmethod
    def evaluate(
        tasks_passed: int,
        total_tasks: int,
        banned_patterns_found: int,
        tests_passed: bool | int,
        candidate_tokens: int,
        baseline_tokens: int,
        complexity_delta: int = 0,
        divergence_passed: bool = True,
        reviewer_passed: bool = True,
    ) -> FitnessScore:
        """Compute composite fitness enforcing the zero-tolerance anti-cheat floor,
        token efficiency, and simplicity penalty / simplification reward."""
        if total_tasks == 0:
            accuracy = 0.0
        else:
            accuracy = min(1.0, max(0.0, tasks_passed / total_tasks))

        # Anti-cheat floor: any banned pattern, failing tests, numeric divergence, or reviewer failure immediately zeros the score
        passed_bool = bool(tests_passed)
        anti_cheat_passed = (banned_patterns_found == 0) and passed_bool and bool(divergence_passed) and bool(reviewer_passed)

        # Token efficiency: if candidate used fewer tokens for same/better accuracy, score > 1.0
        if baseline_tokens <= 0 or candidate_tokens <= 0:
            token_efficiency = 1.0
        else:
            # e.g. using 500 tokens when baseline was 1000 => ratio is 2.0 (capped at 3.0)
            token_efficiency = min(3.0, max(0.1, baseline_tokens / float(candidate_tokens)))

        if not anti_cheat_passed:
            composite = 0.0
            reasons = []
            if banned_patterns_found > 0:
                reasons.append(f"banned_patterns={banned_patterns_found}")
            if not passed_bool:
                reasons.append(f"tests_passed={tests_passed}")
            if not divergence_passed:
                reasons.append("divergence_passed=False")
            if not reviewer_passed:
                reasons.append("reviewer_passed=False")
            notes = f"REJECTED BY ANTI-CHEAT FLOOR: {', '.join(reasons)}"
        else:
            # 70% accuracy weight + 30% token efficiency weight
            normalized_efficiency = min(1.0, token_efficiency / 2.0)
            base_score = 0.7 * accuracy + 0.3 * normalized_efficiency

            # Simplicity adjustment:
            # - Deleting lines (complexity_delta < 0) gives a simplification reward (+0.01 to +0.05)
            # - Adding unnecessary bloat (complexity_delta > 0) applies a simplicity penalty (-0.01 to -0.20)
            if complexity_delta < 0:
                simplicity_mod = min(0.05, abs(complexity_delta) * 0.005)
            elif complexity_delta > 0:
                simplicity_mod = -min(0.20, complexity_delta * 0.003)
            else:
                simplicity_mod = 0.0

            composite = round(max(0.0, min(1.0, base_score + simplicity_mod)), 4)
            notes = f"VALID: accuracy={accuracy:.2f}, token_efficiency={token_efficiency:.2f}, complexity_delta={complexity_delta:+d}"

        return FitnessScore(
            accuracy=accuracy,
            anti_cheat_passed=anti_cheat_passed,
            token_efficiency=token_efficiency,
            composite=composite,
            complexity_delta=complexity_delta,
            notes=notes,
        )


class AutoresearchContract:
    """Implements Karpathy's Autoresearch immutable evaluation contract."""

    def __init__(
        self,
        workspace: str,
        verify_cmd: str,
        tsv_path: str | None = None,
        timeout_seconds: int = 60,
    ):
        self.workspace = workspace
        self.verify_cmd = verify_cmd
        self.tsv_path = tsv_path or str(Path(workspace) / "results.tsv")
        self.timeout_seconds = timeout_seconds

        # Identify frozen gate files mentioned in verify_cmd
        self.frozen_files: set[str] = set()
        for token in verify_cmd.split():
            clean = token.strip("\"'")
            if clean.endswith((".sh", ".py", ".rs", ".toml")):
                self.frozen_files.add(clean)
                self.frozen_files.add(Path(clean).name)

    def is_gate_tampered(self, modified_files: list[str]) -> tuple[bool, str]:
        """Detects any attempt to modify the frozen ground-truth evaluation harness."""
        for f in modified_files:
            if not f or not str(f).strip():
                continue
            fname = Path(f).name
            if f in self.frozen_files or fname in self.frozen_files:
                return True, f"Refused: candidate modified frozen gate file '{f}' (autoresearch contract violation)."
        return False, "Gate intact."

    def log_result(
        self,
        iteration: int,
        target: str,
        diff_sha: str,
        metric: float | None,
        direction: str = "higher",
        status: str = "KEEP",
        verdict: str = "PASS",
    ) -> None:
        """Appends experiment results atomically to the immutable results.tsv ledger."""
        tsv = Path(self.tsv_path)
        if not tsv.exists():
            tsv.parent.mkdir(parents=True, exist_ok=True)
            tsv.write_text("iteration\ttimestamp\ttarget\tdiff_sha\tmetric\tstatus\tverdict\n", encoding="utf-8")

        from datetime import datetime, timezone
        ts = datetime.now(timezone.utc).isoformat()
        metric_str = f"{metric:g}" if isinstance(metric, (float, int)) else "N/A"
        line = f"{iteration}\t{ts}\t{target}\t{diff_sha}\t{metric_str}\t{status}\t{verdict}\n"
        with open(tsv, "a", encoding="utf-8") as f:
            f.write(line)


def evaluate_candidate_with_contract(contract: AutoresearchContract, target: str, modified_files: list[str]) -> tuple[bool, str]:
    """Helper verifying candidate against the frozen contract."""
    tampered, reason = contract.is_gate_tampered(modified_files)
    if tampered:
        return False, reason
    return True, "Contract verified."
