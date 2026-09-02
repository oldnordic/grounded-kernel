import os
import json
import unittest
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from grounded_kernel.llm import complete, LLMError

class FixtureHandler(BaseHTTPRequestHandler):
    last_request = None

    def do_POST(self):
        content_len = int(self.headers.get('Content-Length', 0))
        post_body = self.rfile.read(content_len)
        try:
            req_data = json.loads(post_body)
            FixtureHandler.last_request = req_data
        except json.JSONDecodeError:
            self.send_response(400)
            self.end_headers()
            return
            
        auth = self.headers.get('Authorization')
        if not auth or "Bearer" not in auth:
            self.send_response(401)
            self.end_headers()
            return

        if self.path == "/chat/completions":
            if req_data.get("messages") and req_data["messages"][-1]["content"] == "malformed":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"not json")
                return

            if req_data.get("messages") and req_data["messages"][-1]["content"] == "error500":
                self.send_response(500)
                self.end_headers()
                return

            if req_data.get("stream"):
                content_msg = req_data.get("messages", [{}])[-1].get("content", "")
                if content_msg == "stream_reasoning":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    chunks = [
                        'data: {"choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":null}]}\n\n',
                        'data: {"choices":[{"index":0,"delta":{"reasoning_content":"Thinking step 1. "},"finish_reason":null}]}\n\n',
                        'data: {"choices":[{"index":0,"delta":{"reasoning_content":"Thinking step 2."},"finish_reason":null}]}\n\n',
                        'data: {"choices":[{"index":0,"delta":{"content":"Answer part 1. "},"finish_reason":null}]}\n\n',
                        'data: {"choices":[{"index":0,"delta":{"content":"Answer part 2."},"finish_reason":"stop"}]}\n\n',
                        'data: {"choices":[],"usage":{"prompt_tokens":15,"completion_tokens":20,"total_tokens":35}}\n\n',
                        'data: [DONE]\n\n',
                    ]
                    for chunk in chunks:
                        self.wfile.write(chunk.encode("utf-8"))
                        self.wfile.flush()
                    return

                if content_msg == "stream_interrupted":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    chunks = [
                        'data: {"choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":null}]}\n\n',
                        'data: {"choices":[{"index":0,"delta":{"reasoning_content":"Thinking partial..."},"finish_reason":null}]}\n\n',
                        'data: {"choices":[{"index":0,"delta":{"content":"Partial answer before disconnect"},"finish_reason":null}]}\n\n',
                    ]
                    for chunk in chunks:
                        self.wfile.write(chunk.encode("utf-8"))
                        self.wfile.flush()
                    # Abruptly finish/close without sending [DONE] or closing cleanly
                    return

                # Default streaming response for happy path
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                chunks = [
                    'data: {"choices":[{"index":0,"delta":{"content":"Hello from fixture"},"finish_reason":"stop"}]}\n\n',
                    'data: {"choices":[],"usage":{"prompt_tokens":8,"completion_tokens":3,"total_tokens":11}}\n\n',
                    'data: [DONE]\n\n',
                ]
                for chunk in chunks:
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                return

            resp = {
                "choices": [
                    {
                        "message": {
                            "content": "Hello from fixture"
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 8,
                    "completion_tokens": 3,
                    "total_tokens": 11,
                }
            }
            body = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

class TestLLM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), FixtureHandler)
        cls.port = cls.server.server_address[1]
        cls.server_thread = threading.Thread(target=cls.server.serve_forever)
        cls.server_thread.daemon = True
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()

    def setUp(self):
        os.environ["GKH_LLM_BASE_URL"] = f"http://127.0.0.1:{self.port}"
        os.environ["GKH_LLM_API_KEY"] = "super_secret_test_key_123"
        os.environ["GKH_LLM_MODEL"] = "test-model"

    def tearDown(self):
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL", "GKH_LLM_TEMPERATURE", "GKH_LLM_STREAM", "GKH_LLM_REASONING_EFFORT"]:
            os.environ.pop(k, None)

    def test_happy_path(self):
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertEqual(content, "Hello from fixture")
        self.assertEqual(usage, {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11})

    def test_malformed_json(self):
        content, err, usage = complete([{"role": "user", "content": "malformed"}])
        self.assertIsNone(content)
        self.assertIsNone(usage)
        self.assertIsNotNone(err)
        self.assertIn("Malformed JSON", err["error"])
        # API key non-leakage
        err_str = json.dumps(err)
        self.assertNotIn("super_secret_test_key_123", err_str)

    def test_http_error(self):
        content, err, usage = complete([{"role": "user", "content": "error500"}])
        self.assertIsNone(content)
        self.assertIsNone(usage)
        self.assertIsNotNone(err)
        self.assertEqual(err["code"], 500)
        # API key non-leakage
        err_str = json.dumps(err)
        self.assertNotIn("super_secret_test_key_123", err_str)

    def test_unreachable(self):
        os.environ["GKH_LLM_BASE_URL"] = "http://127.0.0.1:9" # likely closed port
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(content)
        self.assertIsNone(usage)
        self.assertIsNotNone(err)
        self.assertIn("Unreachable", err["error"])
        err_str = json.dumps(err)
        self.assertNotIn("super_secret_test_key_123", err_str)

    def test_temperature_env_fallback(self):
        os.environ["GKH_LLM_TEMPERATURE"] = "0.7"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertIsNotNone(FixtureHandler.last_request)
        self.assertAlmostEqual(FixtureHandler.last_request.get("temperature"), 0.7)

    def test_explicit_temperature_overrides_env(self):
        os.environ["GKH_LLM_TEMPERATURE"] = "0.7"
        content, err, usage = complete([{"role": "user", "content": "hi"}], temperature=0.2)
        self.assertIsNone(err)
        self.assertIsNotNone(FixtureHandler.last_request)
        self.assertAlmostEqual(FixtureHandler.last_request.get("temperature"), 0.2)

    def test_stream_assembly_with_reasoning(self):
        content, err, usage = complete([{"role": "user", "content": "stream_reasoning"}])
        self.assertIsNone(err)
        expected_content = "<thought>\nThinking step 1. Thinking step 2.\n</thought>\nAnswer part 1. Answer part 2."
        self.assertEqual(content, expected_content)
        self.assertEqual(usage, {"prompt_tokens": 15, "completion_tokens": 20, "total_tokens": 35})
        self.assertTrue(FixtureHandler.last_request.get("stream"))
        self.assertEqual(FixtureHandler.last_request.get("stream_options"), {"include_usage": True})

    def test_stream_interrupted_returns_partial(self):
        content, err, usage = complete([{"role": "user", "content": "stream_interrupted"}])
        self.assertIsNone(err)
        expected_content = "<thought>\nThinking partial...\n</thought>\nPartial answer before disconnect"
        self.assertEqual(content, expected_content)
        self.assertIsNotNone(usage)
        self.assertTrue(usage.get("stream_interrupted"))

    def test_stream_fallback_env_zero(self):
        os.environ["GKH_LLM_STREAM"] = "0"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertEqual(content, "Hello from fixture")
        self.assertEqual(usage, {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11})
        self.assertFalse(FixtureHandler.last_request.get("stream", False))

    def test_reasoning_effort_env_present_included_in_request(self):
        os.environ["GKH_LLM_REASONING_EFFORT"] = "none"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertIsNotNone(FixtureHandler.last_request)
        self.assertEqual(FixtureHandler.last_request.get("reasoning_effort"), "none")

    def test_reasoning_effort_env_unset_absent_from_request(self):
        os.environ.pop("GKH_LLM_REASONING_EFFORT", None)
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertIsNotNone(FixtureHandler.last_request)
        self.assertNotIn("reasoning_effort", FixtureHandler.last_request)

    def test_reasoning_effort_off_sends_enable_thinking_false(self):
        # Server probe 2026-09-02 (llama.cpp, Qwen3.6-35B-A3B): reasoning_effort
        # is accepted but does not stop reasoning spirals; the hard knob is
        # chat_template_kwargs.enable_thinking=false. "off" must send BOTH.
        os.environ["GKH_LLM_REASONING_EFFORT"] = "off"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertEqual(FixtureHandler.last_request.get("reasoning_effort"), "off")
        self.assertEqual(FixtureHandler.last_request.get("chat_template_kwargs"), {"enable_thinking": False})

    def test_reasoning_effort_none_sends_enable_thinking_false(self):
        os.environ["GKH_LLM_REASONING_EFFORT"] = "none"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertEqual(FixtureHandler.last_request.get("reasoning_effort"), "none")
        self.assertEqual(FixtureHandler.last_request.get("chat_template_kwargs"), {"enable_thinking": False})

    def test_reasoning_effort_off_sends_enable_thinking_false_nonstreaming(self):
        os.environ["GKH_LLM_REASONING_EFFORT"] = "off"
        os.environ["GKH_LLM_STREAM"] = "0"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertEqual(FixtureHandler.last_request.get("reasoning_effort"), "off")
        self.assertEqual(FixtureHandler.last_request.get("chat_template_kwargs"), {"enable_thinking": False})

    def test_reasoning_effort_low_no_chat_template_kwargs(self):
        os.environ["GKH_LLM_REASONING_EFFORT"] = "low"
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertEqual(FixtureHandler.last_request.get("reasoning_effort"), "low")
        self.assertNotIn("chat_template_kwargs", FixtureHandler.last_request)

    def test_reasoning_effort_unset_no_chat_template_kwargs(self):
        os.environ.pop("GKH_LLM_REASONING_EFFORT", None)
        content, err, usage = complete([{"role": "user", "content": "hi"}])
        self.assertIsNone(err)
        self.assertNotIn("chat_template_kwargs", FixtureHandler.last_request)


