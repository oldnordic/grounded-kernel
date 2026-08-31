"""Fail-first tests for GKH Native Tool-Calling Mode (Conductor Track gkh_native_tool_calling).

Covers:
- FR1: Tool-calling transport in llm.py (non-streaming, streaming deltas, capability probe)
- FR2: Scoped per-phase verb schemas in tool_schemas.py (<=12 verbs, <=120 chars, <=3KB)
- FR3: Driver execution bridge (ordered execution, receipts, event emissions, read refusal law)
- FR4: Fallback and honest degradation (HTTP 400, silent turns, tool_mode recording)
- FR5: Efficiency receipt & learning log tool_mode persistence
"""

import http.server
import inspect
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from grounded_kernel.kernel import Kernel, connect
from grounded_kernel.events import EventBus, PostExecuteEvent
from grounded_kernel.efficiency import EfficiencyReceipt, compute_efficiency_receipt, format_efficiency_report
from grounded_kernel.evolution.learning_log import EpisodeOrganism, LearningLog


class MockOpenAIServer(http.server.HTTPServer):
    def __init__(self, server_address, handler_class):
        super().__init__(server_address, handler_class)
        self.requests_received = []
        self.response_mode = "tool_call"  # "tool_call", "streaming_tool_call", "error_400", "text_only"


class MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8")
        req_json = json.loads(body) if body else {}
        self.server.requests_received.append(req_json)

        mode = getattr(self.server, "response_mode", "tool_call")

        if mode == "error_400":
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": "tools not supported by this model", "code": 400}}).encode("utf-8"))
            return

        if mode == "text_only":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp = {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "I will inspect the file.\n```python\nk.read('sample.py')\n```",
                    }
                }],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70}
            }
            self.wfile.write(json.dumps(resp).encode("utf-8"))
            return

        if mode == "streaming_tool_call":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            # Chunk 1: Thought & Tool Call 0 Start
            chunk1 = {
                "choices": [{
                    "delta": {
                        "role": "assistant",
                        "content": "Inspecting codebase.",
                        "tool_calls": [{
                            "index": 0,
                            "id": "call_stream_1",
                            "type": "function",
                            "function": {"name": "read", "arguments": "{\"path\": \""}
                        }]
                    }
                }]
            }
            self.wfile.write(f"data: {json.dumps(chunk1)}\n\n".encode("utf-8"))

            # Chunk 2: Tool Call 0 Arg remainder & Tool Call 1 Start
            chunk2 = {
                "choices": [{
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "function": {"arguments": "sample.py\", \"start\": 1, \"end\": 10}"}},
                            {"index": 1, "id": "call_stream_2", "type": "function", "function": {"name": "exec", "arguments": "{\"cmd\": \"cargo check\"}"}}
                        ]
                    }
                }]
            }
            self.wfile.write(f"data: {json.dumps(chunk2)}\n\n".encode("utf-8"))

            # Chunk 3: Usage & DONE
            chunk3 = {
                "choices": [{"delta": {}}],
                "usage": {"prompt_tokens": 60, "completion_tokens": 30, "total_tokens": 90}
            }
            self.wfile.write(f"data: {json.dumps(chunk3)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            return

        # Default non-streaming tool_call response
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        resp = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "Executing native tool call.",
                    "tool_calls": [{
                        "id": "call_nonstream_1",
                        "type": "function",
                        "function": {
                            "name": "read",
                            "arguments": json.dumps({"path": "sample.py", "start": 1, "end": 20})
                        }
                    }]
                }
            }],
            "usage": {"prompt_tokens": 40, "completion_tokens": 15, "total_tokens": 55}
        }
        self.wfile.write(json.dumps(resp).encode("utf-8"))

    def log_message(self, format, *args):
        pass  # Suppress HTTP server noise in test logs


