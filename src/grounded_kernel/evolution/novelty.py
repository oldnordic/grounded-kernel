"""Novelty Judge and Anti-Stagnation Filter.

Ported from openevolve/novelty_judge.py.
Compares proposed candidate patches against known failed attempts in the lineage
to prevent models from repeating near-identical cosmetic edits.
"""

from __future__ import annotations

import difflib
from typing import Sequence


class NoveltyJudge:
    """Evaluates behavioral and lexical novelty of proposed patches."""

    def __init__(self, stagnation_threshold: float = 0.90) -> None:
        self.stagnation_threshold = stagnation_threshold

    def calculate_similarity(self, diff_a: str, diff_b: str) -> float:
        """Normalized text similarity ratio [0.0, 1.0] between two diffs via
        difflib.SequenceMatcher on raw diff text. Not AST-based."""
        if not diff_a and not diff_b:
            return 1.0
        if not diff_a or not diff_b:
            return 0.0
        matcher = difflib.SequenceMatcher(None, diff_a.strip(), diff_b.strip())
        return matcher.ratio()

    def is_stagnant(self, candidate_diff: str, failed_diffs: Sequence[str]) -> tuple[bool, float, str]:
        """Check if candidate diff is too similar to any previously failed diff.
        
        Returns:
            (is_stagnant, max_similarity, matched_failed_snippet)
        """
        if not candidate_diff or not candidate_diff.strip():
            return False, 0.0, ""

        max_sim = 0.0
        closest_match = ""
        for failed in failed_diffs:
            if not failed or not failed.strip():
                continue
            sim = self.calculate_similarity(candidate_diff, failed)
            if sim > max_sim:
                max_sim = sim
                closest_match = failed

        stagnant = max_sim >= self.stagnation_threshold
        return stagnant, max_sim, closest_match
