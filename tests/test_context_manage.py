"""Tests for context management plugin verb (plugins/context_manage.py).

Verifies fail-first behaviors before implementation:
1. k.context_inspect(session) returns typed, token-budgeted payload describing context segments with provenance receipts.
2. k.context_manage(action, target, session, ...) enforces per-session policy: narrowing (pin/unpin/demote/summarize-request) allowed, budget widening/cap raising/cross-session refused & receipted as refused.
3. Backend adapter seam returns honest unavailability payload when backend missing/unconfigured (no fake success, no-op backend banned).
4. Summarize-request is explicitly a REQUEST (recorded, policy-checked, executed only when summarizer backend exists, else honest unavailability).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from grounded_kernel import connect

MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")
MAGELLAN_REPO = "/home/feanor/Projects/magellan"

needs_magellan_db = unittest.skipUnless(
    MAGELLAN_DB.exists(), f"unified magellan DB missing at {MAGELLAN_DB}"
)


@needs_magellan_db
class TestContextManagePlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def test_plugin_listed(self):
        listing = self.k.plugins.listing()
        self.assertIn("context_manage", listing)

    def test_context_inspect(self):
        handle = self.k.plugins.context_manage
        r = handle.context_inspect(session="session-1")
        self.assertTrue(r["available"], r.payload)
        self.assertEqual(r.verb, "context_manage.context_inspect")
        self.assertEqual(r["session"], "session-1")
        self.assertIn("segments", r.payload)
        self.assertIsInstance(r["segments"], list)

    def test_policy_pinning_allows_narrowing(self):
        handle = self.k.plugins.context_manage
        r = handle.context_manage(action="pin", target="seg-1", session="session-1")
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["allowed"])
        self.assertEqual(r["action"], "pin")
        self.assertEqual(r["target"], "seg-1")
        self.assertIn("before_state", r.payload)
        self.assertIn("after_state", r.payload)

    def test_policy_refuses_widening_and_cross_session(self):
        handle = self.k.plugins.context_manage
        # Attempting to raise max budget / widen budget
        r_widen = handle.context_manage(
            action="widen_budget", target="seg-1", session="session-1", new_budget=99999
        )
        self.assertTrue(r_widen["available"], r_widen.payload)
        self.assertFalse(r_widen["allowed"])
        self.assertIn("policy_refusal", r_widen.payload)

        # Attempting to touch segment belonging to another session
        r_cross = handle.context_manage(
            action="pin", target="seg-other-session", session="session-1"
        )
        self.assertTrue(r_cross["available"], r_cross.payload)
        self.assertFalse(r_cross["allowed"])
        self.assertIn("policy_refusal", r_cross.payload)

    def test_narrowing_budget_is_applied_not_silent(self):
        handle = self.k.plugins.context_manage
        r = handle.context_manage(
            action="pin", target="seg-2", session="session-1", new_budget=1500
        )
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["allowed"], r.payload)
        self.assertEqual(r["after_state"]["budget_cap"], 1500, r.payload)
        self.assertEqual(r["before_state"]["budget_cap"], 2000, r.payload)

    def test_demote_at_coldest_tier_refuses_not_promotes(self):
        handle = self.k.plugins.context_manage
        # seg-1 starts hot: hot -> warm -> cold, third demote must refuse
        for expected in ("warm", "cold"):
            r = handle.context_manage(action="demote", target="seg-1", session="session-1")
            self.assertTrue(r["allowed"], r.payload)
            self.assertEqual(r["after_state"]["tier"], expected, r.payload)
        r = handle.context_manage(action="demote", target="seg-1", session="session-1")
        self.assertFalse(r["allowed"], r.payload)
        self.assertIn("policy_refusal", r.payload)
        # and the segment must still be cold afterwards
        insp = handle.context_inspect(session="session-1")
        tiers = {s["segment_id"]: s["tier"] for s in insp["segments"]}
        self.assertEqual(tiers["seg-1"], "cold")

    def test_backend_adapter_unavailability_for_kv_and_summarize(self):
        handle = self.k.plugins.context_manage
        # summarize-request with no summarizer backend configured
        r_sum = handle.context_manage(
            action="summarize-request", target="seg-1", session="session-1"
        )
        self.assertFalse(r_sum["available"], r_sum.payload)
        self.assertIn("backend unavailable", r_sum["reason"].lower())

        # Unknown action or malformed target
        r_mal = handle.context_manage(
            action="invalid_action", target="seg-1", session="session-1"
        )
        self.assertTrue(r_mal["available"])
        self.assertFalse(r_mal["allowed"])
        self.assertIn("unknown action", r_mal["policy_refusal"].lower())


if __name__ == "__main__":
    unittest.main()
