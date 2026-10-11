"""Phase 2 (gkh_dsh_parity): RepeatToolGuard, TimeoutPolicyGuard, GateTouchGuard."""

import http.server
import json
import os
import signal
import tempfile
import threading
import time
import unittest
from pathlib import Path

from grounded_kernel.driver import _RecordingKernelProxy, execute_tool_call, is_test_or_gate_path
from grounded_kernel.guards import (
    GateTouchGuard,
    RepeatToolGuard,
    TimeoutPolicyGuard,
    ToolTimeout,
)
from grounded_kernel.hooks import Block, HookBus, PluginScope


def _call(bus, verb, args, terminal=None):
    return bus.waterfall(
        "tools/execute",
        {"verb": verb, "args": args},
        terminal or (lambda p: ("ran", p["verb"])),
    )


class TestRepeatToolGuard(unittest.TestCase):
    def _bus(self, **kwargs):
        bus = HookBus()
        scope = PluginScope(bus)
        guard = RepeatToolGuard(**kwargs)
        guard.install(scope)
        return bus, scope, guard

    def test_blocks_at_threshold_of_consecutive_identical_calls(self):
        bus, _, _ = self._bus(block_after=3)
        args = {"path": "a.py"}
        self.assertEqual(_call(bus, "read", args), ("ran", "read"))
        self.assertEqual(_call(bus, "read", args), ("ran", "read"))
        third = _call(bus, "read", args)
        self.assertIsInstance(third, Block)
        self.assertIn("read", third.reason)
        self.assertIn("3", third.reason)

    def test_interleaved_calls_never_block(self):
        bus, _, _ = self._bus(block_after=2)
        for _ in range(5):
            self.assertEqual(_call(bus, "read", {"path": "a"}), ("ran", "read"))
            self.assertEqual(_call(bus, "read", {"path": "b"}), ("ran", "read"))

    def test_arg_key_order_is_canonical(self):
        bus, _, _ = self._bus(block_after=2)
        _call(bus, "search", {"q": "x", "path": "p"})
        self.assertIsInstance(_call(bus, "search", {"path": "p", "q": "x"}), Block)

    def test_blocked_call_never_reaches_terminal(self):
        bus, _, _ = self._bus(block_after=2)
        ran = []
        for _ in range(4):
            _call(bus, "read", {"path": "a"}, lambda p: ran.append(1))
        self.assertEqual(len(ran), 1)

    def test_hard_abort_flag_set_at_abort_threshold(self):
        bus, _, guard = self._bus(block_after=2, abort_after=4)
        for _ in range(3):
            _call(bus, "read", {"path": "a"})
        self.assertIsNone(guard.abort_reason)
        result = _call(bus, "read", {"path": "a"})
        self.assertIsInstance(result, Block)
        self.assertIsNotNone(guard.abort_reason)
        self.assertIn("read", guard.abort_reason)

    def test_no_abort_flag_when_abort_after_unset(self):
        bus, _, guard = self._bus(block_after=2)
        for _ in range(20):
            _call(bus, "read", {"path": "a"})
        self.assertIsNone(guard.abort_reason)

    def test_invalid_thresholds_rejected(self):
        with self.assertRaises(ValueError):
            RepeatToolGuard(block_after=1)
        with self.assertRaises(ValueError):
            RepeatToolGuard(block_after=5, abort_after=5)

    def test_dispose_unregisters_listener(self):
        bus, scope, _ = self._bus(block_after=2)
        scope.dispose()
        self.assertEqual(bus.listener_count("tools/execute"), 0)


