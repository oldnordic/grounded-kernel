"""Phase 3 (gkh_dsh_parity) Task 3.4: reactive context-overflow recovery and pruning in the driver."""

import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from grounded_kernel.compaction import estimate_tokens

OVERFLOW_BODY = {
    "error": {
        "code": 400,
        "type": "exceed_context_size_error",
        "message": "the request exceeds the available context size",
    }
}


class _Handler(http.server.BaseHTTPRequestHandler):
    """Rejects any request whose message text exceeds server.max_chars with a llama.cpp-style 400."""

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length).decode() or "{}")
        self.server.requests_received.append(req)
        total = sum(len(str(m.get("content") or "")) for m in req.get("messages", []))
        if total > self.server.max_chars:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(OVERFLOW_BODY).encode())
            return
        call = self.server.script[min(len(self.server.accepted), len(self.server.script) - 1)]
        self.server.accepted.append(req)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if "text" in call:
            message = {"role": "assistant", "content": call["text"]}
        else:
            message = {
                "role": "assistant", "content": "ok",
                "tool_calls": [{"id": f"call_a{len(self.server.accepted)}", "type": "function",
                                "function": {"name": call["name"], "arguments": json.dumps(call["args"])}}],
            }
        self.wfile.write(json.dumps({
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }).encode())

    def log_message(self, format, *args):
        pass


def _big_stdout(lines=2500):
    return "\n".join(f"   Compiling crate_{i} v0.1.{i} (/work/crate_{i})" for i in range(lines))


def _bloated_history(groups=6):
    messages = [
        {"role": "system", "content": "You are an agent."},
        {"role": "user", "content": "Task: inspect the build."},
    ]
    for i in range(groups):
        messages.append({
            "role": "assistant", "content": f"step {i}",
            "tool_calls": [{"id": f"h{i}", "type": "function", "function": {"name": "exec", "arguments": "{}"}}],
        })
        messages.append({
            "role": "tool", "tool_call_id": f"h{i}", "name": "exec",
            "content": json.dumps({"payload": {"returncode": 0, "stdout": _big_stdout()}}),
        })
    return messages


class _LoopCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.requests_received = []
        self.server.accepted = []
        self.server.max_chars = 40_000
        self.server.script = [{"name": "read", "args": {"path": "sample.py"}}]
        self.orig_env = os.environ.copy()
        os.environ.update({
            "GKH_LLM_BASE_URL": f"http://127.0.0.1:{self.port}/v1",
            "GKH_LLM_API_KEY": "test-key",
            "GKH_LLM_MODEL": "test-model",
            "GKH_LLM_STREAM": "0",
            "GKH_CTX_BUDGET_TOKENS": "1000000",
        })

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)

    def _kernel(self, td):
        from grounded_kernel.kernel import Kernel
        Path(td, "sample.py").write_text("print('hi')\n")
        return Kernel(project="gkh-rust", cwd=td, atheneum_db="/nonexistent.db", timeout=30, gate_timeout=60)


class TestHttpErrorBody(_LoopCase):
    def test_http_error_carries_body_snippet(self):
        from grounded_kernel.llm import complete
        self.server.max_chars = 10
        res = complete([{"role": "user", "content": "x" * 100}])
        self.assertIsNone(res[0])
        self.assertEqual(res[1]["code"], 400)
        self.assertIn("exceed_context_size_error", res[1]["body_snippet"])


