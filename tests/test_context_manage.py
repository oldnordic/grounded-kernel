"""Tests for context management plugin verb (plugins/context_manage.py).

Post-W2 (2026-09-02, orphan wiring per docs/research/2026-09-01-pi-compaction-vs-gkh-context-pager.md
section 6): the plugin answers from the kernel's live episode session registry
(kernel._context_sessions, populated by run_agent_loop) instead of the removed
_SESSION_SEGMENTS demo map. Verifies:
1. Demo data is gone: inspecting a non-live session is an honest unavailability.
2. Live-session inspect returns the real pager structure and real sizes.
3. context_manage actions with no real pager mechanism (pin/unpin/demote on
   pager-managed segments, per-segment budget changes) are honest refusals,
   never simulated success.
4. The summarize-request backend seam still returns honest unavailability
   without a configured backend.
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


def _register_live_session(k, session: str = "live-session"):
    """Register a real pager-backed session view, the way run_agent_loop does."""
    from grounded_kernel.driver import ContextPager, PagerSessionView

    pager = ContextPager(k)
    messages = [
        {"role": "system", "content": "s" * 400},
        {"role": "user", "content": "t" * 200},
        {"role": "assistant", "content": "a" * 40},
        {"role": "user", "content": "o" * 80},
    ]
    view = PagerSessionView(session_id=session, pager=pager, messages=messages, kernel=k)
    k._context_sessions[session] = view
    return view


@needs_magellan_db
class TestContextManagePlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd=MAGELLAN_REPO)

    def tearDown(self):
        self.k._context_sessions.clear()

    def test_plugin_listed(self):
        listing = self.k.plugins.listing()
        self.assertIn("context_manage", listing)

    def test_demo_session_store_is_gone(self):
        # The hardcoded "session-1" demo map was removed: inspecting it must be
        # an honest unavailability, not demo segments.
        handle = self.k.plugins.context_manage
        r = handle.context_inspect(session="session-1")
        self.assertFalse(r["available"], r.payload)
        self.assertIn("session", r.payload)
        self.assertIn("reason", r.payload)
        self.assertIn("session-1", r["reason"])

    def test_live_session_inspect_returns_real_sizes(self):
        handle = self.k.plugins.context_manage
        view = _register_live_session(self.k)
        r = handle.context_inspect(session="live-session")
        self.assertTrue(r["available"], r.payload)
        self.assertEqual(r["session"], "live-session")
        segs = {s["segment_id"]: s for s in r["segments"]}
        self.assertIn("system_prompt", segs)
        self.assertIn("task_statement", segs)
        self.assertIn("verbatim_tail", segs)
        # Real sizes from the pager's own estimator (chars // 4)
        self.assertEqual(segs["system_prompt"]["size_tokens"], 100)
        self.assertEqual(segs["task_statement"]["size_tokens"], 50)
        self.assertEqual(segs["verbatim_tail"]["size_tokens"], 30)
        self.assertTrue(segs["system_prompt"]["pinned"])
        self.assertTrue(segs["task_statement"]["pinned"])
        self.assertEqual(r["total_tokens"], 180)
        self.assertEqual(r["max_prompt_tokens"], view.pager.max_prompt_tokens)
        self.assertEqual(r["cold_store_nodes"], 0)

    def test_pin_already_pinned_segment_is_honest_refusal(self):
        handle = self.k.plugins.context_manage
        _register_live_session(self.k)
        r = handle.context_manage(action="pin", target="system_prompt", session="live-session")
        self.assertFalse(r["available"], r.payload)
        self.assertIn("reason", r.payload)
        self.assertIn("pinned by construction", r["reason"])

    def test_pin_unsupported_segment_is_honest_refusal(self):
        handle = self.k.plugins.context_manage
        _register_live_session(self.k)
        r = handle.context_manage(action="pin", target="verbatim_tail", session="live-session")
        self.assertFalse(r["available"], r.payload)
        self.assertIn("no mechanism", r["reason"])

    def test_unpin_and_demote_are_honest_refusals(self):
        handle = self.k.plugins.context_manage
        _register_live_session(self.k)
        r_unpin = handle.context_manage(action="unpin", target="system_prompt", session="live-session")
        self.assertFalse(r_unpin["available"], r_unpin.payload)
        self.assertIn("no mechanism", r_unpin["reason"])

        r_demote = handle.context_manage(action="demote", target="verbatim_tail", session="live-session")
        self.assertFalse(r_demote["available"], r_demote.payload)
        self.assertIn("no", r_demote["reason"].lower())

    def test_compacted_cards_segment_reports_real_compaction_state(self):
        handle = self.k.plugins.context_manage
        view = _register_live_session(self.k)
        # Real pager state, recorded the same way ContextPager.page_messages does it.
        view.pager.compaction_events.append(
            {"type": "compaction", "turns_moved": 3, "cold_store_refs": ["turn_1", "turn_2", "turn_3"]}
        )
        r = handle.context_inspect(session="live-session")
        segs = {s["segment_id"]: s for s in r["segments"]}
        self.assertIn("compacted_turns", segs)
        self.assertEqual(segs["compacted_turns"]["tier"], "cold")
        self.assertIn("3", segs["compacted_turns"]["summary"])
        # And pinning it is an honest refusal: the pager has no such mechanism.
        r_pin = handle.context_manage(action="pin", target="compacted_turns", session="live-session")
        self.assertFalse(r_pin["available"], r_pin.payload)
        self.assertIn("no mechanism", r_pin["reason"])

    def test_budget_policy_on_live_session(self):
        handle = self.k.plugins.context_manage
        view = _register_live_session(self.k)
        # Widening beyond the real cap is still a policy violation.
        r_widen = handle.context_manage(
            action="pin", target="verbatim_tail", session="live-session",
            new_budget=view.pager.max_prompt_tokens + 1,
        )
        self.assertTrue(r_widen["available"], r_widen.payload)
        self.assertFalse(r_widen["allowed"])
        self.assertIn("policy_refusal", r_widen.payload)
        # Narrowing is NOT silently applied either: per-segment caps do not
        # exist in ContextPager, so this is an honest unavailability.
        r_narrow = handle.context_manage(
            action="pin", target="verbatim_tail", session="live-session", new_budget=10
        )
        self.assertFalse(r_narrow["available"], r_narrow.payload)
        self.assertIn("reason", r_narrow.payload)

    def test_manage_on_non_live_session_is_refused(self):
        handle = self.k.plugins.context_manage
        r = handle.context_manage(action="pin", target="system_prompt", session="session-1")
        self.assertFalse(r["allowed"], r.payload)
        self.assertIn("policy_refusal", r.payload)
        self.assertIn("session-1", r["policy_refusal"])

    def test_cross_session_targeting_is_refused(self):
        handle = self.k.plugins.context_manage
        view_a = _register_live_session(self.k, session="live-a")
        view_a.pager.compaction_events.append(
            {"type": "compaction", "turns_moved": 1, "cold_store_refs": ["turn_1"]}
        )
        _register_live_session(self.k, session="live-b")
        # compacted_turns exists only in live-a; touching it from live-b is
        # cross-session and must be refused as policy, not executed.
        r = handle.context_manage(action="pin", target="compacted_turns", session="live-b")
        self.assertTrue(r["available"], r.payload)
        self.assertFalse(r["allowed"])
        self.assertIn("policy_refusal", r.payload)
        self.assertIn("live-a", r["policy_refusal"])

    def test_backend_adapter_unavailability_for_summarize(self):
        handle = self.k.plugins.context_manage
        _register_live_session(self.k)
        r_sum = handle.context_manage(
            action="summarize-request", target="verbatim_tail", session="live-session"
        )
        self.assertFalse(r_sum["available"], r_sum.payload)
        self.assertIn("backend unavailable", r_sum["reason"].lower())

        r_mal = handle.context_manage(
            action="invalid_action", target="verbatim_tail", session="live-session"
        )
        self.assertTrue(r_mal["available"])
        self.assertFalse(r_mal["allowed"])
        self.assertIn("unknown action", r_mal["policy_refusal"].lower())


if __name__ == "__main__":
    unittest.main()