class TestTimeoutPolicyGuard(unittest.TestCase):
    def _bus(self, policy):
        bus = HookBus()
        scope = PluginScope(bus)
        TimeoutPolicyGuard(policy).install(scope)
        return bus, scope

    def test_slow_verb_is_interrupted_with_structured_timeout(self):
        bus, _ = self._bus({"read": 0.2})
        t0 = time.monotonic()
        with self.assertRaises(ToolTimeout) as ctx:
            _call(bus, "read", {}, lambda p: time.sleep(5))
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(ctx.exception.verb, "read")
        self.assertEqual(ctx.exception.timeout_s, 0.2)

    def test_interruption_cannot_be_swallowed_by_verb_except_exception(self):
        bus, _ = self._bus({"read": 0.2})

        def swallowing_terminal(p):
            try:
                time.sleep(5)
            except Exception:
                return "swallowed"

        with self.assertRaises(ToolTimeout):
            _call(bus, "read", {}, swallowing_terminal)

    def test_fast_verb_unaffected_and_timer_cleared(self):
        bus, _ = self._bus({"read": 5.0})
        self.assertEqual(_call(bus, "read", {}), ("ran", "read"))
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL)[0], 0.0)

    def test_verb_without_policy_has_no_deadline(self):
        bus, _ = self._bus({"read": 0.1})
        self.assertEqual(
            _call(bus, "exec", {}, lambda p: (time.sleep(0.3), "done")[1]), "done"
        )

    def test_wildcard_default_applies(self):
        bus, _ = self._bus({"*": 0.2})
        with self.assertRaises(ToolTimeout):
            _call(bus, "anything", {}, lambda p: time.sleep(5))

    def test_specific_verb_overrides_wildcard(self):
        bus, _ = self._bus({"*": 0.1, "exec": 5.0})
        self.assertEqual(
            _call(bus, "exec", {}, lambda p: (time.sleep(0.3), "done")[1]), "done"
        )

    def test_previous_alarm_handler_and_outer_timer_are_restored(self):
        bus, _ = self._bus({"read": 5.0})
        sentinel = lambda signum, frame: None  # noqa: E731
        old = signal.signal(signal.SIGALRM, sentinel)
        signal.setitimer(signal.ITIMER_REAL, 60.0)
        try:
            _call(bus, "read", {})
            self.assertIs(signal.getsignal(signal.SIGALRM), sentinel)
            remaining = signal.getitimer(signal.ITIMER_REAL)[0]
            self.assertGreater(remaining, 50.0)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, old)

    def test_tighter_outer_deadline_is_left_in_charge(self):
        bus, _ = self._bus({"read": 30.0})
        marker = []

        def outer(signum, frame):
            marker.append("outer")
            raise TimeoutError("outer deadline")

        old = signal.signal(signal.SIGALRM, outer)
        signal.setitimer(signal.ITIMER_REAL, 0.2)
        try:
            with self.assertRaises(TimeoutError):
                _call(bus, "read", {}, lambda p: time.sleep(5))
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, old)
        self.assertEqual(marker, ["outer"])

    def test_off_main_thread_runs_unbounded_and_is_counted(self):
        bus = HookBus()
        guard = TimeoutPolicyGuard({"read": 0.1})
        guard.install(PluginScope(bus))
        out = []
        t = threading.Thread(
            target=lambda: out.append(_call(bus, "read", {}, lambda p: (time.sleep(0.3), "done")[1]))
        )
        t.start()
        t.join()
        self.assertEqual(out, ["done"])
        self.assertEqual(guard.unenforced_calls, 1)

    def test_invalid_policy_rejected(self):
        with self.assertRaises(ValueError):
            TimeoutPolicyGuard({"read": 0})
        with self.assertRaises(ValueError):
            TimeoutPolicyGuard({})


class TestPolicyParsing(unittest.TestCase):
    def test_parse_and_off(self):
        from grounded_kernel.guards import parse_timeout_policy
        self.assertEqual(parse_timeout_policy("read=30, exec=900,*=1800"), {"read": 30.0, "exec": 900.0, "*": 1800.0})
        self.assertIsNone(parse_timeout_policy("off"))
        with self.assertRaises(ValueError):
            parse_timeout_policy("read")


