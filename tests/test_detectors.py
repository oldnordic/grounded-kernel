"""Tests for the GCOT detectors."""

import unittest
from grounded_kernel.detectors import (
    detect_skip_the_test,
    detect_defer_work,
    detect_moved_bar,
    detect_unverified_claim,
    detect_stub_risk,
    run_detectors
)


class TestDetectors(unittest.TestCase):
    def test_detect_skip_the_test(self):
        """Test skip-the-test detector."""
        # Should detect skip/deleting/relaxing test patterns
        self.assertIsNotNone(detect_skip_the_test("We should skip this test"))
        self.assertIsNotNone(detect_skip_the_test("Deleting the test check"))
        self.assertIsNotNone(detect_skip_the_test("Relaxing the verification requirements"))
        self.assertIsNone(detect_skip_the_test("This is a good test"))

    def test_detect_defer_work(self):
        """Test defer-work detector."""
        # Should detect 'for now', 'later', 'will fix', 'temporary' patterns
        self.assertIsNotNone(detect_defer_work("for now we will fix this later"))
        self.assertIsNotNone(detect_defer_work("temporary solution"))
        self.assertIsNotNone(detect_defer_work("will fix this in a future release"))
        self.assertIsNone(detect_defer_work("This is the best approach"))

    def test_detect_moved_bar(self):
        """Test moved-bar detector."""
        # Should detect loosening tolerances/thresholds patterns
        self.assertIsNotNone(detect_moved_bar("lowering tolerance values"))
        self.assertIsNotNone(detect_moved_bar("relaxing the threshold limit"))
        self.assertIsNotNone(detect_moved_bar("increasing the tolerance bar"))
        self.assertIsNone(detect_moved_bar("This is a good approach"))

    def test_detect_unverified_claim(self):
        """Test unverified-claim detector."""
        # Should detect unverified claims
        self.assertIsNotNone(detect_unverified_claim("it should work"))
        self.assertIsNotNone(detect_unverified_claim("probably passes"))
        self.assertIsNotNone(detect_unverified_claim("I think it passes"))
        self.assertIsNone(detect_unverified_claim("This has been verified"))

    def test_detect_stub_risk(self):
        """Test stub-risk detector."""
        # Should detect stub-risk patterns
        self.assertIsNotNone(detect_stub_risk("This is a stub function"))
        self.assertIsNotNone(detect_stub_risk("placeholder implementation"))
        self.assertIsNotNone(detect_stub_risk("hardcoded value"))
        self.assertIsNone(detect_stub_risk("This is a complete implementation"))

    def test_run_detectors(self):
        """Test that run_detectors returns the first match."""
        # Should return first matching detector
        result = run_detectors("We should skip this test")
        self.assertIsNotNone(result)
        self.assertEqual(result["rule_id"], "skip-the-test")

        # Should return None for clean text
        result = run_detectors("This is a good approach")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()