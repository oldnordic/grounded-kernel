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


def detect_hesitation_archaeology(text: str) -> Optional[Dict[str, str]]:
    """Detect hesitation loops where the model searches git history instead of patching."""
    patterns = [
        r"\b(git\s+log|git\s+show|check\s+git|search\s+git|past\s+commits|git\s+history|look\s+at\s+commits|git\s+diff\s+HEAD)\b",
        r"\b(let\s+me|let's|lets)\s+(check|search|inspect|read)\s+(the\s+)?(git|commit|history)\b",
        r"k\.exec\s*\(\s*['\"][^'\"]*git\s+(log|show|whatchanged)",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "anti-hesitation",
                "matched_text": m.group(0),
                "guidance": "Do NOT inspect git log, git show, or past commits. You have sufficient context. Formulate your fix directly using k.patch(path, target=..., replacement=...) or verify with pytest.",
            }
    return None


def detect_bare_return_code(text: str) -> Optional[Dict[str, str]]:
    """Detect bare return statements in top-level code blocks that should be inside k.patch()."""
    if "```python" in text or "return " in text:
        m = re.search(r"^\s*return\s+.*$", text, re.MULTILINE)
        if m and "def " not in text[:m.start()]:
            return {
                "rule_id": "bare-return-syntax",
                "matched_text": m.group(0),
                "guidance": "Do NOT write naked return statements at top level. Wrap the modified code inside k.patch(path, target=..., replacement=...) to apply changes.",
            }
    return None


def detect_search_divergence(text: str) -> Optional[Dict[str, str]]:
    """Detect reading broad framework internals when the issue is in a specific target class."""
    patterns = [
        r"k\.read\s*\(\s*['\"][^'\"]*(?:concrete/summations|core/basic|core/expr|core/evalf)\.py['\"],\s*start=(?:[4-9]\d{2}|\d{4,})",
        r"\b(reading|inspecting|checking)\s+(through|all of)\s+(the\s+)?(summation|evalf|core)\s+engine\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "target-localization",
                "matched_text": m.group(0),
                "guidance": "Avoid deep reading of generic framework internals. Inspect the specific object/class mentioned in the task (e.g. Identity, Matrix, Function) or run a 3-line reproduction script to trace the exact method call.",
            }
    return None


def detect_naked_script_or_import(text: str) -> Optional[Dict[str, str]]:
    """Detect top-level imports or function definitions written directly in markdown blocks rather than inside k.exec or k.patch."""
    if "```python" in text:
        blocks = re.findall(r"```python\s*([\s\S]*?)(?:```|$)", text)
        for b in blocks:
            m_imp = re.search(r"^\s*(?:from\s+[a-zA-Z0-9_.]+\s+import|import\s+[a-zA-Z0-9_.]+)", b, re.MULTILINE)
            if m_imp and "k.exec" not in b[:m_imp.start()]:
                return {
                    "rule_id": "sandbox-verb-syntax",
                    "matched_text": m_imp.group(0),
                    "guidance": "Do NOT write raw 'import' in your Python block. Use k.exec('python3 -c \"...\"') to execute reproduction scripts in the workspace.",
                }
            m_def = re.search(r"^\s*(?:@classmethod|def\s+[a-zA-Z0-9_]+\s*\()", b, re.MULTILINE)
            if m_def and "k.patch" not in b:
                return {
                    "rule_id": "sandbox-verb-syntax",
                    "matched_text": m_def.group(0),
                    "guidance": "Do NOT write raw function definitions at top level. Use k.patch(path, target=..., replacement=...) to apply changes directly to the source file.",
                }
    return None


def detect_read_hesitation_loop(text: str) -> Optional[Dict[str, str]]:
    """Detect repetitive reading or re-searching without patching when context has already been acquired."""
    patterns = [
        r"\b(let\s+me|let's|lets)\s+(re-read|read\s+again|search\s+again|check\s+again|look\s+again|inspect\s+again|verify\s+again)\b",
        r"\b(let's|let\s+me|lets)\s+(check|search|read)\s+[^.\n]+\s+(again|one\s+more\s+time)\b",
        r"\b(still|once\s+more)\s+(need\s+to|should)\s+(check|search|read|look\s+at)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "anti-hesitation-loop",
                "matched_text": m.group(0),
                "guidance": "You have already searched and read the surrounding code. Do NOT re-read the same functions or files again. Formulate your solution and apply it immediately using k.patch(path, target=..., replacement=...).",
            }
    return None