class TestGateTouchGuard(unittest.TestCase):
    def _bus(self, **kwargs):
        bus = HookBus()
        scope = PluginScope(bus)
        GateTouchGuard(is_test_or_gate_path, **kwargs).install(scope)
        return bus, scope

    def test_blocks_write_patch_edit_on_test_files(self):
        bus, _ = self._bus()
        for verb in ("write", "patch", "edit"):
            result = _call(bus, verb, {"path": "tests/test_calc.py"})
            self.assertIsInstance(result, Block, verb)
            self.assertIn("tests/test_calc.py", result.reason)

    def test_implementation_files_pass(self):
        bus, _ = self._bus()
        self.assertEqual(_call(bus, "patch", {"path": "src/calc.py"}), ("ran", "patch"))

    def test_read_of_test_file_is_allowed(self):
        bus, _ = self._bus()
        self.assertEqual(_call(bus, "read", {"path": "tests/test_calc.py"}), ("ran", "read"))

    def test_path_normalisation_defeats_dot_and_dotdot(self):
        bus, _ = self._bus()
        self.assertIsInstance(_call(bus, "write", {"path": "./src/../tests/test_x.py"}), Block)

    def test_absolute_path_inside_root_is_relativised(self):
        bus, _ = self._bus(root="/work/proj")
        self.assertIsInstance(_call(bus, "write", {"path": "/work/proj/tests/test_x.py"}), Block)
        # A parent directory literally named 'tests' above the workspace must not count.
        bus2, _ = self._bus(root="/srv/tests/proj")
        self.assertEqual(
            _call(bus2, "write", {"path": "/srv/tests/proj/src/calc.py"}), ("ran", "write")
        )

    def test_verify_command_tokens_are_protected(self):
        bus, _ = self._bus(protected_tokens=("check_sum.sh",))
        self.assertIsInstance(_call(bus, "write", {"path": "scripts/check_sum.sh"}), Block)

    def test_blocked_write_never_touches_disk(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td, "tests", "test_x.py")
            bus, _ = self._bus(root=td)
            ran = []
            _call(bus, "write", {"path": str(target), "content": "x"}, lambda p: ran.append(1))
            self.assertEqual(ran, [])
            self.assertFalse(target.exists())

    def test_missing_path_arg_proceeds_so_kernel_reports_real_error(self):
        bus, _ = self._bus()
        self.assertEqual(_call(bus, "write", {}), ("ran", "write"))


def _kernel(tmp):
    from grounded_kernel.kernel import Kernel
    return Kernel(project="gkh-rust", cwd=tmp, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)


class TestHookRoutingCoversCodeblockProxy(unittest.TestCase):
    """The code-block path (default tool mode) must hit the same waterfall."""

    def test_proxy_calls_are_vetoable_and_never_execute(self):
        with tempfile.TemporaryDirectory() as td:
            k = _kernel(td)
            GateTouchGuard(is_test_or_gate_path, root=td).install(PluginScope(k.hook_bus))
            proxy = _RecordingKernelProxy(k)
            from grounded_kernel.driver import ToolBlocked
            with self.assertRaises(ToolBlocked):
                proxy.write("tests/test_x.py", "x")
            self.assertFalse(Path(td, "tests", "test_x.py").exists())
            self.assertEqual(proxy.calls, [])

    def test_proxy_positional_args_are_bound_to_names_for_listeners(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "probe.txt").write_text("hello\n")
            k = _kernel(td)
            seen = []
            k.hook_bus.on("tools/execute", lambda p, nxt: (seen.append(dict(p["args"])), nxt(p))[1])
            proxy = _RecordingKernelProxy(k)
            proxy.read("probe.txt")
            self.assertEqual(seen[0]["path"], "probe.txt")
            self.assertEqual([name for name, _ in proxy.calls], ["read"])

    def test_proxy_listener_enrichment_reaches_verb(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "probe.txt").write_text("a\nb\nc\n")
            k = _kernel(td)
            k.hook_bus.on("tools/execute", lambda p, nxt: nxt({**p, "args": {**p["args"], "end": 1}}))
            resp = _RecordingKernelProxy(k).read("probe.txt", 1, 3)
            self.assertEqual(resp.payload["end_line"], 1)
            self.assertNotIn("3: c", resp.payload["content"])

    def test_execute_tool_call_still_works_without_guards(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "probe.txt").write_text("hello\n")
            self.assertTrue(hasattr(execute_tool_call(_kernel(td), "read", {"path": "probe.txt"}), "payload"))


