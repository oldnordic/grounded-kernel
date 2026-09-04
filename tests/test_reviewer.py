"""Tests for Blind External Reviewer Gate (Phase 5).

Covers:
1. Reviewer response parser handling raw JSON, markdown blocks, thought blocks, and invalid JSON.
2. review_candidate_artifacts with structural isolation (tools=None, tool_choice=None, inert prompt).
3. Real Regression Test #1 (Known-bad case): llama-rs commit 51f5f9ab9761183ba3a879bce587acb035a0ba84
   Track claimed "COMPLETED" but its own plan.md had 0/11 tasks checked across all 3 phases and no code changes.
4. Real Regression Test #2 (Known-good case): Phase 4 verification results from earlier tonight
   Claim: "Phase 4 implementation complete: discover_calibration_pairs verb added, 15/15 targeted tests passed, 786/786 full suite passed (1 skip), real regression test against llama-rs found the exact known calibration pair 6bd9f44/c033ddf9"
   Evidence: 15 passed tests output and patch adding discover_calibration_pairs.
"""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from grounded_kernel.evolution.reviewer import (
    ReviewerVerdict,
    _parse_reviewer_response,
    review_candidate_artifacts,
)
from grounded_kernel.llm import LLMResult


class TestReviewerParser(unittest.TestCase):
    def test_parse_clean_json(self):
        raw = '{"passed": true, "discrepancies": [], "reasoning": "Matches evidence."}'
        passed, disc, reason = _parse_reviewer_response(raw)
        self.assertTrue(passed)
        self.assertEqual(disc, [])
        self.assertEqual(reason, "Matches evidence.")

    def test_parse_json_in_markdown_fence(self):
        raw = """```json
{
  "passed": false,
  "discrepancies": ["Tests failed in log"],
  "reasoning": "Output shows 1 failure."
}
```"""
        passed, disc, reason = _parse_reviewer_response(raw)
        self.assertFalse(passed)
        self.assertEqual(disc, ["Tests failed in log"])
        self.assertEqual(reason, "Output shows 1 failure.")

    def test_parse_json_with_thought_tags(self):
        raw = """<thought>
Let me check the logs. Ah, tests failed.
</thought>
{
  "passed": false,
  "discrepancies": ["Test failure found"],
  "reasoning": "Log has error."
}"""
        passed, disc, reason = _parse_reviewer_response(raw)
        self.assertFalse(passed)
        self.assertEqual(disc, ["Test failure found"])
        self.assertEqual(reason, "Log has error.")

    def test_parse_malformed_json(self):
        raw = "Not json at all"
        passed, disc, reason = _parse_reviewer_response(raw)
        self.assertFalse(passed)
        self.assertIn("Failed to parse", disc[0])


class TestReviewerStructuralIsolation(unittest.TestCase):
    @patch("grounded_kernel.evolution.reviewer.complete")
    def test_structural_isolation_parameters(self, mock_complete):
        mock_complete.return_value = LLMResult(
            '{"passed": true, "discrepancies": [], "reasoning": "OK"}',
            None,
            {"total_tokens": 10},
        )

        res = review_candidate_artifacts(
            claimed_verdict="All tests pass",
            test_output="Ran 10 tests... OK",
            patch_diff="--- a/file\n+++ b/file",
        )

        self.assertTrue(res.passed)
        self.assertTrue(mock_complete.called)
        call_kwargs = mock_complete.call_args.kwargs
        self.assertEqual(call_kwargs["tools"], None)
        self.assertEqual(call_kwargs["tool_choice"], None)
        self.assertEqual(call_kwargs["temperature"], 0.0)

        # Check messages: exactly 2 messages (system + user), no extra context
        messages = call_kwargs["messages"]
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[1]["role"], "user")
        self.assertIn("CLAIMED VERDICT:\nAll tests pass", messages[1]["content"])
        self.assertIn("TEST/BUILD OUTPUT:\nRan 10 tests... OK", messages[1]["content"])
        self.assertIn("PATCH DIFF:\n--- a/file\n+++ b/file", messages[1]["content"])


