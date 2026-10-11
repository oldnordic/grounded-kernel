"""Phase 1 (gkh_dsh_parity): HookBus waterfall + PluginScope + driver wiring."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from grounded_kernel.hooks import Block, HookBus, PluginScope, Proceed


class TestWaterfallOrder(unittest.TestCase):
    def test_listeners_run_in_registration_order_then_terminal(self):
        bus = HookBus()
        trace = []

        def make(name):
            def listener(payload, nxt):
                trace.append(f"{name}:pre")
                result = nxt(payload)
                trace.append(f"{name}:post")
                return result
            return listener

        bus.on("tools/execute", make("A"))
        bus.on("tools/execute", make("B"))

        def terminal(payload):
            trace.append("terminal")
            return "done"

        self.assertEqual(bus.waterfall("tools/execute", {}, terminal), "done")
        self.assertEqual(trace, ["A:pre", "B:pre", "terminal", "B:post", "A:post"])

    def test_payload_enrichment_flows_downstream(self):
        bus = HookBus()
        bus.on("e", lambda p, nxt: nxt({**p, "a": 1}))
        bus.on("e", lambda p, nxt: nxt({**p, "b": p["a"] + 1}))
        self.assertEqual(bus.waterfall("e", {}, lambda p: p), {"a": 1, "b": 2})

    def test_proceed_continues_with_original_or_enriched_payload(self):
        bus = HookBus()
        bus.on("e", lambda p, nxt: Proceed())
        bus.on("e", lambda p, nxt: Proceed({**p, "x": 1}))
        self.assertEqual(bus.waterfall("e", {"y": 2}, lambda p: p), {"y": 2, "x": 1})

    def test_no_listeners_calls_terminal_directly(self):
        self.assertEqual(HookBus().waterfall("e", 5, lambda p: p * 2), 10)

    def test_events_are_isolated(self):
        bus = HookBus()
        bus.on("other", lambda p, nxt: Block("nope"))
        self.assertEqual(bus.waterfall("e", 1, lambda p: p), 1)

    def test_next_cannot_be_called_twice(self):
        bus = HookBus()

        def twice(p, nxt):
            nxt(p)
            return nxt(p)

        bus.on("e", twice)
        with self.assertRaises(RuntimeError):
            bus.waterfall("e", 1, lambda p: p)


class TestShortCircuit(unittest.TestCase):
    def test_block_vetoes_and_skips_downstream_and_terminal(self):
        bus = HookBus()
        ran = []
        bus.on("e", lambda p, nxt: Block("protected file"))
        bus.on("e", lambda p, nxt: ran.append("B") or nxt(p))
        result = bus.waterfall("e", {}, lambda p: ran.append("terminal"))
        self.assertIsInstance(result, Block)
        self.assertEqual(result.reason, "protected file")
        self.assertEqual(ran, [])

    def test_block_from_downstream_listener_propagates_to_outer_observer(self):
        bus = HookBus()
        seen = []

        def outer(p, nxt):
            result = nxt(p)
            seen.append(result)
            return result

        bus.on("e", outer)
        bus.on("e", lambda p, nxt: Block("late veto"))
        result = bus.waterfall("e", {}, lambda p: "never")
        self.assertIsInstance(result, Block)
        self.assertIs(seen[0], result)


class TestExceptionBubbling(unittest.TestCase):
    def test_listener_exception_propagates_not_swallowed(self):
        bus = HookBus()
        bus.on("e", lambda p, nxt: (_ for _ in ()).throw(ValueError("boom")))
        with self.assertRaisesRegex(ValueError, "boom"):
            bus.waterfall("e", {}, lambda p: "ok")

    def test_terminal_exception_propagates_through_listeners(self):
        bus = HookBus()
        bus.on("e", lambda p, nxt: nxt(p))

        def terminal(p):
            raise KeyError("verb failed")

        with self.assertRaises(KeyError):
            bus.waterfall("e", {}, terminal)


class TestPluginScope(unittest.TestCase):
    def test_dispose_runs_disposers_in_lifo_order(self):
        order = []
        scope = PluginScope(HookBus())
        scope.add_disposer(lambda: order.append(1))
        scope.add_disposer(lambda: order.append(2))
        scope.add_disposer(lambda: order.append(3))
        scope.dispose()
        self.assertEqual(order, [3, 2, 1])

    def test_dispose_is_idempotent(self):
        order = []
        scope = PluginScope(HookBus())
        scope.add_disposer(lambda: order.append("x"))
        scope.dispose()
        scope.dispose()
        self.assertEqual(order, ["x"])

    def test_scope_on_unregisters_listener_on_dispose(self):
        bus = HookBus()
        scope = PluginScope(bus)
        scope.on("e", lambda p, nxt: Block("veto"))
        self.assertIsInstance(bus.waterfall("e", 1, lambda p: p), Block)
        scope.dispose()
        self.assertEqual(bus.waterfall("e", 1, lambda p: p), 1)

    def test_listener_unregistration_interleaves_with_disposers_lifo(self):
        order = []
        bus = HookBus()
        scope = PluginScope(bus)
        scope.add_disposer(lambda: order.append("first-registered"))
        scope.on("e", lambda p, nxt: nxt(p))
        scope.add_disposer(lambda: order.append(f"listeners={bus.listener_count('e')}"))
        scope.dispose()
        # Last disposer runs while listener still registered; listener removal comes after.
        self.assertEqual(order, ["listeners=1", "first-registered"])
        self.assertEqual(bus.listener_count("e"), 0)

    def test_failing_disposer_does_not_skip_remaining_and_error_surfaces(self):
        order = []
        scope = PluginScope(HookBus())
        scope.add_disposer(lambda: order.append("a"))

        def bad():
            raise RuntimeError("teardown failed")

        scope.add_disposer(bad)
        scope.add_disposer(lambda: order.append("c"))
        with self.assertRaises(ExceptionGroup) as ctx:
            scope.dispose()
        self.assertEqual(order, ["c", "a"])
        self.assertIsInstance(ctx.exception.exceptions[0], RuntimeError)

    def test_context_manager_disposes_on_exit(self):
        order = []
        with PluginScope(HookBus()) as scope:
            scope.add_disposer(lambda: order.append("d"))
        self.assertEqual(order, ["d"])

    def test_disposer_added_after_dispose_runs_immediately(self):
        order = []
        scope = PluginScope(HookBus())
        scope.dispose()
        scope.add_disposer(lambda: order.append("late"))
        self.assertEqual(order, ["late"])


class TestDriverToolExecutionRouting(unittest.TestCase):
    """Task 1.3: execute_tool_call is routed through waterfall('tools/execute')."""

    def _kernel(self, tmp):
        from grounded_kernel.kernel import Kernel
        return Kernel(project="gkh-rust", cwd=tmp, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)

    def test_kernel_exposes_hook_bus(self):
        with tempfile.TemporaryDirectory() as tmp:
            k = self._kernel(tmp)
            self.assertIsInstance(k.hook_bus, HookBus)

    def test_listener_observes_and_enriches_real_tool_call(self):
        from grounded_kernel.driver import execute_tool_call
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "probe.txt").write_text("hello\nworld\n")
            k = self._kernel(tmp)
            seen = []

            def spy(payload, nxt):
                seen.append((payload["verb"], dict(payload["args"])))
                return nxt(payload)

            k.hook_bus.on("tools/execute", spy)
            execute_tool_call(k, "read", {"path": "probe.txt"})
            self.assertEqual(seen, [("read", {"path": "probe.txt"})])

    def test_block_raises_tool_blocked_and_verb_never_runs(self):
        from grounded_kernel.driver import ToolBlocked, execute_tool_call
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp, "victim.txt")
            k = self._kernel(tmp)
            k.hook_bus.on("tools/execute", lambda p, nxt: Block("gate file"))
            with self.assertRaisesRegex(ToolBlocked, "gate file"):
                execute_tool_call(k, "write", {"path": "victim.txt", "content": "x"})
            self.assertFalse(target.exists())

    def test_no_hooks_behaviour_unchanged(self):
        from grounded_kernel.driver import execute_tool_call
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "probe.txt").write_text("hello\n")
            k = self._kernel(tmp)
            res = execute_tool_call(k, "read", {"path": "probe.txt"})
            self.assertTrue(hasattr(res, "payload"))


class TestRunAgentLoopRouting(unittest.TestCase):
    """Production entry point: run_agent_loop native tool calls hit the waterfall."""

    @classmethod
    def setUpClass(cls):
        from test_native_tool_calling import MockOpenAIHandler, MockOpenAIServer
        cls.server = MockOpenAIServer(("127.0.0.1", 0), MockOpenAIHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.requests_received = []
        self.server.response_mode = "tool_call"
        self.orig_env = os.environ.copy()
        os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{self.port}/v1"
        os.environ["GKH_LLM_API_KEY"] = "test-key"
        os.environ["GKH_LLM_MODEL"] = "test-model"
        os.environ["GKH_LLM_STREAM"] = "0"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)

    def test_blocked_native_tool_call_yields_tool_blocked_observation(self):
        from grounded_kernel.driver import run_agent_loop
        from grounded_kernel.kernel import connect
        with tempfile.TemporaryDirectory() as td:
            Path(td, "sample.py").write_text("print(1)\n")
            k = connect(cwd=td)
            seen = []

            def veto(payload, nxt):
                seen.append(payload["verb"])
                return Block("vetoed by test hook")

            k.hook_bus.on("tools/execute", veto)
            run_agent_loop(k=k, task_statement="Read sample.py", max_turns=2, tool_mode="native")
            self.assertIn("read", seen)
            tool_msgs = [
                m for req in self.server.requests_received
                for m in req.get("messages", []) if m.get("role") == "tool"
            ]
            self.assertTrue(tool_msgs, "no tool observation reached the model")
            payload = json.loads(tool_msgs[-1]["content"])
            self.assertEqual(payload["error"], "TOOL_BLOCKED")
            self.assertEqual(payload["reason"], "vetoed by test hook")


if __name__ == "__main__":
    unittest.main()
