"""Regression test for the native bridge event emission bug (phase1b run 2:
every native tool call died with 'PostExecuteEvent.__init__() got an
unexpected keyword argument turn' — the mock suite never exercised the real
event class against the bridge's emission call)."""
import os
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.driver import execute_tool_call
from grounded_kernel.events import EventBus, PostExecuteEvent
from grounded_kernel.kernel import Kernel


class TestNativeBridgeEventEmission(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        Path(self.tmp, "probe.txt").write_text("hello\n", encoding="utf-8")

    def test_execute_tool_call_result_emits_real_post_execute_event(self):
        k = Kernel(project="gkh-rust", cwd=self.tmp, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)
        bus = EventBus()
        captured = []
        bus.subscribe(PostExecuteEvent, lambda ev: captured.append(ev))
        res = execute_tool_call(k, "read", {"path": "probe.txt"})
        # The exact emission the native bridge performs must not raise
        bus.emit(PostExecuteEvent(tool_name="read", response=res))
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].tool_name, "read")
        self.assertIs(captured[0].response, res)


if __name__ == "__main__":
    unittest.main()
