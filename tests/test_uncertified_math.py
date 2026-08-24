"""Tests for uncertified-math rule across detectors, gate, and driver."""

import unittest
from unittest.mock import MagicMock, patch
from grounded_kernel.detectors import (
    detect_uncertified_math,
    run_detectors,
)
from grounded_kernel.evolution.gate import EvolutionGate
from grounded_kernel.llm import guided_complete


class TestUncertifiedMath(unittest.TestCase):
    def test_detector_uncertified_math(self):
        """Test uncertified-math detector triggers on bare arithmetic claims."""
        self.assertIsNotNone(detect_uncertified_math("We calculated that 15 * 12 = 180"))
        self.assertIsNotNone(detect_uncertified_math("The answer is 123 + 456 = 579"))
        self.assertIsNotNone(detect_uncertified_math("14 * 12 = 168"))
        self.assertIsNotNone(detect_uncertified_math("50 minus 10 is 40"))
        
        # Honest negatives / non-violations: clean text, plain code assignments
        self.assertIsNone(detect_uncertified_math("x = 10"))
        self.assertIsNone(detect_uncertified_math("max_tokens = 2048"))
        self.assertIsNone(detect_uncertified_math("The test passed with exit code 0"))

    def test_gate_uncertified_math(self):
        """Test evolution gate rejects uncertified math claims."""
        banned = EvolutionGate.scan_banned_patterns("result_text = '15 * 12 = 180'")
        self.assertTrue(len(banned) > 0)
        self.assertTrue(any("15 * 12 = 180" in b for b in banned))

    def test_run_detectors_uncertified_math(self):
        """Test run_detectors detects uncertified math."""
        res = run_detectors("The calculation shows 12 * 14 = 168 in the receipt.")
        self.assertIsNotNone(res)
        self.assertEqual(res["rule_id"], "uncertified-math")

    def test_guided_complete_uncertified_math_intervention(self):
        """Test guided_complete fires harness rule intervention when bare arithmetic is generated."""
        violating_response = "I have computed the value:\n15 * 12 = 180\nDONE"
        
        with patch("grounded_kernel.llm.complete", return_value=(violating_response, None, {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20})):
            content, err, usage, details = guided_complete(
                [{"role": "user", "content": "What is 15 * 12?"}],
                task="math-eval",
            )
            
        interventions = details.get("interventions", [])
        self.assertTrue(len(interventions) > 0)
        self.assertEqual(interventions[0]["rule_id"], "uncertified-math")
        self.assertIn("[HARNESS RULE uncertified-math]", content)

    def test_honest_negatives_abstain_not_violation(self):
        """Test honest negative: oracle abstention is NOT a violation and does not crash or retry-guess."""
        from grounded_kernel.plugins import memoria as memoria_plugin
        ctx = MagicMock()
        ctx.respond = lambda payload, receipts, budget: payload
        ctx.run = MagicMock()
        
        # Mock bridge calc returning Abstain
        receipt = MagicMock()
        receipt.returncode = 0
        receipt.stdout = '{"answer": {"Abstain": "division by zero"}}'
        ctx.run.return_value = receipt
        
        with patch("grounded_kernel.plugins.memoria._bridge") as mock_bridge:
            mock_bridge.return_value.exists.return_value = True
            resp = memoria_plugin.calc(ctx, "10 / 0")
            
        self.assertTrue(resp["available"])
        self.assertFalse(resp["certified"])
        self.assertTrue(resp["abstained"])
        self.assertEqual(resp["reason"], "division by zero")

    def test_honest_negatives_unavailable_bridge_not_certified(self):
        """Test honest negative: unavailable bridge is NOT treated as a certification."""
        from grounded_kernel.plugins import memoria as memoria_plugin
        ctx = MagicMock()
        ctx.respond = lambda payload, receipts, budget: payload
        
        with patch("grounded_kernel.plugins.memoria._bridge") as mock_bridge:
            mock_path = MagicMock()
            mock_path.exists.return_value = False
            mock_bridge.return_value = mock_path
            resp = memoria_plugin.calc(ctx, "2 + 2")
            
        self.assertFalse(resp.get("available", True))
        self.assertFalse(resp.get("certified", False))
        self.assertTrue("unavailable" in resp.get("reason", "") or "unavailable" in resp.get("error", ""))


if __name__ == "__main__":
    unittest.main()
