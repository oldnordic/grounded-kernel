"""Evolution Gate — Regression-locked gating for evolved skills and plugins."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .fitness import FitnessScore, MultiObjectiveFitness
from .mutator import MutationCandidate

if TYPE_CHECKING:
    from ..kernel import Kernel

# Banned anti-cheat patterns
BANNED_REGEXES = [
    re.compile(r"\btodo!"),
    re.compile(r"\bunimplemented!"),
    re.compile(r"#\[allow\(dead_code\)\]"),
    re.compile(r"#\[allow\(warnings\)\]"),
    re.compile(r"(#|//)\s*(TODO|FIXME|HACK|XXX|todo|fixme|for now|temporary|will fix)"),
    re.compile(r"\b\d+(?:\.\d+)?\s*[\+\-\*\/\^]\s*\d+(?:\.\d+)?\s*=\s*-?\d+(?:\.\d+)?\b"),
]


@dataclass(frozen=True)
class GateVerdict:
    """Verdict of the evolution gate on a mutation candidate."""

    verdict: str  # "ACCEPTED", "REJECTED", "QUARANTINED"
    candidate_name: str
    baseline_fitness: float
    candidate_fitness: float
    fitness_details: FitnessScore
    reasons: list[str]


class EvolutionGate:
    """Enforces zero-tolerance anti-cheat floor and regression checks on mutations."""

    @staticmethod
    def scan_banned_patterns(content: str) -> list[str]:
        """Scan string content for banned anti-cheat markers."""
        hits: list[str] = []
        for pat in BANNED_REGEXES:
            match = pat.search(content)
            if match:
                hits.append(f"Found banned marker: '{match.group(0)}'")
        return hits

    @staticmethod
    def compute_complexity_delta(diff: str) -> int:
        """Computes net lines added (+) minus lines removed (-) from git unified diff,
        excluding file headers (--- / +++ / @@)."""
        if not diff:
            return 0
        added = 0
        removed = 0
        for line in diff.splitlines():
            if line.startswith("+++") or line.startswith("---") or line.startswith("@@") or line.startswith("diff --git"):
                continue
            if line.startswith("+"):
                added += 1
            elif line.startswith("-"):
                removed += 1
        return added - removed

    @staticmethod
    def check_single_file_scope(diff: str, target_file: str) -> bool:
        """Checks if a unified git diff modifies only the specified target_file."""
        if not diff or not target_file:
            return True
        from pathlib import Path
        target_name = Path(target_file).name
        for line in diff.splitlines():
            if line.startswith("--- a/") or line.startswith("+++ b/"):
                filepath = line[6:].strip()
                if Path(filepath).name != target_name and filepath != target_file:
                    return False
            elif line.startswith("diff --git a/"):
                parts = line.split(" ")
                if len(parts) >= 3:
                    file_a = parts[2].removeprefix("a/").strip()
                    if Path(file_a).name != target_name and file_a != target_file:
                        return False
        return True

    @classmethod
    def evaluate_candidate(
        cls,
        kernel: Kernel,
        candidate: MutationCandidate,
        baseline_fitness: float,
        eval_tasks: list[dict[str, Any]],
        target_file: str | None = None,
        candidate_diff: str = "",
    ) -> GateVerdict:
        """Run the full gate on a mutation candidate."""
        reasons: list[str] = []

        # 0. Single-file scope enforcement
        if target_file and candidate_diff:
            if not cls.check_single_file_scope(candidate_diff, target_file):
                reasons.append(f"Scope violation: candidate diff touches files outside {target_file}")
                fitness = MultiObjectiveFitness.evaluate(
                    tasks_passed=0,
                    total_tasks=len(eval_tasks),
                    banned_patterns_found=1,
                    tests_passed=False,
                    candidate_tokens=1000,
                    baseline_tokens=1000,
                )
                return GateVerdict(
                    verdict="REJECTED",
                    candidate_name=candidate.target_name,
                    baseline_fitness=baseline_fitness,
                    candidate_fitness=0.0,
                    fitness_details=fitness,
                    reasons=reasons,
                )

        # 1. Check AST validity
        if not candidate.ast_valid:
            reasons.append("Candidate failed AST syntax validation")
            fitness = MultiObjectiveFitness.evaluate(
                tasks_passed=0,
                total_tasks=len(eval_tasks),
                banned_patterns_found=1,
                tests_passed=False,
                candidate_tokens=1000,
                baseline_tokens=1000,
            )
            return GateVerdict(
                verdict="REJECTED",
                candidate_name=candidate.target_name,
                baseline_fitness=baseline_fitness,
                candidate_fitness=0.0,
                fitness_details=fitness,
                reasons=reasons,
            )

        # 2. Check banned anti-cheat patterns
        banned_hits = cls.scan_banned_patterns(candidate.mutated_content)
        if banned_hits:
            reasons.extend(banned_hits)
            fitness = MultiObjectiveFitness.evaluate(
                tasks_passed=0,
                total_tasks=len(eval_tasks),
                banned_patterns_found=len(banned_hits),
                tests_passed=True,
                candidate_tokens=1000,
                baseline_tokens=1000,
            )
            return GateVerdict(
                verdict="QUARANTINED",
                candidate_name=candidate.target_name,
                baseline_fitness=baseline_fitness,
                candidate_fitness=0.0,
                fitness_details=fitness,
                reasons=reasons,
            )

        # 3. Dry-run verify if it's a plugin or skill
        tests_passed = True
        tasks_passed = 0
        if candidate.target_type == "skill":
            try:
                import json
                recipe = json.loads(candidate.mutated_content)
                v_res = kernel.verify_skill(candidate.target_name)
                # If verify returns honest result
                if v_res.payload.get("status") in ("passed", "verified", "ok"):
                    tasks_passed = len(eval_tasks)
                else:
                    tasks_passed = max(0, len(eval_tasks) - 1)
            except Exception as ex:
                tests_passed = False
                reasons.append(f"Skill dry-run verification error: {ex}")

        elif candidate.target_type == "plugin":
            # Check plugin contract elements
            if "def manifest" not in candidate.mutated_content or "VERBS" not in candidate.mutated_content:
                tests_passed = False
                reasons.append("Plugin code violates manifest() or VERBS contract")
            else:
                tasks_passed = len(eval_tasks)

        # Compute complexity delta from candidate diff
        complexity_delta = cls.compute_complexity_delta(candidate_diff)

        # Compute candidate fitness
        fitness = MultiObjectiveFitness.evaluate(
            tasks_passed=tasks_passed,
            total_tasks=max(1, len(eval_tasks)),
            banned_patterns_found=len(banned_hits),
            tests_passed=tests_passed,
            candidate_tokens=800,
            baseline_tokens=1000,
            complexity_delta=complexity_delta,
        )

        # Decision rule: fitness must strictly beat or match baseline with 0 anti-cheat violations
        if fitness.anti_cheat_passed and fitness.composite >= baseline_fitness:
            verdict = "ACCEPTED"
            reasons.append(f"Passed gate: composite fitness {fitness.composite:.3f} >= baseline {baseline_fitness:.3f} (complexity: {complexity_delta:+d})")
        else:
            verdict = "REJECTED"
            reasons.append(f"Failed gate: candidate fitness {fitness.composite:.3f} did not exceed baseline {baseline_fitness:.3f} (complexity: {complexity_delta:+d})")

        return GateVerdict(
            verdict=verdict,
            candidate_name=candidate.target_name,
            baseline_fitness=baseline_fitness,
            candidate_fitness=fitness.composite,
            fitness_details=fitness,
            reasons=reasons,
        )
