"""Phase 3 (gkh_dsh_parity) Task 3.3: WorkingTreeDeltaTracker on tools/execute."""

import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from grounded_kernel.delta import WorkingTreeDeltaTracker
from grounded_kernel.guards import GateTouchGuard
from grounded_kernel.hooks import PluginScope

CALC_V1 = '''def add(a, b):
    return a + b


class Box:
    def size(self):
        return 1

    def grow(self):
        return 2
'''

CALC_V2 = '''def add(a, b):
    return a + b + 0


class Box:
    def size(self):
        return 1

    def grow(self):
        return 3


def fresh():
    return "new"
'''


class TestDeltaAccounting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tracker = WorkingTreeDeltaTracker(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_tracker_has_no_receipt(self):
        self.assertIsNone(self.tracker.render_receipt())

    def test_created_file_counts_added_lines(self):
        self.tracker.record_change("src/new.py", None, "a = 1\nb = 2\n")
        delta = self.tracker.summary()
        self.assertEqual((delta.added, delta.removed), (2, 0))
        self.assertEqual(delta.files, {"src/new.py": "A"})

    def test_modified_file_counts_added_and_removed(self):
        self.tracker.record_change("calc.py", CALC_V1, CALC_V2)
        delta = self.tracker.summary()
        self.assertEqual(delta.files, {"calc.py": "M"})
        self.assertEqual((delta.added, delta.removed), (6, 2))

    def test_deleted_file(self):
        self.tracker.record_change("old.py", "x = 1\ny = 2\n", None)
        delta = self.tracker.summary()
        self.assertEqual(delta.files, {"old.py": "D"})
        self.assertEqual((delta.added, delta.removed), (0, 2))

    def test_baseline_is_first_seen_state_so_edits_accumulate(self):
        self.tracker.record_change("calc.py", CALC_V1, CALC_V2)
        self.tracker.record_change("calc.py", CALC_V2, CALC_V2 + "z = 1\n")
        delta = self.tracker.summary()
        self.assertEqual((delta.added, delta.removed), (7, 2))

    def test_reverted_file_drops_out_of_delta(self):
        self.tracker.record_change("calc.py", CALC_V1, CALC_V2)
        self.tracker.record_change("calc.py", CALC_V2, CALC_V1)
        self.assertIsNone(self.tracker.render_receipt())
        self.assertEqual(self.tracker.summary().files, {})

    def test_created_then_deleted_in_episode_nets_to_nothing(self):
        self.tracker.record_change("tmp.py", None, "x\n")
        self.tracker.record_change("tmp.py", "x\n", None)
        self.assertEqual(self.tracker.summary().files, {})

    def test_touched_python_symbols_are_qualified_and_precise(self):
        self.tracker.record_change("calc.py", CALC_V1, CALC_V2)
        symbols = self.tracker.summary().symbols
        self.assertIn("calc.py::add", symbols)
        self.assertIn("calc.py::Box.grow", symbols)
        self.assertIn("calc.py::fresh", symbols)
        self.assertNotIn("calc.py::Box.size", symbols)

    def test_removed_symbols_are_marked(self):
        self.tracker.record_change("calc.py", CALC_V2, CALC_V1)
        symbols = self.tracker.summary().symbols
        self.assertIn("-calc.py::fresh", symbols)

    def test_syntax_error_file_yields_no_symbols_but_still_counts_lines(self):
        self.tracker.record_change("bad.py", "def ok():\n    pass\n", "def ok(:\n    pass\n")
        delta = self.tracker.summary()
        self.assertEqual(delta.symbols, [])
        self.assertEqual((delta.added, delta.removed), (1, 1))

    def test_non_python_files_have_line_stats_without_symbols(self):
        self.tracker.record_change("notes.md", "a\n", "a\nb\n")
        delta = self.tracker.summary()
        self.assertEqual(delta.symbols, [])
        self.assertEqual(delta.added, 1)

    def test_binary_or_huge_files_are_listed_without_line_counts(self):
        self.tracker.record_change("blob.bin", b"\xff\xfe\x00", b"\xff\xfe\x01")
        delta = self.tracker.summary()
        self.assertEqual(delta.files, {"blob.bin": "M"})
        self.assertEqual((delta.added, delta.removed), (0, 0))

    def test_receipt_is_deterministic_and_under_50_tokens(self):
        for i in range(40):
            self.tracker.record_change(f"pkg/module_{i:02d}.py", None, f"def f{i}():\n    return {i}\n")
        receipt = self.tracker.render_receipt()
        self.assertEqual(receipt, self.tracker.render_receipt())
        self.assertLessEqual(len(receipt) // 4, 50)
        self.assertTrue(receipt.startswith("[WORKTREE Δ]"))
        self.assertIn("+80/-0", receipt)
        self.assertRegex(receipt, r"\+\d+ more")

    def test_receipt_lists_files_sorted(self):
        self.tracker.record_change("b.py", None, "x\n")
        self.tracker.record_change("a.py", None, "x\n")
        receipt = self.tracker.render_receipt()
        self.assertLess(receipt.index("a.py"), receipt.index("b.py"))


class TestDeltaHook(unittest.TestCase):
    """Real verbs through the real tools/execute waterfall."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from grounded_kernel.kernel import Kernel
        self.k = Kernel(project="gkh-rust", cwd=self.tmp.name, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)
        self.scope = PluginScope(self.k.hook_bus)
        self.tracker = WorkingTreeDeltaTracker(self.tmp.name)
        self.tracker.install(self.scope)

    def tearDown(self):
        self.scope.dispose()
        self.tmp.cleanup()

    def _call(self, verb, **args):
        from grounded_kernel.driver import execute_tool_call
        return execute_tool_call(self.k, verb, args)

    def test_write_then_patch_are_tracked_from_real_disk_state(self):
        self._call("write", path="calc.py", content=CALC_V1)
        self.assertEqual(self.tracker.summary().files, {"calc.py": "A"})
        self._call("patch", path="calc.py", target="return 2", replacement="return 3")
        delta = self.tracker.summary()
        self.assertEqual(delta.files, {"calc.py": "A"})
        self.assertEqual(delta.added, 10)
        self.assertIn("calc.py::Box.grow", delta.symbols)

    def test_preexisting_file_is_modified_not_added(self):
        Path(self.tmp.name, "calc.py").write_text(CALC_V1)
        self._call("patch", path="calc.py", target="return 2", replacement="return 3")
        delta = self.tracker.summary()
        self.assertEqual(delta.files, {"calc.py": "M"})
        self.assertEqual((delta.added, delta.removed), (1, 1))

    def test_read_does_not_register_a_change(self):
        Path(self.tmp.name, "calc.py").write_text(CALC_V1)
        self._call("read", path="calc.py")
        self.assertIsNone(self.tracker.render_receipt())

    def test_vetoed_write_leaves_no_delta(self):
        GateTouchGuard(lambda p: p.startswith("tests/"), root=self.tmp.name).install(self.scope)
        # Guard registered after the tracker, so it runs inside it: the veto fires,
        # nothing is written, and the tracker must see no change.
        from grounded_kernel.driver import ToolBlocked
        with self.assertRaises(ToolBlocked):
            self._call("write", path="tests/test_x.py", content="x\n")
        self.assertIsNone(self.tracker.render_receipt())

    def test_paths_outside_workspace_are_ignored(self):
        with tempfile.TemporaryDirectory() as other:
            target = Path(other, "elsewhere.txt")
            self.k.hook_bus.waterfall(
                "tools/execute",
                {"verb": "write", "args": {"path": str(target)}},
                lambda p: target.write_text("x\n"),
            )
        self.assertIsNone(self.tracker.render_receipt())

    def test_dispose_unregisters(self):
        self.scope.dispose()
        self.assertEqual(self.k.hook_bus.listener_count("tools/execute"), 0)

    def test_codeblock_proxy_path_is_tracked_too(self):
        from grounded_kernel.driver import _RecordingKernelProxy
        _RecordingKernelProxy(self.k).write("via_proxy.py", "x = 1\n")
        self.assertEqual(self.tracker.summary().files, {"via_proxy.py": "A"})


class _ScriptedHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length).decode() or "{}")
        self.server.requests_received.append(req)
        index = min(len(self.server.requests_received) - 1, len(self.server.script) - 1)
        call = self.server.script[index]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "choices": [{"message": {
                "role": "assistant", "content": "calling tool",
                "tool_calls": [{"id": f"call_{len(self.server.requests_received)}", "type": "function",
                                "function": {"name": call["name"], "arguments": json.dumps(call["args"])}}],
            }}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }).encode())

    def log_message(self, format, *args):
        pass


class TestDeltaInRunAgentLoop(unittest.TestCase):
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
            "GKH_CTX_BUDGET_TOKENS": "100000",
        })

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)

    def test_receipt_rides_prompt_tail_only_and_prefix_stays_stable(self):
        from grounded_kernel.driver import run_agent_loop
        from grounded_kernel.kernel import Kernel
        self.server.script = [
            {"name": "write", "args": {"path": "calc.py", "content": CALC_V1}},
            {"name": "read", "args": {"path": "calc.py"}},
            {"name": "patch", "args": {"path": "calc.py", "target": "return 2", "replacement": "return 3"}},
            {"name": "read", "args": {"path": "calc.py", "start": 1, "end": 3}},
        ]
        with tempfile.TemporaryDirectory() as td:
            k = Kernel(project="gkh-rust", cwd=td, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)
            run_agent_loop(k=k, task_statement="edit calc", max_turns=4, tool_mode="native")
            self.assertEqual(k.hook_bus.listener_count("tools/execute"), 0)
        reqs = self.server.requests_received
        self.assertGreaterEqual(len(reqs), 4)
        marker = "[WORKTREE Δ]"
        # No receipt before the first mutation.
        self.assertFalse(any(marker in str(m.get("content")) for m in reqs[0]["messages"]))
        for req in reqs[1:]:
            msgs = req["messages"]
            hits = [i for i, m in enumerate(msgs) if marker in str(m.get("content"))]
            self.assertEqual(hits, [len(msgs) - 1], "receipt must appear exactly once, at the tail")
        # Prefix invariance: everything but the ephemeral tail of request N is
        # a prefix of request N+1 (apart from the stored history growing).
        for prev, nxt in zip(reqs[1:-1], reqs[2:]):
            stable = prev["messages"][:-1]
            self.assertEqual(nxt["messages"][: len(stable)], stable)
        self.assertIn("calc.py", reqs[1]["messages"][-1]["content"])


if __name__ == "__main__":
    unittest.main()