class TestNativeToolCalling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = MockOpenAIServer(("127.0.0.1", 0), MockOpenAIHandler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever)
        cls.server_thread.daemon = True
        cls.server_thread.start()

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

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)

    # -------------------------------------------------------------------------
    # FR1: Tool-Calling Transport (llm.py)
    # -------------------------------------------------------------------------

    def test_fr1_non_streaming_tool_call_parsing(self):
        """FR1: Non-streaming complete() parses tool_calls and returns them."""
        os.environ["GKH_LLM_STREAM"] = "0"
        from grounded_kernel.llm import complete

        tools = [{"type": "function", "function": {"name": "read", "description": "read", "parameters": {"type": "object"}}}]
        res = complete([{"role": "user", "content": "read file"}], tools=tools)

        self.assertIsNotNone(res.tool_calls)
        self.assertEqual(len(res.tool_calls), 1)
        self.assertEqual(res.tool_calls[0]["function"]["name"], "read")
        args = res.tool_calls[0]["function"]["arguments"]
        if isinstance(args, str):
            args = json.loads(args)
        self.assertEqual(args.get("path"), "sample.py")

        # Verify outgoing request payload had tools and tool_choice
        self.assertTrue(len(self.server.requests_received) > 0)
        last_req = self.server.requests_received[-1]
        self.assertIn("tools", last_req)
        self.assertEqual(last_req.get("tool_choice"), "auto")

    def test_fr1_streaming_tool_call_delta_assembly(self):
        """FR1: Streaming complete() accumulates tool_call deltas by index."""
        os.environ["GKH_LLM_STREAM"] = "1"
        self.server.response_mode = "streaming_tool_call"
        from grounded_kernel.llm import complete

        tools = [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}]
        res = complete([{"role": "user", "content": "read file"}], tools=tools)

        self.assertIsNotNone(res.tool_calls)
        self.assertEqual(len(res.tool_calls), 2)
        self.assertEqual(res.tool_calls[0]["function"]["name"], "read")
        self.assertEqual(res.tool_calls[1]["function"]["name"], "exec")

        args0 = res.tool_calls[0]["function"]["arguments"]
        if isinstance(args0, str):
            args0 = json.loads(args0)
        self.assertEqual(args0.get("path"), "sample.py")
        self.assertEqual(args0.get("start"), 1)

    def test_fr1_capability_probe_and_caching(self):
        """FR1: Capability probe tests endpoint once and respects GKH_TOOL_CALLING env."""
        from grounded_kernel.llm import probe_tool_calling_capability, _TOOL_CALLING_PROBE_CACHE
        _TOOL_CALLING_PROBE_CACHE.clear()

        # 1. GKH_TOOL_CALLING=0 -> False without HTTP call
        os.environ["GKH_TOOL_CALLING"] = "0"
        self.assertFalse(probe_tool_calling_capability())

        # 2. GKH_TOOL_CALLING=1 -> True without HTTP call
        os.environ["GKH_TOOL_CALLING"] = "1"
        self.assertTrue(probe_tool_calling_capability())

        # 3. GKH_TOOL_CALLING=auto on 200 server -> Probes and returns True
        os.environ["GKH_TOOL_CALLING"] = "auto"
        _TOOL_CALLING_PROBE_CACHE.clear()
        self.assertTrue(probe_tool_calling_capability())
        # Caches verdict
        self.assertTrue(len(_TOOL_CALLING_PROBE_CACHE) > 0)

        # 4. GKH_TOOL_CALLING=auto on 400 server -> Probes and returns False
        self.server.response_mode = "error_400"
        _TOOL_CALLING_PROBE_CACHE.clear()
        self.assertFalse(probe_tool_calling_capability())

    # -------------------------------------------------------------------------
    # FR2: Scoped Verb Schemas (tool_schemas.py)
    # -------------------------------------------------------------------------

    def test_fr2_scoped_phase_schemas(self):
        """FR2: tool_schemas.py derives <=12 verbs per phase, <=120 chars description, <=3KB total."""
        from grounded_kernel.tool_schemas import get_phase_tools, PHASE_VERBS

        phases = ["DIRECTOR", "INVESTIGATOR", "MUTATOR", "QA", "EVOLVE_WORKER"]
        for phase in phases:
            tools = get_phase_tools(phase)
            self.assertLessEqual(len(tools), 12, f"Phase {phase} has >12 verbs")

            # Check individual description lengths and JSON schema validity
            for t in tools:
                self.assertEqual(t.get("type"), "function")
                fn = t.get("function", {})
                self.assertIn("name", fn)
                self.assertIn("description", fn)
                self.assertLessEqual(len(fn["description"]), 120, f"Verb {fn['name']} description exceeds 120 chars")
                self.assertIn("parameters", fn)
                self.assertEqual(fn["parameters"].get("type"), "object")

            # Total serialized schema payload size <= 3KB (3072 bytes)
            schema_json = json.dumps(tools)
            self.assertLessEqual(len(schema_json.encode("utf-8")), 3072, f"Phase {phase} schema exceeds 3KB")

    def test_fr2_read_aliases_accepted_but_not_advertised(self):
        """C6: k.read's start_line/end_line recovery aliases stay runtime-only, not in the schema."""
        from grounded_kernel.tool_schemas import get_phase_tools

        tools = get_phase_tools("EVOLVE_WORKER")
        read_tool = next(t for t in tools if t["function"]["name"] == "read")
        properties = read_tool["function"]["parameters"]["properties"]
        self.assertNotIn("start_line", properties)
        self.assertNotIn("end_line", properties)
        self.assertIn("start", properties)
        self.assertIn("end", properties)

        sig = inspect.signature(Kernel.read)
        self.assertIn("start_line", sig.parameters)
        self.assertIn("end_line", sig.parameters)

    # -------------------------------------------------------------------------
    # FR3: Execution Bridge (driver.py)
    # -------------------------------------------------------------------------

    def test_fr3_native_tool_call_execution_bridge(self):
        """FR3: Native tool_calls execute via standard kernel verbs producing Response and receipts."""
        from grounded_kernel.driver import run_agent_loop

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "sample.py"
            target.write_text("print('hello world')\n", encoding="utf-8")

            k = connect(cwd=td)
            
            # Run loop with native tool_calling active
            res = run_agent_loop(
                k=k,
                task_statement="Read sample.py and inspect content",
                max_turns=2,
                tool_mode="native",
            )
            self.assertIn("status", res)
            self.assertGreaterEqual(len(res.get("receipts", [])), 1)

    def test_fr3_read_refusal_law_on_native_tool_calls(self):
        """FR3: Third consecutive native read of same file span trips refusal law."""
        from grounded_kernel.driver import execute_tool_call

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "sample.py"
            target.write_text("line1\nline2\n", encoding="utf-8")

            k = connect(cwd=td)

            # Call 1: OK
            r1 = execute_tool_call(k, "read", {"path": "sample.py", "start": 1, "end": 2})
            self.assertTrue(r1.payload.get("available"))
            self.assertFalse(r1.payload.get("refusal", False))

            # Call 2: OK
            r2 = execute_tool_call(k, "read", {"path": "sample.py", "start": 1, "end": 2})
            self.assertTrue(r2.payload.get("available"))

            # Call 3: REFUSAL
            r3 = execute_tool_call(k, "read", {"path": "sample.py", "start": 1, "end": 2})
            self.assertFalse(r3.payload.get("available"))
            self.assertTrue(r3.payload.get("refusal"))
            self.assertIn("already read", r3.payload.get("reason", ""))

    # -------------------------------------------------------------------------
    # FR4 & FR5: Fallback & Efficiency Receipt
    # -------------------------------------------------------------------------

    def test_fr4_fallback_on_unsupported_endpoint(self):
        """FR4: HTTP 400 or unsupported endpoint falls back to code-block mode."""
        self.server.response_mode = "error_400"
        from grounded_kernel.driver import run_agent_loop

        with tempfile.TemporaryDirectory() as td:
            k = connect(cwd=td)
            res = run_agent_loop(
                k=k,
                task_statement="Test fallback",
                max_turns=1,
                tool_mode="auto",
            )
            # Must degrade gracefully and record fallback
            self.assertIn(res.get("tool_mode"), ("fallback", "codeblock"))

    def test_fr5_tool_mode_persisted_in_learning_log_and_receipt(self):
        """FR5: tool_mode is stored in learning log organisms and efficiency receipt."""
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "learning.db"
            log = LearningLog(db_path=str(db_path))

            org = EpisodeOrganism(
                task_id="task_native_1",
                iteration=1,
                tokens_used=500,
                tool_mode="native",
            )
            log.add_organism(org)

            records = log.query_generations(campaign_id="task_native_1")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].get("tool_mode"), "native")

            receipt = compute_efficiency_receipt(db_path=str(db_path), campaign_id="task_native_1")
            self.assertEqual(receipt.tool_mode, "native")


if __name__ == "__main__":
    unittest.main()
