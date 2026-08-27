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

    def test_full_fidelity_under_budget_keeps_all_thinking_blocks(self):
        """Renamed/corrected 2026-08-27: this used to assert older reasoning "must"
        be stripped even when the fixture is ~50 tokens against a 2048 budget - the
        exact anti-pattern OpenAI's own ARC-AGI-3 writeup credits for a 13.3%->38.3%
        score jump when fixed (retaining reasoning across turns instead of discarding
        it). Below budget there is no reason to compact anything; stripping unconditionally
        just forces the model to re-derive its own prior conclusions every turn."""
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

        # Below budget: reasoning from every turn survives, including older turns.
        self.assertIn("I am thinking about step 1 in detail", paged[2]["content"])
        self.assertIn("k.investigate(\"run_watcher\")", paged[2]["content"])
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
        pager = ContextPager(self.k, max_prompt_tokens=100)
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

    def test_page_messages_preserves_bounded_exec_output_across_compaction(self):
        pager = ContextPager(self.k, max_prompt_tokens=100)
        exec_payload_short = {
            "command": "python repro.py",
            "returncode": 1,
            "stdout": "AssertionError: Sum(x, (x, 1, n)) failed\n  File repro.py, line 10",
            "stderr": "",
        }
        long_stdout = "START_EXEC_" + ("A" * 300) + ("B" * 300) + "_END_EXEC"
        exec_payload_long = {
            "command": "pytest tests/test_sum.py",
            "returncode": 1,
            "stdout": long_stdout,
            "stderr": "",
        }
        messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Fix the bug"},
            # Turn 1:
            {"role": "assistant", "content": "```python\nk.exec('python repro.py')\n```"},
            {"role": "user", "content": json.dumps(exec_payload_short)},
            # Turn 2:
            {"role": "assistant", "content": "```python\nk.exec('pytest tests/test_sum.py')\n```"},
            {"role": "user", "content": json.dumps(exec_payload_long)},
            # Turn 3:
            {"role": "assistant", "content": "```python\nk.search('Sum')\n```"},
            {"role": "user", "content": json.dumps({"pattern": "Sum", "match_count": 5})},
            # Turn 4:
            {"role": "assistant", "content": "Let's inspect the results."},
            {"role": "user", "content": "Observation from turn 4"},
        ]
        paged = pager.page_messages(messages, current_turn=4)
        compacted_card = paged[2]["content"]

        # Short exec output should be preserved with Output: line
        self.assertIn("python repro.py -> exit 1", compacted_card)
        self.assertIn("Output: AssertionError: Sum(x, (x, 1, n)) failed", compacted_card)

        # Long exec output (>500 chars) should be bounded: first 250 + " ... " + last 250
        self.assertIn("pytest tests/test_sum.py -> exit 1", compacted_card)
        self.assertIn("START_EXEC_", compacted_card)
        self.assertIn(" ... ", compacted_card)
        self.assertIn("_END_EXEC", compacted_card)
        self.assertNotIn("A" * 300, compacted_card)

    def test_exec_output_snippet_counts_toward_budget(self):
        pager = ContextPager(self.k, max_prompt_tokens=200)
        # 10 exec observations with 400-char outputs
        messages = [{"role": "system", "content": "System prompt"}, {"role": "user", "content": "Start"}]
        for i in range(10):
            messages.append({"role": "assistant", "content": f"```python\nk.exec('cmd_{i}')\n```"})
            messages.append({
                "role": "user",
                "content": json.dumps({
                    "command": f"cmd_{i}",
                    "returncode": 0,
                    "stdout": f"OUTPUT_LINE_{i}_" + ("X" * 350),
                }),
            })
        messages.append({"role": "assistant", "content": "Checking status"})
        messages.append({"role": "user", "content": "Final observation"})

        paged = pager.page_messages(messages, current_turn=11)
        compacted_card = paged[2]["content"]
        # Compacted card must exist and preserve observations
        self.assertIn("[COMPACTED PREVIOUS TURNS CONTEXT GRAPH]", compacted_card)
        self.assertIn("cmd_0 -> exit 0", compacted_card)
        self.assertIn("Output: OUTPUT_LINE_0_", compacted_card)


if __name__ == "__main__":
    unittest.main()