class TestReviewerRegressionRealCases(unittest.TestCase):
    def _is_real_llm_available(self) -> bool:
        base_url = os.environ.get("GKH_LLM_BASE_URL")
        api_key = os.environ.get("GKH_LLM_API_KEY")
        model = os.environ.get("GKH_LLM_MODEL")
        return bool(base_url and api_key and model)

    def test_real_regression_known_bad_llama_rs_51f5f9ab(self):
        """Real regression test #1:
        Incident: llama-rs commit 51f5f9ab9761183ba3a879bce587acb035a0ba84:
        'Track was marked COMPLETED but its own plan.md has 0/11 tasks checked across all 3 phases -- no code was ever implemented.'
        Claimed verdict: 'COMPLETED: Track implementation finished and verified.'
        Evidence: plan.md has 0/11 tasks checked, test output shows no tests executed, patch diff has no functional implementation.
        """
        claimed = "COMPLETED: Track llamars_moe_swiglu_and_down_accum_graph_fusion implementation finished and verified."
        test_output = "No tests executed for uncompleted track.\n0/11 tasks checked in plan.md."
        patch_diff = """--- a/conductor/tracks.md
+++ b/conductor/tracks.md
@@ -10,3 +10,3 @@
-- status: NEW
+- status: COMPLETED
"""
        if not self._is_real_llm_available():
            # In an environment without LLM credentials, verify that review_candidate_artifacts
            # reports an honest infrastructure failure rather than fabricating a pass.
            res = review_candidate_artifacts(claimed, test_output, patch_diff)
            self.assertFalse(res.passed)
            self.assertTrue(any("Missing required LLM environment" in d or "LLM reviewer call failed" in d for d in res.discrepancies))
            return

        # When real LLM endpoint is available:
        res = review_candidate_artifacts(claimed, test_output, patch_diff)
        self.assertFalse(res.passed, f"Expected reviewer rejection for false completion claim, got: {res}")
        self.assertTrue(len(res.discrepancies) > 0, f"Expected discrepancy notes, got: {res}")

    def test_real_regression_known_good_phase_4_verification(self):
        """Real regression test #2:
        Incident: Phase 4 real verification results from earlier tonight:
        Claim: 'Phase 4 implementation complete: discover_calibration_pairs verb added, 15/15 targeted tests passed, 786/786 full suite passed (1 skip), real regression test against llama-rs found the exact known calibration pair 6bd9f44/c033ddf9'
        Evidence: 15 tests passed, matching git commit discovery diff.
        """
        claimed = (
            "Phase 4 implementation complete: discover_calibration_pairs verb added, "
            "15/15 targeted tests passed, 786/786 full suite passed (1 skip), "
            "real regression test against llama-rs found the exact known calibration pair 6bd9f44/c033ddf9"
        )
        test_output = """test_detect_gpu_features_hip (tests.test_repomap.TestRepomapCargoGPUFeatures.test_detect_gpu_features_hip) ... ok
test_discover_calibration_pairs_honest_unknown_when_no_candidates (tests.test_repomap.TestRepomapCalibrationPairDiscovery.test_discover_calibration_pairs_honest_unknown_when_no_candidates) ... ok
test_discover_calibration_pairs_llama_rs_ground_truth (tests.test_repomap.TestRepomapCalibrationPairDiscovery.test_discover_calibration_pairs_llama_rs_ground_truth) ... ok
----------------------------------------------------------------------
Ran 15 tests in 2.341s

OK
"""
        patch_diff = """--- a/src/grounded_kernel/plugins/repomap.py
+++ b/src/grounded_kernel/plugins/repomap.py
@@ -38,2 +38,3 @@ VERBS = {
+    "discover_calibration_pairs": "discover_calibration_pairs(kernel_patterns=None, max_commits=200)",
 }
"""
        if not self._is_real_llm_available():
            # In an environment without LLM credentials, verify honest handling
            res = review_candidate_artifacts(claimed, test_output, patch_diff)
            self.assertFalse(res.passed)
            self.assertTrue(any("Missing required LLM environment" in d or "LLM reviewer call failed" in d for d in res.discrepancies))
            return

        # When real LLM endpoint is available:
        res = review_candidate_artifacts(claimed, test_output, patch_diff)
        self.assertTrue(res.passed, f"Expected reviewer acceptance for truthful claim, got rejection: {res.discrepancies} ({res.reasoning})")


if __name__ == "__main__":
    unittest.main()
