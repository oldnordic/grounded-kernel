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




class PropsFixtureHandler(BaseHTTPRequestHandler):
    """F5 fixture: llama.cpp serves /props at the server ROOT, not under /v1.

    Live evidence 2026-09-02: GKH_LLM_BASE_URL conventionally ends in /v1, and
    probing f"{base_url}/props" requested /v1/props (404 on llama.cpp), so the
    probe silently fell back to 32768 against a server launched with -c 131072.
    `mode` selects which path exists: "root" (only /props), "v1" (only
    /v1/props), "none" (neither).
    """
    mode = "root"
    n_ctx = 131072

    def do_GET(self):
        ok = (
            (self.path == "/props" and PropsFixtureHandler.mode == "root")
            or (self.path == "/v1/props" and PropsFixtureHandler.mode == "v1")
        )
        if not ok:
            self.send_response(404)
            self.send_header("Connection", "close")
            self.end_headers()
            return
        body = json.dumps({"default_generation_settings": {"n_ctx": PropsFixtureHandler.n_ctx}}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestPropsProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), PropsFixtureHandler)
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
        import grounded_kernel.llm as llm_mod
        llm_mod._SERVER_CTX_CACHE.clear()
        os.environ.pop("GKH_SERVER_N_CTX", None)

    def tearDown(self):
        import grounded_kernel.llm as llm_mod
        llm_mod._SERVER_CTX_CACHE.clear()

    def test_v1_base_url_probes_root_level_props(self):
        from grounded_kernel.llm import probe_server_context_window
        PropsFixtureHandler.mode = "root"
        n_ctx = probe_server_context_window(f"http://127.0.0.1:{self.port}/v1")
        self.assertEqual(n_ctx, 131072)

    def test_v1_props_path_still_works_as_fallback(self):
        from grounded_kernel.llm import probe_server_context_window
        PropsFixtureHandler.mode = "v1"
        n_ctx = probe_server_context_window(f"http://127.0.0.1:{self.port}/v1")
        self.assertEqual(n_ctx, 131072)

    def test_no_props_anywhere_keeps_local_fallback(self):
        from grounded_kernel.llm import probe_server_context_window
        PropsFixtureHandler.mode = "none"
        n_ctx = probe_server_context_window(f"http://127.0.0.1:{self.port}/v1")
        self.assertEqual(n_ctx, 32768)


