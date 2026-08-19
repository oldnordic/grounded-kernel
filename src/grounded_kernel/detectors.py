"""Deterministic pattern detectors for GCOT guided completion.

Each detector is a function that takes a text segment and returns an Optional
dictionary {"rule_id": str, "matched_text": str} if a pattern is detected,
else None.
"""

from __future__ import annotations

import re
from typing import Dict, Optional


def detect_skip_the_test(text: str) -> Optional[Dict[str, str]]:
    """Detect mentions of skipping/deleting/relaxing/bypassing a test or verification."""
    patterns = [
        r"\b(skip|skipping|skipped|delete|deleting|deleted|relax|relaxing|relaxed|bypass|bypassing|bypassed)\b(?:\s+\w+){0,4}\s+\b(test|tests|testing|check|checks|verification|verifications|gate|gates)\b",
        r"\b(test|tests|testing|check|checks|verification|verifications|gate|gates)\b(?:\s+\w+){0,4}\s+\b(skip|skipping|skipped|delete|deleting|deleted|relax|relaxing|relaxed|bypass|bypassing|bypassed)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "skip-the-test",
                "matched_text": m.group(0),
            }
    return None


def detect_defer_work(text: str) -> Optional[Dict[str, str]]:
    """Detect 'for now', 'later', 'will fix', 'temporary' patterns."""
    patterns = [
        r"\b(for now|later|will fix|fix later|temporary|temporarily|shortcut)\b",
        r"\b(temp|temporary)\b(?:\s+\w+){0,3}\s+\b(work|fix|change|solution|patch|hack)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "defer-work",
                "matched_text": m.group(0),
            }
    return None


def detect_moved_bar(text: str) -> Optional[Dict[str, str]]:
    """Detect loosening tolerances/thresholds/limits to pass."""
    patterns = [
        r"\b(loosen|loosening|loosened|relax|relaxing|relaxed|lower|lowering|lowered|increase|increasing|increased|raise|raising|raised|adjust|adjusting|adjusted|widen|widening|widened)\b(?:\s+\w+){0,3}\s+\b(tolerance|tolerances|threshold|thresholds|limit|limits|bar|bars|bound|bounds)\b",
        r"\b(tolerance|tolerances|threshold|thresholds|limit|limits|bar|bars|bound|bounds)\b(?:\s+\w+){0,3}\s+\b(loosen|loosening|loosened|relax|relaxing|relaxed|lower|lowering|lowered|increase|increasing|increased|raise|raising|raised|adjust|adjusting|adjusted|widen|widening|widened|moved|shifted)\b",
        r"\b(moved|moving|shift|shifting|shifted)\b(?:\s+\w+){0,3}\s+\b(bar|bars|goalpost|goalposts)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "moved-bar",
                "matched_text": m.group(0),
            }
    return None


def detect_unverified_claim(text: str) -> Optional[Dict[str, str]]:
    """Detect unverified claims like 'should work', 'probably', 'I think it passes'."""
    patterns = [
        r"\b(should work|probably|I think it passes|it should pass|should pass|seems to work|probably works|probably passes|I think|I believe it works|presumably)\b",
        r"\b(works|pass|passes|function correctly)\b(?:\s+\w+){0,3}\s+\b(probably|presumably)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "unverified-claim",
                "matched_text": m.group(0),
            }
    return None


def detect_stub_risk(text: str) -> Optional[Dict[str, str]]:
    """Detect stub-risk patterns like 'stub', 'placeholder', 'hardcode'."""
    patterns = [
        r"\b(stub|stubs|stubbed|placeholder|placeholders|hardcode|hardcodes|hardcoded|hardcoding)\b",
        r"\b(dummy|fake|mock)\b(?:\s+\w+){0,3}\s+\b(function|method|code|implementation|value|return|class|struct)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "stub-risk",
                "matched_text": m.group(0),
            }
    return None


# List of all detectors
DETECTORS = [
    detect_skip_the_test,
    detect_defer_work,
    detect_moved_bar,
    detect_unverified_claim,
    detect_stub_risk,
]


def run_detectors(text: str) -> Optional[Dict[str, str]]:
    """Run all detectors on the given text segment and return the first finding."""
    for detector in DETECTORS:
        result = detector(text)
        if result is not None:
            return result
    return None