class TestOverflowRecovery(_LoopCase):
    def test_overflow_triggers_emergency_compaction_and_single_retry_succeeds(self):
        from grounded_kernel.driver import run_agent_loop
        with tempfile.TemporaryDirectory() as td:
            k = self._kernel(td)
            res = run_agent_loop(
                k=k, task_statement="continue", max_turns=2, tool_mode="native",
                initial_messages=_bloated_history(), start_turn=0,
            )
            ccr_files = list(Path(td, ".gkh", "cache", "ccr").glob("*.txt"))
        self.assertNotEqual(res["status"], "INFRA_ERROR", res.get("error"))
        reqs = self.server.requests_received
        self.assertGreater(
            sum(len(str(m.get("content") or "")) for m in reqs[0]["messages"]), self.server.max_chars
        )
        self.assertGreaterEqual(len(self.server.accepted), 1)
        accepted = self.server.accepted[0]["messages"]
        self.assertLessEqual(sum(len(str(m.get("content") or "")) for m in accepted), self.server.max_chars)
        # The pager flattens messages to role/content on the wire, so pair balance is
        # asserted on the engine output in test_compaction; here: pruning is reversible.
        self.assertTrue(any("[CCR sha256=" in str(m.get("content")) for m in accepted))
        self.assertTrue(ccr_files)
        # The first rejected request and the retry were the same turn: exactly one retry.
        self.assertEqual(len(reqs) - len(self.server.accepted), 1)
        # Native mode must not be mistaken for a tools-unsupported 400.
        self.assertEqual(res["tool_mode"], "native")

    def test_overflow_that_persists_after_compaction_is_infra_error_not_a_loop(self):
        from grounded_kernel.driver import run_agent_loop
        self.server.max_chars = 50  # nothing can ever fit
        with tempfile.TemporaryDirectory() as td:
            k = self._kernel(td)
            res = run_agent_loop(k=k, task_statement="continue", max_turns=3, tool_mode="native")
        self.assertEqual(res["status"], "INFRA_ERROR")
        self.assertEqual(len(self.server.requests_received), 2)  # original + exactly one retry
        self.assertIn("overflow", json.dumps(res.get("error") or res).lower())


class TestToolResultPruningInLoop(_LoopCase):
    def _cached(self, td):
        return list(Path(td, ".gkh", "cache", "ccr").glob("*.txt"))

    def test_native_large_payload_reaches_model_pruned_with_ccr_footer(self):
        """A verb run with a huge budget (so the kernel's own budget does not already
        truncate it) must still reach the model pruned, with exit code intact."""
        from grounded_kernel.driver import run_agent_loop
        from grounded_kernel.responses import make_response
        self.server.max_chars = 10_000_000
        self.server.script = [{"name": "exec", "args": {"cmd": "huge"}}, {"name": "read", "args": {"path": "sample.py"}}]
        huge = "\n".join(f"line {i} ok" for i in range(20000))
        with tempfile.TemporaryDirectory() as td:
            k = self._kernel(td)
            k.exec = lambda **kw: make_response(
                "exec", {"command": "huge", "returncode": 7, "stdout": huge, "stderr": ""}, [], {}, None, 10**9
            )
            run_agent_loop(k=k, task_statement="run", max_turns=2, tool_mode="native")
            tool_msgs = [m["content"] for req in self.server.requests_received
                         for m in req["messages"] if m.get("role") == "tool"]
            self.assertTrue(tool_msgs)
            body = tool_msgs[0]
            self.assertLess(estimate_tokens(body), 2600)
            payload = json.loads(body)["payload"]
            self.assertEqual(payload["returncode"], 7)
            self.assertIn("ccr", payload["stdout"].lower())
            cache = self._cached(td)
            self.assertEqual(len(cache), 1)
            self.assertIn("line 19999 ok", cache[0].read_text())

    def test_codeblock_large_observation_reaches_model_pruned_with_ccr_footer(self):
        from grounded_kernel.driver import run_agent_loop
        self.server.max_chars = 10_000_000
        self.server.script = [
            {"text": "```python\nfor i in range(20000):\n    print('line', i, 'ok')\n```"},
            {"text": "```python\nprint('second')\n```"},
        ]
        with tempfile.TemporaryDirectory() as td:
            k = self._kernel(td)
            run_agent_loop(k=k, task_statement="run", max_turns=2, tool_mode="codeblock")
            observations = [
                m["content"] for m in self.server.requests_received[1]["messages"]
                if m.get("role") == "user" and "line" in m["content"]
            ]
            self.assertTrue(observations)
            self.assertLess(estimate_tokens(observations[-1]), 2600)
            self.assertIn("ccr", observations[-1].lower())
            cache = self._cached(td)
            self.assertEqual(len(cache), 1)
            self.assertIn("line 19999 ok", cache[0].read_text())



if __name__ == "__main__":
    unittest.main()
