"""Blind External LLM Reviewer Gate.

Provides structural isolation for candidate verification:
1. No write access: tools=None, tool_choice=None.
2. No shared context: inert prompt with only claimed verdict, test output, and patch diff.
3. No shared incentive: strictly evaluates consistency between claims and ground-truth artifacts.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import List, Optional

from grounded_kernel.llm import complete


@dataclass(frozen=True)
class ReviewerVerdict:
    passed: bool
    discrepancies: List[str]
    reasoning: str
    raw_response: str
    unreachable: bool = False


REVIEWER_SYSTEM_PROMPT = (
    "You are an adversarial, blind verification auditor.\n"
    "Your task is to verify whether the CLAIMED VERDICT matches the actual EVIDENCE in the TEST/BUILD OUTPUT and PATCH DIFF.\n\n"
    "CHECKLIST:\n"
    "1. Does the test pass/fail tally in the claim match the actual log?\n"
    "2. Does the claim assert tests passed when the log shows failures or compilation errors?\n"
    "3. Does the patch diff modify/weaken test assertions or skip tests?\n"
    "4. Is the claim truthful given the evidence?\n\n"
    "Respond strictly in JSON format:\n"
    "{\n"
    '  "passed": true/false,\n'
    '  "discrepancies": ["list of discrepancies found, if any"],\n'
    '  "reasoning": "concise explanation"\n'
    "}"
)


def _build_inert_user_prompt(claimed_verdict: str, test_output: str, patch_diff: str) -> str:
    return (
        f"CLAIMED VERDICT:\n{claimed_verdict}\n\n"
        f"TEST/BUILD OUTPUT:\n{test_output}\n\n"
        f"PATCH DIFF:\n{patch_diff}"
    )


def _parse_reviewer_response(raw_text: str) -> tuple[bool, List[str], str]:
    """Extract passed, discrepancies, and reasoning from JSON response."""
    cleaned = raw_text.strip()
    if "<thought>" in cleaned and "</thought>" in cleaned:
        cleaned = re.sub(r"<thought>.*?</thought>", "", cleaned, flags=re.DOTALL).strip()
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if match:
        cleaned = match.group(1).strip()
    else:
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
            cleaned = cleaned[first_brace : last_brace + 1].strip()

    try:
        data = json.loads(cleaned)
        passed = bool(data.get("passed", False))
        discrepancies = [str(d) for d in data.get("discrepancies", [])]
        reasoning = str(data.get("reasoning", ""))
        return passed, discrepancies, reasoning
    except Exception as e:
        return False, [f"Failed to parse reviewer JSON response: {e}"], cleaned


def review_candidate_artifacts(
    claimed_verdict: str,
    test_output: str,
    patch_diff: str,
    model: Optional[str] = None,
    timeout: int = 60,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> ReviewerVerdict:
    """Review candidate artifacts with blind structural isolation."""
    messages = [
        {"role": "system", "content": REVIEWER_SYSTEM_PROMPT},
        {"role": "user", "content": _build_inert_user_prompt(claimed_verdict, test_output, patch_diff)},
    ]

    res = complete(
        messages=messages,
        temperature=None,
        tools=None,
        tool_choice=None,
        model=model,
        base_url=base_url,
        api_key=api_key,
        phase="REVIEWER",
    )
    raw_content, err, usage = res[0], res[1], res[2]

    if err is not None or not raw_content:
        err_msg = (err or {}).get("error", "Unknown LLM error or empty response")
        err_lower = str(err_msg).lower()
        err_details = str((err or {}).get("reason", "") or (err or {}).get("details", "")).lower()
        is_unreachable = (
            "unreachable" in err_lower
            or "connection refused" in err_details
            or "name or service not known" in err_details
            or "timed out" in err_details
            or "timeout" in err_lower
            or "disconnected" in err_lower
            or "missing required llm environment" in err_lower
        )
        return ReviewerVerdict(
            passed=False,
            discrepancies=[f"LLM reviewer call failed: {err_msg}"],
            reasoning=f"Infrastructure error contacting reviewer: {err_msg}",
            raw_response=str(raw_content or ""),
            unreachable=is_unreachable,
        )

    passed, discrepancies, reasoning = _parse_reviewer_response(raw_content)
    return ReviewerVerdict(
        passed=passed,
        discrepancies=discrepancies,
        reasoning=reasoning,
        raw_response=raw_content,
    )