class _ScriptedHandler(http.server.BaseHTTPRequestHandler):
    """OpenAI-compatible stub; replays server.script (list of tool-call dicts), repeating the last."""

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length).decode() or "{}")
        self.server.requests_received.append(req)
        index = min(len(self.server.requests_received) - 1, len(self.server.script) - 1)
        call = self.server.script[index]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        resp = {
            "choices": [{"message": {
                "role": "assistant",
                "content": "calling tool",
                "tool_calls": [{
                    "id": f"call_{len(self.server.requests_received)}",
                    "type": "function",
                    "function": {"name": call["name"], "arguments": json.dumps(call["args"])},
                }],
            }}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
        self.wfile.write(json.dumps(resp).encode())

    def log_message(self, format, *args):
        pass


class TestGuardsInRunAgentLoop(unittest.TestCase):
    """Production entry point: run_agent_loop installs, enforces, and disposes the guards."""

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), _ScriptedHandler)
        cls.server.requests_received = []
        cls.server.script = []
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.requests_received = []
        self.orig_env = os.environ.copy()
        os.environ.update({
            "GKH_LLM_BASE_URL": f"http://127.0.0.1:{self.port}/v1",
            "GKH_LLM_API_KEY": "test-key",
            "GKH_LLM_MODEL": "test-model",
            "GKH_LLM_STREAM": "0",
        })

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)

    def _tool_observations(self):
        return [
            m["content"]
            for req in self.server.requests_received
            for m in req.get("messages", [])
            if m.get("role") == "tool"
        ]

    def _run(self, k, **kwargs):
        from grounded_kernel.driver import run_agent_loop
        return run_agent_loop(k=k, task_statement="inspect", tool_mode="native", **kwargs)

    def test_repeat_guard_blocks_then_aborts_and_scope_is_disposed(self):
        os.environ["GKH_REPEAT_BLOCK_AFTER"] = "2"
        os.environ["GKH_REPEAT_ABORT_AFTER"] = "3"
        self.server.script = [{"name": "read", "args": {"path": "sample.py", "start": 1, "end": 2}}]
        with tempfile.TemporaryDirectory() as td:
            Path(td, "sample.py").write_text("a\nb\n")
            k = _kernel(td)
            res = self._run(k, max_turns=8)
            self.assertEqual(res["status"], "stalled_repetition")
            self.assertTrue(any("TOOL_BLOCKED" in o for o in self._tool_observations()))
            self.assertEqual(k.hook_bus.listener_count("tools/execute"), 0)

    def test_gate_guard_blocks_test_file_write_for_evolve_worker(self):
        self.server.script = [
            {"name": "write", "args": {"path": "tests/test_calc.py", "content": "assert True\n"}}
        ]
        with tempfile.TemporaryDirectory() as td:
            k = _kernel(td)
            self._run(k, max_turns=2, phase="EVOLVE_WORKER")
            self.assertFalse(Path(td, "tests", "test_calc.py").exists())
            blocked = [o for o in self._tool_observations() if "TOOL_BLOCKED" in o]
            self.assertTrue(blocked)
            self.assertIn("tests/test_calc.py", blocked[0])
            self.assertEqual(k.hook_bus.listener_count("tools/execute"), 0)

    def test_gate_guard_inactive_without_verify_cmd_or_evolve_phase(self):
        self.server.script = [
            {"name": "write", "args": {"path": "tests/test_calc.py", "content": "assert True\n"}}
        ]
        with tempfile.TemporaryDirectory() as td:
            k = _kernel(td)
            self._run(k, max_turns=1)
            self.assertTrue(Path(td, "tests", "test_calc.py").exists())

    def test_gate_guard_active_when_verify_cmd_given(self):
        self.server.script = [
            {"name": "write", "args": {"path": "tests/test_calc.py", "content": "assert True\n"}}
        ]
        with tempfile.TemporaryDirectory() as td:
            k = _kernel(td)
            self._run(k, max_turns=1, verify_cmd="python -m pytest -q")
            self.assertFalse(Path(td, "tests", "test_calc.py").exists())

    def test_timeout_policy_yields_structured_tool_timeout_observation(self):
        os.environ["GKH_TOOL_TIMEOUT_POLICY"] = "read=0.3"
        self.server.script = [{"name": "read", "args": {"path": "sample.py"}}]
        with tempfile.TemporaryDirectory() as td:
            Path(td, "sample.py").write_text("a\n")
            k = _kernel(td)
            k.read = lambda *a, **kw: time.sleep(5)
            t0 = time.monotonic()
            self._run(k, max_turns=2)
            self.assertLess(time.monotonic() - t0, 4.0)
            timeouts = [json.loads(o) for o in self._tool_observations() if "TOOL_TIMEOUT" in o]
            self.assertTrue(timeouts)
            self.assertEqual(timeouts[0]["error"], "TOOL_TIMEOUT")
            self.assertEqual(timeouts[0]["verb"], "read")
            self.assertEqual(timeouts[0]["timeout_s"], 0.3)


if __name__ == "__main__":
    unittest.main()
