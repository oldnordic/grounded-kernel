"""Fail-first tests for adaptive turn budget escalation (turn-starvation rescue).

A generation that ends unresolved, produced NO diff, and exhausted its full
turn budget starved — the budget itself was the blocker. The supervisor must
escalate (2x, capped) the next generation's budget. Success, partial work
(any diff), or unused budget must NOT escalate: the budget is a ceiling,
not a quota, and early DONE exits cost nothing.
"""
import unittest

from grounded_kernel.evolution.supervisor import TURN_ESCALATION_CAP, next_turn_budget


class TestNextTurnBudget(unittest.TestCase):
    def test_starvation_escalates_doubling(self):
        new_budget, escalated = next_turn_budget(
            resolved=False, had_diff=False, turns_used=4, current=4
        )
        self.assertTrue(escalated)
        self.assertEqual(new_budget, 8)

    def test_starvation_escalation_respects_cap(self):
        new_budget, escalated = next_turn_budget(
            resolved=False, had_diff=False, turns_used=32, current=32
        )
        self.assertTrue(escalated)
        self.assertEqual(new_budget, TURN_ESCALATION_CAP)

    def test_at_cap_no_escalation(self):
        new_budget, escalated = next_turn_budget(
            resolved=False, had_diff=False, turns_used=TURN_ESCALATION_CAP, current=TURN_ESCALATION_CAP
        )
        self.assertFalse(escalated)
        self.assertEqual(new_budget, TURN_ESCALATION_CAP)

    def test_resolved_generation_never_escalates(self):
        new_budget, escalated = next_turn_budget(
            resolved=True, had_diff=False, turns_used=4, current=4
        )
        self.assertFalse(escalated)
        self.assertEqual(new_budget, 4)

    def test_diff_produced_is_not_starvation(self):
        # A failed generation that still produced a diff is real work, not starvation
        new_budget, escalated = next_turn_budget(
            resolved=False, had_diff=True, turns_used=4, current=4
        )
        self.assertFalse(escalated)
        self.assertEqual(new_budget, 4)

    def test_unused_budget_is_not_starvation(self):
        # Finished early without a diff (gave up on turn 2 of 4): budget was not the blocker
        new_budget, escalated = next_turn_budget(
            resolved=False, had_diff=False, turns_used=2, current=4
        )
        self.assertFalse(escalated)
        self.assertEqual(new_budget, 4)


if __name__ == "__main__":
    unittest.main()
