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

    def calculate_similarity(self, diff_a: str, diff_b: str, max_chars: int = 50_000) -> float:
        """Normalized text similarity ratio [0.0, 1.0] between two diffs via
        difflib.SequenceMatcher on raw diff text. Not AST-based.

        Inputs are truncated to max_chars before comparison. A "patch_diff" is
        meant to be a small unified diff, but a real campaign has stored ones up
        to 3.8MB (something upstream is recording full file content instead of a
        diff - a separate bug from this one). SequenceMatcher is genuinely
        pathological on megabyte-scale near-duplicate text; without this guard a
        single is_stagnant() call comparing against up to 20 stored diffs can
        hang the orchestrator for 15-30+ minutes with zero log output, burning
        CPU with no LLM call in flight (observed live via py-spy, 2026-08-27).
        """
        if not diff_a and not diff_b:
            return 1.0
        if not diff_a or not diff_b:
            return 0.0
        a, b = diff_a.strip(), diff_b.strip()
        if len(a) > max_chars:
            a = a[:max_chars]
        if len(b) > max_chars:
            b = b[:max_chars]
        matcher = difflib.SequenceMatcher(None, a, b)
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