class TestPerPhaseLLMRouting(unittest.TestCase):
    def setUp(self):
        self.orig_env = dict(os.environ)
        for k in list(os.environ.keys()):
            if k.startswith("GKH_LLM_"):
                del os.environ[k]

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.orig_env)

    def test_resolve_llm_config_fallback_to_global(self):
        from grounded_kernel.llm import resolve_llm_config
        os.environ["GKH_LLM_BASE_URL"] = "http://global:8080/v1"
        os.environ["GKH_LLM_API_KEY"] = "global-key"
        os.environ["GKH_LLM_MODEL"] = "global-model"

        # Omitting phase-specific vars falls back to existing global vars unchanged
        url, key, model = resolve_llm_config(phase="MUTATOR")
        self.assertEqual(url, "http://global:8080/v1")
        self.assertEqual(key, "global-key")
        self.assertEqual(model, "global-model")

    def test_resolve_llm_config_phase_override(self):
        from grounded_kernel.llm import resolve_llm_config
        os.environ["GKH_LLM_BASE_URL"] = "http://global:8080/v1"
        os.environ["GKH_LLM_API_KEY"] = "global-key"
        os.environ["GKH_LLM_MODEL"] = "global-model"

        os.environ["GKH_LLM_MUTATOR_BASE_URL"] = "http://local-mutator:8080/v1"
        os.environ["GKH_LLM_MUTATOR_API_KEY"] = "local-key"
        os.environ["GKH_LLM_MUTATOR_MODEL"] = "qwen-local"

        url, key, model = resolve_llm_config(phase="MUTATOR")
        self.assertEqual(url, "http://local-mutator:8080/v1")
        self.assertEqual(key, "local-key")
        self.assertEqual(model, "qwen-local")

        # Other phases still fall back to global
        url_rev, key_rev, model_rev = resolve_llm_config(phase="REVIEWER")
        self.assertEqual(url_rev, "http://global:8080/v1")
        self.assertEqual(key_rev, "global-key")
        self.assertEqual(model_rev, "global-model")

    def test_resolve_llm_config_explicit_args_win(self):
        from grounded_kernel.llm import resolve_llm_config
        os.environ["GKH_LLM_MUTATOR_BASE_URL"] = "http://env-mutator:8080/v1"
        os.environ["GKH_LLM_MUTATOR_API_KEY"] = "env-key"
        os.environ["GKH_LLM_MUTATOR_MODEL"] = "env-model"

        url, key, model = resolve_llm_config(
            phase="MUTATOR",
            base_url="http://explicit:8080/v1",
            api_key="explicit-key",
            model="explicit-model",
        )
        self.assertEqual(url, "http://explicit:8080/v1")
        self.assertEqual(key, "explicit-key")
        self.assertEqual(model, "explicit-model")

    def test_complete_phase_specific_override_reaches_call(self):
        from unittest.mock import patch, MagicMock
        from grounded_kernel.llm import complete

        os.environ["GKH_LLM_BASE_URL"] = "http://global:8080/v1"
        os.environ["GKH_LLM_API_KEY"] = "global-key"
        os.environ["GKH_LLM_MODEL"] = "global-model"

        os.environ["GKH_LLM_MUTATOR_BASE_URL"] = "http://local-mutator:8080/v1"
        os.environ["GKH_LLM_MUTATOR_API_KEY"] = "mutator-key"
        os.environ["GKH_LLM_MUTATOR_MODEL"] = "mutator-model"

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.headers = {"Content-Type": "application/json"}
            mock_resp.read.return_value = json.dumps({
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"total_tokens": 5},
            }).encode("utf-8")
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            res = complete([{"role": "user", "content": "hi"}], phase="MUTATOR")
            self.assertEqual(res.content, "ok")
            self.assertTrue(mock_urlopen.called)
            req = mock_urlopen.call_args[0][0]
            self.assertEqual(req.full_url, "http://local-mutator:8080/v1/chat/completions")
            self.assertEqual(req.headers.get("Authorization"), "Bearer mutator-key")
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["model"], "mutator-model")

    def test_complete_backward_compat_fallback_to_global(self):
        from unittest.mock import patch, MagicMock
        from grounded_kernel.llm import complete

        os.environ["GKH_LLM_BASE_URL"] = "http://global:8080/v1"
        os.environ["GKH_LLM_API_KEY"] = "global-key"
        os.environ["GKH_LLM_MODEL"] = "global-model"

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.headers = {"Content-Type": "application/json"}
            mock_resp.read.return_value = json.dumps({
                "choices": [{"message": {"content": "fallback-ok"}}],
                "usage": {"total_tokens": 5},
            }).encode("utf-8")
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            # No phase passed, no phase env set
            res = complete([{"role": "user", "content": "hi"}])
            self.assertEqual(res.content, "fallback-ok")
            req = mock_urlopen.call_args[0][0]
            self.assertEqual(req.full_url, "http://global:8080/v1/chat/completions")
            self.assertEqual(req.headers.get("Authorization"), "Bearer global-key")
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["model"], "global-model")

    def test_complete_kimi_coding_temperature_adaptation(self):
        """Kimi coding endpoint (api.kimi.com/coding/v1 or model k3) strictly requires temperature=1.0."""
        from unittest.mock import patch, MagicMock
        from grounded_kernel.llm import complete

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.headers = {"Content-Type": "application/json"}
            mock_resp.read.return_value = json.dumps({
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"total_tokens": 5},
            }).encode("utf-8")
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            # Case 1: base_url is kimi coding, temperature explicitly passed as 0.0 or None -> adapted to 1.0
            complete(
                [{"role": "user", "content": "hi"}],
                base_url="https://api.kimi.com/coding/v1",
                api_key="sk-test",
                model="k3",
                temperature=0.0,
            )
            req = mock_urlopen.call_args[0][0]
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["temperature"], 1.0)

            # Case 2: model is k3 with custom base_url -> adapted to 1.0
            complete(
                [{"role": "user", "content": "hi"}],
                base_url="https://api.custom.com/v1",
                api_key="sk-test",
                model="k3",
            )
            req = mock_urlopen.call_args[0][0]
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["temperature"], 1.0)

            # Case 3: non-kimi model with default temperature -> remains 0.0
            complete(
                [{"role": "user", "content": "hi"}],
                base_url="http://127.0.0.1:8080/v1",
                api_key="sk-test",
                model="qwen",
            )
            req = mock_urlopen.call_args[0][0]
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["temperature"], 0.0)

    def test_complete_phase_specific_temperature(self):
        """Phase-specific temperature env vars override global temperature."""
        from unittest.mock import patch, MagicMock
        from grounded_kernel.llm import complete

        os.environ["GKH_LLM_BASE_URL"] = "http://global:8080/v1"
        os.environ["GKH_LLM_API_KEY"] = "global-key"
        os.environ["GKH_LLM_MODEL"] = "global-model"
        os.environ["GKH_LLM_TEMPERATURE"] = "0.2"
        os.environ["GKH_LLM_REVIEWER_TEMPERATURE"] = "0.7"

        with patch("urllib.request.urlopen") as mock_urlopen:
            mock_resp = MagicMock()
            mock_resp.headers = {"Content-Type": "application/json"}
            mock_resp.read.return_value = json.dumps({
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"total_tokens": 5},
            }).encode("utf-8")
            mock_urlopen.return_value.__enter__.return_value = mock_resp

            complete([{"role": "user", "content": "hi"}], phase="REVIEWER")
            req = mock_urlopen.call_args[0][0]
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["temperature"], 0.7)

            complete([{"role": "user", "content": "hi"}], phase="MUTATOR")
            req = mock_urlopen.call_args[0][0]
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["temperature"], 0.2)


