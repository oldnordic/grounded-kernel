"""Tests for the memoria plugin (Phase XXXV certified bridge).

Failure-path tests use real executable scripts in a temp dir pointed to by
GKH_MEMORIA_BRIDGE — every call still flows through the kernel's receipts
layer. Live integration tests drive the real phase35_bridge binary and are
skipped honestly when it is absent.
"""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path

from grounded_kernel import connect

REPO_ROOT = Path(__file__).resolve().parent.parent
BRIDGE = Path("/home/feanor/Projects/memoria/target/release/phase35_bridge")

needs_bridge = unittest.skipUnless(
    BRIDGE.exists(), f"phase35_bridge binary missing at {BRIDGE}"
)

_ENV_KEYS = ("GKH_MEMORIA_BRIDGE", "GKH_MEMORIA_STORE", "GKH_MEMORIA_API")


class MemoriaPluginTestBase(unittest.TestCase):
    def setUp(self):
        self.k = connect(cwd=str(REPO_ROOT))
        self._saved_env = {key: os.environ.get(key) for key in _ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def tearDown(self):
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _set_bridge(self, path):
        os.environ["GKH_MEMORIA_BRIDGE"] = str(path)

    def _set_store(self, path):
        os.environ["GKH_MEMORIA_STORE"] = str(path)

    def _make_script(self, body: str) -> Path:
        """A real executable on disk; the plugin runs it via ctx.run."""
        script = Path(self.tmp.name) / "fake_bridge.sh"
        script.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
        return script


class TestRegistration(MemoriaPluginTestBase):
    def test_plugin_registered_with_manifest_and_verbs(self):
        listing = self.k.plugins.listing()
        self.assertIn("memoria", listing)
        self.assertIn("certified", listing["memoria"])
        handle = self.k.plugins.memoria
        self.assertEqual(handle.manifest["name"], "memoria")
        self.assertTrue(handle.manifest["purpose"])
        verbs = handle.verbs
        self.assertEqual(
            set(verbs),
            {"calc", "memorize", "recollect", "solve", "check_invariants"},
        )
        for usage in verbs.values():
            self.assertTrue(usage.strip())


class TestFailurePaths(MemoriaPluginTestBase):
    def test_missing_bridge_reports_unavailable_without_running(self):
        missing = Path(self.tmp.name) / "no_such_binary"
        self._set_bridge(missing)
        for verb, arg in (
            ("calc", "1 + 1"),
            ("memorize", "1 + 1 = 2"),
            ("recollect", "1 + 1"),
            ("solve", "3*x + 6 = 21"),
            ("check_invariants", "[]"),
        ):
            r = getattr(self.k.plugins.memoria, verb)(arg)
            self.assertFalse(r["available"], r.payload)
            self.assertIn(str(missing), r["reason"])
            # Honest negative: nothing ran, so no command receipts exist.
            self.assertEqual(len(r.provenance.commands), 0)
            self.assertNotIn("answer", r.payload)
            self.assertNotIn("admitted", r.payload)
            self.assertNotIn("hit", r.payload)
            self.assertNotIn("solution", r.payload)
            self.assertNotIn("valid", r.payload)

    def test_nonzero_exit_is_an_honest_error(self):
        script = self._make_script("echo 'bridge exploded' >&2\nexit 3\n")
        self._set_bridge(script)
        r = self.k.plugins.memoria.calc("217 * 84")
        self.assertFalse(r["available"], r.payload)
        self.assertEqual(r["returncode"], 3)
        self.assertIn("bridge exploded", r["stderr_tail"])
        self.assertNotIn("answer", r.payload)
        self.assertEqual(len(r.provenance.commands), 1)
        self.assertFalse(self.k.plugins.memoria.quarantined)

    def test_bad_json_is_an_honest_error(self):
        script = self._make_script("echo 'this is not json'\nexit 0\n")
        self._set_bridge(script)
        r = self.k.plugins.memoria.recollect("anything")
        self.assertFalse(r["available"], r.payload)
        self.assertIn("error", r.payload)
        self.assertNotIn("hit", r.payload)
        self.assertEqual(len(r.provenance.commands), 1)
        self.assertFalse(self.k.plugins.memoria.quarantined)

    def test_unexpected_json_shape_is_an_honest_error(self):
        script = self._make_script("echo '{\"unexpected\": 1}'\nexit 0\n")
        self._set_bridge(script)
        for verb, arg in (("calc", "1 + 1"), ("memorize", "1 + 1 = 2"),
                          ("recollect", "1 + 1")):
            r = getattr(self.k.plugins.memoria, verb)(arg)
            self.assertFalse(r["available"], r.payload)
            self.assertIn("shape", r["error"])


@needs_bridge
class TestLiveBridge(MemoriaPluginTestBase):
    def setUp(self):
        super().setUp()
        self._set_bridge(BRIDGE)
        self._set_store(Path(self.tmp.name) / "store.json")

    def test_calc_certified_exact_answer(self):
        r = self.k.plugins.memoria.calc("217 * 84")
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["certified"])
        self.assertFalse(r["abstained"])
        self.assertEqual(r["answer"], "18228")
        self.assertEqual(r.verb, "memoria.calc")
        cmd = r.provenance.commands[0]
        self.assertEqual(cmd.argv[0], str(BRIDGE))
        self.assertEqual(list(cmd.argv[1:]), ["calc", "217 * 84"])
        self.assertEqual(cmd.returncode, 0)
        # calc is stateless: no --store on the argv.
        self.assertNotIn("--store", cmd.argv)

    def test_calc_abstains_honestly_on_uncertifiable_expression(self):
        r = self.k.plugins.memoria.calc("what is the meaning of life")
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["abstained"])
        self.assertFalse(r["certified"])
        self.assertTrue(r["reason"])
        self.assertNotIn("answer", r.payload)

    def test_memorize_recollect_roundtrip_with_floor(self):
        m = self.k.plugins.memoria.memorize("217 * 84 = 18228")
        self.assertTrue(m["available"], m.payload)
        self.assertTrue(m["admitted"])
        self.assertTrue(m["reason"])
        cmd = m.provenance.commands[0]
        self.assertIn("--store", cmd.argv)

        hit = self.k.plugins.memoria.recollect("217 * 84")
        self.assertTrue(hit["available"], hit.payload)
        self.assertEqual(hit["hit"], "217 * 84 = 18228")
        self.assertGreaterEqual(hit["score"], hit["floor"])
        self.assertTrue(hit["floor_met"])
        self.assertFalse(hit["abstained"])

    def test_recollect_abstains_below_the_floor(self):
        self.k.plugins.memoria.memorize("217 * 84 = 18228")
        r = self.k.plugins.memoria.recollect("unrelated quantum gibberish query")
        self.assertTrue(r["available"], r.payload)
        self.assertIsNone(r["hit"])
        self.assertLess(r["score"], r["floor"])
        self.assertFalse(r["floor_met"])
        self.assertTrue(r["abstained"])

    def test_memorize_rejects_uncertified_claim(self):
        r = self.k.plugins.memoria.memorize("the sky is blue")
        self.assertTrue(r["available"], r.payload)
        self.assertFalse(r["admitted"])
        self.assertTrue(r["reason"])

    def test_memorize_creates_missing_store_directory(self):
        store = Path(self.tmp.name) / "fresh" / "nested" / "store.json"
        self.assertFalse(store.parent.exists())
        self._set_store(store)
        r = self.k.plugins.memoria.memorize("217 * 84 = 18228")
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["admitted"])
        self.assertTrue(store.parent.exists())

    def test_solve_valid_equation(self):
        r = self.k.plugins.memoria.solve("3*x + 6 = 21")
        self.assertTrue(r["available"], r.payload)
        self.assertEqual(r["solution"], 5)
        self.assertTrue(r["cortex_certified"])
        self.assertEqual(r.verb, "memoria.solve")
        cmd = r.provenance.commands[0]
        self.assertEqual(cmd.argv[0], str(BRIDGE))
        self.assertEqual(list(cmd.argv[1:]), ["solve", "3*x + 6 = 21"])
        self.assertEqual(cmd.returncode, 0)

    def test_solve_degenerate_equation(self):
        r = self.k.plugins.memoria.solve("0*x = 5")
        self.assertTrue(r["available"], r.payload)
        self.assertIn("error", r.payload)
        self.assertIn("degenerate", r["error"])

    def test_check_invariants_clean_trace(self):
        clean_trace = [
            {"type": "alloc", "place_id": 0, "name": "x", "is_mut": True},
            {"type": "borrow_shared", "loan_id": 0, "place_id": 0},
            {"type": "read", "place_id": 0},
            {"type": "release_loan", "loan_id": 0},
            {"type": "mutate", "place_id": 0},
        ]
        r = self.k.plugins.memoria.check_invariants(clean_trace)
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["valid"])
        self.assertIsNone(r["violation"])
        self.assertEqual(r.verb, "memoria.check_invariants")
        cmd = r.provenance.commands[0]
        self.assertEqual(cmd.argv[0], str(BRIDGE))
        self.assertEqual(cmd.argv[1], "check-invariants")
        self.assertEqual(cmd.returncode, 0)

    def test_check_invariants_violation_trace(self):
        bad_trace = [
            {"type": "alloc", "place_id": 0, "name": "x", "is_mut": True},
            {"type": "borrow_shared", "loan_id": 0, "place_id": 0},
            {"type": "borrow_mut", "loan_id": 1, "place_id": 0},
        ]
        r = self.k.plugins.memoria.check_invariants(bad_trace)
        self.assertTrue(r["available"], r.payload)
        self.assertFalse(r["valid"])