def detect_uncertified_math(text: str) -> Optional[Dict[str, str]]:
    """Detect bare arithmetic or numeric calculation claims in conclusions without oracle certification."""
    patterns = [
        r"\b\d+(?:\.\d+)?\s*[\+\-\*\/\^]\s*\d+(?:\.\d+)?\s*=\s*-?\d+(?:\.\d+)?\b",
        r"\b(?:calculated|computed|evaluated)\s+(?:that\s+)?\d+(?:\.\d+)?\s*[\+\-\*\/\^]\s*\d+(?:\.\d+)?\s*(?:is|=|equals)\s*-?\d+(?:\.\d+)?\b",
        r"\b\d+\s+(?:plus|minus|times|divided by)\s+\d+\s+(?:is|=|equals)\s+-?\d+\b",
        r"\b(?:arithmetic|calculation|math)\s+(?:shows|gives|proves|yields|calculated)\s+(?:that\s+)?\d+\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return {
                "rule_id": "uncertified-math",
                "matched_text": m.group(0),
                "guidance": "Model-computed arithmetic is forbidden in receipts/evidence. Any numeric claim must carry bridge certification via k.calc() or k.solve() in the same turn.",
            }
    return None


def detect_prose_code_block(text: str) -> Optional[Dict[str, str]]:
    """Detect substantial code emitted in a NON-python fenced block with no
    k.write/k.patch call in the same message.

    The harness only executes ```python blocks. Code written in ```rust,
    ```toml or any other fenced block is prose — it creates NOTHING on disk.
    (gkh-rust run-5 evidence: the worker 'wrote' src/receipt.rs as markdown
    4+ times across iterations; the file never existed.)
    """
    if "k.write(" in text or "k.patch(" in text:
        return None
    for m in re.finditer(r"```(rust|toml|c|cpp|sh|bash|javascript|typescript|go|java|yaml|json)\s*\n([\s\S]*?)(?:```|$)", text, re.IGNORECASE):
        body = m.group(2).strip()
        if body.count("\n") >= 4:  # substantial content, not a one-liner
            return {
                "rule_id": "prose-code-block",
                "matched_text": f"```{m.group(1)} block ({body.count(chr(10)) + 1} lines)",
                "guidance": "Code in a non-python fenced block is PROSE — nothing was written to disk. Files are created/modified ONLY via k.write(path, content) or k.patch(path, target=..., replacement=...) inside a ```python block. Re-emit the file now via k.write.",
            }
    return None


def detect_post_compaction_amnesia(
    text: str,
    read_paths_prior: Optional[set[str]] = None,
    has_compaction: bool = False,
) -> Optional[Dict[str, str]]:
    """Detect post-compaction duplicate reading or amnesia expressions without self-healing recall."""
    if not has_compaction:
        return None

    # Check for self-healing recall in the same turn
    has_recall_verb = bool(re.search(r"k\.(?:recall|recall_thread|recall_rules)\s*\(", text))

    # 1. Check for duplicate reads of previously read paths
    if read_paths_prior:
        read_matches = re.findall(r"k\.read\s*\(\s*['\"]([^'\"]+)['\"]", text)
        for r_path in read_matches:
            if r_path in read_paths_prior:
                return {
                    "rule_id": "post-compaction-amnesia",
                    "matched_text": f"k.read('{r_path}')",
                    "guidance": "CONTEXT COMPACTED: Earlier turns were moved to cold store. You already read this path in earlier turns. Query past context via k.recall_thread / k.recall before re-reading. This is non-negotiable.",
                }

    # 2. Check for uncertainty language without self-healing recall
    uncertainty_pattern = (
        r"\b(i don'?t have|unclear what was done|cannot see earlier|can'?t see earlier|"
        r"lost context|lost earlier context|earlier turns? (?:are|were) lost|"
        r"do not have access to earlier|unclear what was previously|don'?t know what was done)\b"
    )
    m = re.search(uncertainty_pattern, text, re.IGNORECASE)
    if m and not has_recall_verb:
        return {
            "rule_id": "post-compaction-amnesia",
            "matched_text": m.group(0),
            "guidance": "CONTEXT COMPACTED: Earlier turns were moved to cold store. If you do not have full understanding of earlier work, query past context via k.recall_thread / k.recall before proceeding. This is non-negotiable.",
        }

    return None


# List of all detectors
DETECTORS = [
    detect_skip_the_test,
    detect_defer_work,
    detect_moved_bar,
    detect_unverified_claim,
    detect_stub_risk,
    detect_uncertified_math,
    detect_hesitation_archaeology,
    detect_bare_return_code,
    detect_search_divergence,
    detect_naked_script_or_import,
    detect_read_hesitation_loop,
    detect_prose_code_block,
    detect_post_compaction_amnesia,
]


def run_detectors(text: str, read_paths_prior: Optional[set[str]] = None, has_compaction: bool = False) -> Optional[Dict[str, str]]:
    """Run all detectors on the given text segment and return the first finding."""
    for detector in DETECTORS:
        if detector == detect_post_compaction_amnesia:
            result = detector(text, read_paths_prior=read_paths_prior, has_compaction=has_compaction)
        else:
            result = detector(text)
        if result is not None:
            return result
    return None