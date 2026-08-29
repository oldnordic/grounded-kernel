import os
import shutil
import tempfile
import unittest
from pathlib import Path

from grounded_kernel.events import EventBus, PreStepEvent, PreExecuteEvent, PostExecuteEvent
from grounded_kernel.kernel import Kernel
from grounded_kernel.plugins import PluginManager


class TestDshSteals(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="gkh_dsh_test_"))
        self.db_path = self.temp_dir / "test.db"
        self.db_path.touch()
        # Deliberately NOT created: a present atheneum DB file makes
        # register_plugin_code invoke the real atheneum CLI for persistence,
        # which is absent on CI runners. These tests verify plugin
        # registration/unregistration/checkpoint unwind, not persistence.
        self.ath_db = self.temp_dir / "atheneum.db"
        self.k = Kernel(
            db=self.db_path,
            project="test_proj",
            cwd=str(self.temp_dir),
            atheneum_db=self.ath_db,
            timeout=5,
            gate_timeout=5,
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_plugin_unregistration_and_checkpoint_unwind(self):
        pm = self.k.plugin_manager
        cp0 = pm.checkpoint()

        plugin_code = '''"""Test plugin"""
VERBS = {"test_tool": "test_tool() -> return True"}
def manifest():
    return {"name": "sample_plugin", "purpose": "sample"}
def test_tool(ctx, budget=400):
    return ctx.respond("sample_plugin.test_tool", {"ok": True})
'''
        res = self.k.register_plugin_code("sample_plugin", plugin_code, purpose="sample")
        self.assertTrue(res.payload.get("registered"))
        self.assertIn("sample_plugin", pm._dynamic_registry)

        # Unregister single plugin
        ok = pm.unregister_plugin("sample_plugin")
        self.assertTrue(ok)
        self.assertNotIn("sample_plugin", pm._dynamic_registry)

        # Register again and test checkpoint unwind
        self.k.register_plugin_code("sample_plugin_2", plugin_code, purpose="sample 2")
        self.assertIn("sample_plugin_2", pm._dynamic_registry)
        
        unwound = pm.rollback_to_checkpoint(cp0)
        self.assertIn("sample_plugin_2", unwound)
        self.assertNotIn("sample_plugin_2", pm._dynamic_registry)

    def test_event_bus_lifecycle(self):
        bus = EventBus()
        events_captured = []

        def on_pre_step(ev: PreStepEvent):
            events_captured.append(f"pre_step:{ev.turn}")

        def on_pre_exec(ev: PreExecuteEvent):
            events_captured.append(f"pre_exec:{ev.tool_name}")

        bus.subscribe(PreStepEvent, on_pre_step)
        bus.subscribe(PreExecuteEvent, on_pre_exec)

        bus.emit(PreStepEvent(turn=1, max_turns=4, state={}))
        bus.emit(PreExecuteEvent(tool_name="read", args={"path": "foo.py"}, target_file=None))

        self.assertEqual(events_captured, ["pre_step:1", "pre_exec:read"])

    def test_kernel_inspect_tree(self):
        resp = self.k.inspect_tree()
        self.assertIn("llm_endpoint", resp.payload)
        self.assertIn("plugins", resp.payload)
        self.assertIn("verbs", resp.payload)
        self.assertIn("git_head", resp.payload)


if __name__ == "__main__":
    unittest.main()
