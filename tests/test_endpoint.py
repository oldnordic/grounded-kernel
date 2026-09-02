"""Tests for the typed endpoint connector with iGPU/NPU routing (endpoint.py).

Realizes the micro-router plan (2026-08-26 Strix Halo micro-router distilled
doc): health/props/chat/speed-probe against stub HTTP servers, plus router
preference/auto/tie-break/skip-unhealthy/honest-empty behavior. A live-marked
test self-skips unless GKH_LLM_BASE_URL is set.
"""

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from grounded_kernel.endpoint import (
    ChatResult,
    Endpoint,
    HealthReport,
    ProbeResult,
    RouteError,
    Router,
    chat,
    context_window,
    health,
    props,
    speed_probe,
)


class StubHandler(BaseHTTPRequestHandler):
    """Configurable stub: which health/props layout exists is class state."""

    health_layout = "root"  # "root": /health; "v1": /v1/health; "none"
    props_layout = "root"   # "root": /props; "v1": /v1/props; "none"
    n_ctx = 131072
    last_chat_request = None

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # Per-class state read via self so StubHandlerB serves its own values.
        if self.path == "/health" and self.health_layout == "root":
            return self._send_json({"status": "ok"})
        if self.path == "/v1/health" and self.health_layout == "v1":
            return self._send_json({"status": "ok"})
        if self.path == "/props" and self.props_layout == "root":
            return self._send_json({"default_generation_settings": {"n_ctx": self.n_ctx}})
        if self.path == "/v1/props" and self.props_layout == "v1":
            return self._send_json({"default_generation_settings": {"n_ctx": self.n_ctx}})
        self.send_response(404)
        self.send_header("Connection", "close")
        self.end_headers()

    def do_POST(self):
        if self.path == "/v1/chat/completions":
            length = int(self.headers.get("Content-Length", 0))
            StubHandler.last_chat_request = json.loads(self.rfile.read(length))
            return self._send_json({
                "choices": [{
                    "message": {"content": "pong", "reasoning_content": "brief thought"},
                    "finish_reason": "stop",
                }],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 5,
                    "total_tokens": 17,
                    "prompt_tokens_details": {"cached_tokens": 7},
                },
            })
        self.send_response(404)
        self.send_header("Connection", "close")
        self.end_headers()

    def log_message(self, *args):
        pass


class StubHandlerB(StubHandler):
    """Second stub with independent class state (per-server ctx sizes)."""
    n_ctx = 4096


