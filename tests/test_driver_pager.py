"""Tests for ContextPager in driver.py (Microcompaction, Topological Carding, Token Budgeting)."""

import json
import unittest
from pathlib import Path
from grounded_kernel.driver import ContextPager
from grounded_kernel.kernel import connect

MAGELLAN_DB = Path("/home/feanor/.magellan/magellan/magellan.db")
needs_magellan_db = unittest.skipUnless(
    MAGELLAN_DB.exists(), f"unified magellan DB missing at {MAGELLAN_DB}"
)


@needs_magellan_db
class TestDriverContextPager(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = connect("magellan", cwd="/home/feanor/Projects/magellan")

    def test_microcompact_strips_old_thinking_blocks(self):
        pager = ContextPager(self.k, max_prompt_tokens=2048)

        messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Turn 1 request"},
            {
                "role": "assistant",
                "content": "<thought>I am thinking about step 1 in detail...</thought>```python\nk.investigate(\"run_watcher\")\n```",
            },
            {"role": "user", "content": "Execution result 1: definition found."},
            {
                "role": "assistant",
                "content": "<thought>Recent thinking for turn 2...</thought>```python\nk.impact(\"run_watcher\")\n```",
            },
        ]

        # Page messages at Turn 2
        paged = pager.page_messages(messages, current_turn=2)

        # Older assistant message (turn 1) must have <thought> stripped
        self.assertNotIn("I am thinking about step 1 in detail", paged[2]["content"])
        self.assertIn("k.investigate(\"run_watcher\")", paged[2]["content"])

        # Most recent assistant message (turn 2) keeps its context
        self.assertIn("Recent thinking for turn 2", paged[4]["content"])

    def test_topological_truncation_under_token_pressure(self):
        pager = ContextPager(self.k, max_prompt_tokens=500)

        large_tool_output = "PASSED test_unit_step\n" * 200  # heavy text

        messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Fix the bug"},
            {"role": "assistant", "content": "```python\nk.verify()\n```"},
            {"role": "user", "content": f"Execution result:\n{large_tool_output}"},
        ]

        paged = pager.page_messages(messages, current_turn=1)

        # Under tight budget (500 tokens), huge tool output is compacted into L0 card with elision marker
        total_chars = sum(len(m["content"]) for m in paged)
        self.assertLess(total_chars, 2500)
        self.assertIn("elided", paged[3]["content"].lower())

    def test_page_messages_preserves_k_read_content_across_compaction(self):
        pager = ContextPager(self.k, max_prompt_tokens=4096)
        read_payload = {
            "path": "sympy/matrices/dense.py",
            "found": True,
            "start_line": 100,
            "end_line": 120,
            "total_lines": 500,
            "content": "100: def _eval_is_zero(self):\n101:     return self._mat == 0",
        }
        messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Fix the bug in sympy"},
            # Turn 1:
            {"role": "assistant", "content": "```python\nk.read('sympy/matrices/dense.py', 100, 120)\n```"},
            {"role": "user", "content": json.dumps(read_payload)},
            # Turn 2:
            {"role": "assistant", "content": "```python\nk.search('def _eval_is_zero')\n```"},
            {"role": "user", "content": json.dumps({"pattern": "def _eval_is_zero", "match_count": 1})},
            # Turn 3:
            {"role": "assistant", "content": "Let me examine what I read earlier."},
            {"role": "user", "content": "Observation from turn 3"},
        ]
        paged = pager.page_messages(messages, current_turn=3)
        compacted_card = paged[2]["content"]
        self.assertIn("sympy/matrices/dense.py", compacted_card)
        self.assertIn("def _eval_is_zero(self)", compacted_card)
        self.assertIn("return self._mat == 0", compacted_card)


if __name__ == "__main__":
    unittest.main()