class TestHttpTransportAndFallback(MemoriaPluginTestBase):
    def setUp(self):
        super().setUp()
        self._set_bridge(BRIDGE)
        self._set_store(Path(self.tmp.name) / "store.json")

    def _start_stub_server(self, responses: dict):
        import http.server
        import json
        import threading

        class StubHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass  # silence server logs

            def do_GET(self):
                if self.path == "/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"status":"healthy","server_version":"0.1.0"}')
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                content_len = int(self.headers.get("Content-Length", 0))
                body_bytes = self.rfile.read(content_len)
                body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}

                if self.path in responses:
                    resp_data = responses[self.path]
                    if callable(resp_data):
                        code, data = resp_data(body)
                    else:
                        code, data = 200, resp_data
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(data).encode("utf-8"))
                else:
                    self.send_response(404)
                    self.end_headers()

        server = http.server.HTTPServer(("127.0.0.1", 0), StubHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def _cleanup():
            server.shutdown()
            server.server_close()
        self.addCleanup(_cleanup)
        return f"http://127.0.0.1:{port}"

    def test_http_transport_success_calc(self):
        stub_url = self._start_stub_server({
            "/v1/calc": {"answer": {"Exact": "18228"}}
        })
        os.environ["GKH_MEMORIA_API"] = stub_url
        # Make bridge unavailable so we prove HTTP was used
        self._set_bridge(Path(self.tmp.name) / "no_bridge")

        r = self.k.plugins.memoria.calc("217 * 84")
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["certified"])
        self.assertEqual(r["answer"], "18228")
        self.assertEqual(len(r.provenance.commands), 0)

    def test_http_transport_success_solve(self):
        stub_url = self._start_stub_server({
            "/v1/solve": {"solution": 5, "cortex_certified": True}
        })
        os.environ["GKH_MEMORIA_API"] = stub_url
        self._set_bridge(Path(self.tmp.name) / "no_bridge")

        r = self.k.plugins.memoria.solve("3*x + 6 = 21")
        self.assertTrue(r["available"], r.payload)
        self.assertEqual(r["solution"], 5)
        self.assertTrue(r["cortex_certified"])

    def test_http_transport_success_memorize_and_recollect(self):
        stub_url = self._start_stub_server({
            "/v1/memorize": {"admitted": True, "reason": "cortex-certified; admitted"},
            "/v1/recollect": {"hit": "217 * 84 = 18228", "score": 0.85},
        })
        os.environ["GKH_MEMORIA_API"] = stub_url
        self._set_bridge(Path(self.tmp.name) / "no_bridge")

        m = self.k.plugins.memoria.memorize("217 * 84 = 18228")
        self.assertTrue(m["available"], m.payload)
        self.assertTrue(m["admitted"])

        rec = self.k.plugins.memoria.recollect("217 * 84")
        self.assertTrue(rec["available"], rec.payload)
        self.assertEqual(rec["hit"], "217 * 84 = 18228")
        self.assertEqual(rec["score"], 0.85)
        self.assertTrue(rec["floor_met"])
        self.assertFalse(rec["abstained"])

    def test_http_transport_success_check_invariants(self):
        stub_url = self._start_stub_server({
            "/v1/check-invariants": {"valid": True, "violation": None}
        })
        os.environ["GKH_MEMORIA_API"] = stub_url
        self._set_bridge(Path(self.tmp.name) / "no_bridge")

        r = self.k.plugins.memoria.check_invariants([{"type": "alloc", "place_id": 0}])
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["valid"])
        self.assertIsNone(r["violation"])

    def test_http_failure_falls_back_to_subprocess(self):
        # Point GKH_MEMORIA_API to an unreachable port
        os.environ["GKH_MEMORIA_API"] = "http://127.0.0.1:59999"
        self._set_bridge(BRIDGE)

        if not BRIDGE.exists():
            self.skipTest("phase35_bridge missing")

        r = self.k.plugins.memoria.calc("217 * 84")
        self.assertTrue(r["available"], r.payload)
        self.assertTrue(r["certified"])
        self.assertEqual(r["answer"], "18228")
        # Subprocess was called as fallback
        self.assertEqual(len(r.provenance.commands), 1)

    def test_http_failure_and_missing_bridge_is_honest_unavailable(self):
        os.environ["GKH_MEMORIA_API"] = "http://127.0.0.1:59999"
        self._set_bridge(Path(self.tmp.name) / "no_bridge")

        r = self.k.plugins.memoria.calc("217 * 84")
        self.assertFalse(r["available"], r.payload)
        self.assertIn("unavailable", r["reason"])


if __name__ == "__main__":
    unittest.main()