def _server(handler_cls=StubHandler):
    srv = HTTPServer(("127.0.0.1", 0), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


class TestEndpointConnector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = _server()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        StubHandler.health_layout = "root"
        StubHandler.props_layout = "root"
        StubHandler.n_ctx = 131072
        StubHandler.last_chat_request = None

    def ep(self, route="igpu", name="stub"):
        return Endpoint(base_url=f"http://127.0.0.1:{self.port}/v1", name=name, route=route)

    def test_endpoint_route_validation(self):
        with self.assertRaises(ValueError):
            Endpoint(base_url="http://x/v1", name="bad", route="tpu")

    def test_health_root_layout(self):
        r = health(self.ep())
        self.assertIsInstance(r, HealthReport)
        self.assertTrue(r.available, r)
        self.assertEqual(r.status, 200)
        self.assertGreaterEqual(r.latency_ms, 0)

    def test_health_v1_layout(self):
        StubHandler.health_layout = "v1"
        r = health(self.ep())
        self.assertTrue(r.available, r)
        self.assertEqual(r.status, 200)

    def test_health_never_raises_on_connection_failure(self):
        dead = Endpoint(base_url="http://127.0.0.1:9/v1", name="dead", route="igpu")
        r = health(dead)
        self.assertFalse(r.available)
        self.assertIsNone(r.status)
        self.assertTrue(r.reason)

    def test_props_strips_v1_suffix(self):
        # F5 regression at the connector layer: llama.cpp serves /props at the
        # server root, not under /v1.
        p = props(self.ep())
        self.assertIsNotNone(p)
        self.assertEqual(context_window(self.ep()), 131072)

    def test_props_suffixed_fallback(self):
        StubHandler.props_layout = "v1"
        self.assertEqual(context_window(self.ep()), 131072)

    def test_props_absent_returns_none(self):
        StubHandler.props_layout = "none"
        self.assertIsNone(props(self.ep()))
        self.assertIsNone(context_window(self.ep()))

    def test_chat_captures_content_reasoning_usage_cached_tokens(self):
        r = chat(
            self.ep(),
            [{"role": "user", "content": "ping"}],
            model="test-model",
            max_tokens=8,
            reasoning_effort="off",
            chat_template_kwargs={"enable_thinking": False},
        )
        self.assertIsInstance(r, ChatResult)
        self.assertIsNone(r.error)
        self.assertEqual(r.content, "pong")
        self.assertEqual(r.reasoning, "brief thought")
        self.assertEqual(r.finish_reason, "stop")
        self.assertEqual(r.usage["prompt_tokens_details"]["cached_tokens"], 7)
        self.assertGreater(r.tokens_per_second, 0)
        # Pass-through fields reached the server verbatim.
        sent = StubHandler.last_chat_request
        self.assertEqual(sent["reasoning_effort"], "off")
        self.assertEqual(sent["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(sent["max_tokens"], 8)

    def test_chat_never_raises_on_connection_failure(self):
        dead = Endpoint(base_url="http://127.0.0.1:9/v1", name="dead", route="npu")
        r = chat(dead, [{"role": "user", "content": "ping"}])
        self.assertIsNotNone(r.error)

    def test_speed_probe_reports_health_and_real_tokens_per_second(self):
        r = speed_probe(self.ep(), max_tokens=8)
        self.assertIsInstance(r, ProbeResult)
        self.assertTrue(r.available, r)
        self.assertTrue(r.health.available)
        self.assertGreater(r.tokens_per_second, 0)
        self.assertEqual(r.completion_tokens, 5)

    def test_speed_probe_honest_when_server_down(self):
        dead = Endpoint(base_url="http://127.0.0.1:9/v1", name="dead", route="igpu")
        r = speed_probe(dead, max_tokens=8)
        self.assertFalse(r.available)
        self.assertTrue(r.reason)


class TestRouter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv_a = _server(StubHandler)    # healthy, large ctx (131072)
        cls.srv_b = _server(StubHandlerB)   # healthy, small ctx (4096)
        cls.port_a = cls.srv_a.server_address[1]
        cls.port_b = cls.srv_b.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv_a.shutdown()
        cls.srv_a.server_close()
        cls.srv_b.shutdown()
        cls.srv_b.server_close()

    def setUp(self):
        StubHandler.health_layout = "root"
        StubHandler.props_layout = "root"
        StubHandler.n_ctx = 131072
        StubHandlerB.health_layout = "root"
        StubHandlerB.props_layout = "root"
        StubHandlerB.n_ctx = 4096

    def _ep(self, port, route, name):
        return Endpoint(base_url=f"http://127.0.0.1:{port}/v1", name=name, route=route)

    def test_explicit_preference_wins(self):
        igpu = self._ep(self.port_a, "igpu", "a-igpu")
        npu = self._ep(self.port_b, "npu", "b-npu")
        r = Router([igpu, npu])
        self.assertEqual(r.pick(preference="npu").name, "b-npu")
        self.assertEqual(r.pick(preference="igpu").name, "a-igpu")

    def test_auto_picks_largest_context_window(self):
        big = self._ep(self.port_a, "igpu", "big")
        small = self._ep(self.port_b, "npu", "small")
        # 131072 beats 4096 even though the tie-break favors NPU.
        ep = Router([big, small]).pick()
        self.assertEqual(ep.name, "big")

    def test_auto_prefers_npu_on_ties(self):
        StubHandlerB.n_ctx = 131072  # same probed context on both endpoints
        igpu = self._ep(self.port_a, "igpu", "tie-igpu")
        npu = self._ep(self.port_b, "npu", "tie-npu")
        ep = Router([igpu, npu]).pick()
        self.assertEqual(ep.route, "npu")

    def test_unhealthy_skipped_with_reason(self):
        dead = Endpoint(base_url="http://127.0.0.1:9/v1", name="dead-igpu", route="igpu")
        live = self._ep(self.port_a, "npu", "live-npu")
        r = Router([dead, live])
        self.assertEqual(r.pick().name, "live-npu")
        with self.assertRaises(RouteError) as ctx:
            r.pick(preference="igpu")
        self.assertIn("dead-igpu", str(ctx.exception.reasons))

    def test_min_context_skips_with_reason(self):
        small = self._ep(self.port_b, "igpu", "small-ctx")  # serves n_ctx=4096
        with self.assertRaises(RouteError) as ctx:
            Router([small]).pick(min_context=8192)
        self.assertIn("small-ctx", str(ctx.exception.reasons))

    def test_npu_from_env_or_absent_honest_reason(self):
        saved = {k: os.environ.get(k) for k in ("STRIX_NPU_BASE_URL", "GKH_LLM_BASE_URL")}
        try:
            os.environ.pop("STRIX_NPU_BASE_URL", None)
            os.environ.pop("GKH_LLM_BASE_URL", None)
            r = Router.from_env()
            with self.assertRaises(RouteError) as ctx:
                r.pick(preference="npu")
            self.assertIn("STRIX_NPU_BASE_URL", str(ctx.exception.reasons))

            os.environ["STRIX_NPU_BASE_URL"] = f"http://127.0.0.1:{self.port_a}/v1"
            r2 = Router.from_env()
            self.assertEqual(r2.pick(preference="npu").route, "npu")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


@unittest.skipUnless(os.environ.get("GKH_LLM_BASE_URL"), "GKH_LLM_BASE_URL not set; live endpoint test skipped")
class TestEndpointLive(unittest.TestCase):
    def setUp(self):
        # driver.py sets a GKH_LLM_BASE_URL default at import and other test
        # classes pop it in tearDown, so neither the decorator-evaluated value
        # nor the runtime value is stable under discover - check both, then
        # probe liveness (same pattern as the repo's other live LLM tests).
        self.url = os.environ.get("GKH_LLM_BASE_URL")
        if not self.url:
            self.skipTest("GKH_LLM_BASE_URL not set at run time")
        ep = Endpoint(base_url=self.url, name="live", route="igpu")
        if not health(ep, timeout=1.5).available:
            self.skipTest(f"no live server behind GKH_LLM_BASE_URL={self.url}")
        self.ep = ep

    def test_live_health_context_and_tiny_chat(self):
        r = chat(self.ep, [{"role": "user", "content": "reply with the single word: pong"}], max_tokens=8)
        self.assertIsNone(r.error)
        self.assertTrue((r.content or r.reasoning or "").strip())


if __name__ == "__main__":
    unittest.main()
