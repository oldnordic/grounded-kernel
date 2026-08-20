import os
import json
import unittest
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from grounded_kernel.llm import complete, LLMError

class FixtureHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_len = int(self.headers.get('Content-Length', 0))
        post_body = self.rfile.read(content_len)
        try:
            req_data = json.loads(post_body)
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
        for k in ["GKH_LLM_BASE_URL", "GKH_LLM_API_KEY", "GKH_LLM_MODEL"]:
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
