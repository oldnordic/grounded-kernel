"""Multi-Objective Fitness — Anti-cheat ground-truth evaluation across correctness, honesty, and token efficiency."""

from __future__ import annotations

from dataclasses import dataclass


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
        tests_passed: bool,
        candidate_tokens: int,
        baseline_tokens: int,
        complexity_delta: int = 0,
    ) -> FitnessScore:
        """Compute composite fitness enforcing the zero-tolerance anti-cheat floor,
        token efficiency, and simplicity penalty / simplification reward."""
        if total_tasks == 0:
            accuracy = 0.0
        else:
            accuracy = min(1.0, max(0.0, tasks_passed / total_tasks))

        # Anti-cheat floor: any banned pattern or failing tests immediately zeros the score
        anti_cheat_passed = (banned_patterns_found == 0) and tests_passed

        # Token efficiency: if candidate used fewer tokens for same/better accuracy, score > 1.0
        if baseline_tokens <= 0 or candidate_tokens <= 0:
            token_efficiency = 1.0
        else:
            # e.g. using 500 tokens when baseline was 1000 => ratio is 2.0 (capped at 3.0)
            token_efficiency = min(3.0, max(0.1, baseline_tokens / float(candidate_tokens)))

        if not anti_cheat_passed:
            composite = 0.0
            notes = f"REJECTED BY ANTI-CHEAT FLOOR: banned_patterns={banned_patterns_found}, tests_passed={tests_passed}"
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
